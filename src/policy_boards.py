"""Week 3 resumable board driver (the `boards` subcommand of `policy_runs`) and its loopback stand-in.

    python -m fleetmesh.policy_runs boards --deployment runs/<group>/<item>-deploy-<rev>-<UTC>/deployment.json
        --plan runs/<group>/<item>-plan-<UTC>/plan.json --budget-min N
    python -m fleetmesh.policy_runs boards --resume <run ID or path> --budget-min N
    python -m fleetmesh.policy_runs boards --deployment ... --plan ... --dry-run

The deployment file and the plan stay in their directories under `runs/` (private). The run ID is `week3-board-<rev>-<UTC>` (`week3-standin-...`
for the loopback stand-in, which is orchestration only and never board evidence). The run directory holds `state.json`
(per-arm status), `arms/<arm>/` and a `.done` marker per accepted arm. A failed or rejected arm keeps its raw data and
repeats once as `<arm>-a1`. Before each arm the driver checks that the remaining budget covers the arm estimate plus a
margin and otherwise stops with `paused-budget` (exit 4, resumable). Preflight failures exit 3. The ssh path is written
but has not run against hardware. Nothing here freezes a setting: every value comes from the private plan.
"""

import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import posixpath
import random
import shutil
import subprocess
import sys
import threading
import time
import traceback

from . import arm_verify, evaluation, policy_scenarios as ps, run_layout
from .acceptance import (ROOT, SshHost, Env, LocalHost, build_requester_workspace, build_workspace, evaluate_preflight,
                         git, load_deployment, new_rundir, offers_sha256, sha256_file, wire_run_id, write_common)
from .policy_config import SCHEMA

EXIT_OK, EXIT_FAILED, EXIT_PREFLIGHT, EXIT_PAUSED = 0, 1, 3, 4
SETTING_STATUSES = ("draft", "test-provisional", "approved")
MAX_WALL_OFFSET_S = 1.0
REDACTED_KEYS = ("kind", "revision", "port", "scale", "connect_allowance_ms", "power_mode", "pins")


# Plan ---------------------------------------------------------------------------------------------------------


def nulls(value, path="plan"):
    if value is None:
        return [path]
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in nulls(v, f"{path}.{k}")]
    if isinstance(value, list):
        return [p for i, v in enumerate(value) for p in nulls(v, f"{path}[{i}]")]
    return []


def validate_plan(plan, *, stand_in=False):
    """Problems with a plan (empty means usable). Every setting must be present: the committed template is all
    nulls, so it cannot run. A real board run needs `status: approved` (the owner's calibration-settings approval)."""
    problems = [f"{p} is null" for p in nulls(plan)]
    if plan.get("status") not in SETTING_STATUSES:
        problems.append(f"status must be one of {SETTING_STATUSES}")
    elif plan["status"] != "approved" and not stand_in:
        problems.append("a board run needs plan status 'approved' (owner approval of the calibration settings, OD1)")
    for section in ("estimator", "variants", "b3", "b4", "foreground"):
        extra = set(plan.get("policy", {}).get(section, {})) ^ set(SCHEMA[section])
        if extra:
            problems.append(f"policy.{section}: unexpected or missing keys {sorted(extra)}")
    unknown = set(plan) - PLAN_KEYS
    if unknown:
        problems.append(f"unknown plan keys {sorted(unknown)}")
    problems += heldout_plan_problems(plan)
    ids = [s.get("id") for s in plan.get("stages", [])]
    if len(ids) != len(set(ids)):
        problems.append("stage ids must be unique")
    problems += regime_problems(foreground_regime(plan), "foreground")
    for stage in plan.get("stages", []):
        if stage.get("foreground"):
            problems += regime_problems(foreground_regime(plan, stage), f"stage {stage.get('id')} foreground")
    return problems


PLAN_KEYS = {"status", "window_s", "start_lead_s", "arm_estimate_min", "arm_timeout_min", "gate_margin_min", "requester",
             "foreground", "clock", "grid_ms", "policy", "stages",
             # held-out (E3) and fault (E4) additions
             "conditions", "arm_table", "run_order", "offers", "requester_dataset", "foreground_inputs", "runtime_profile",
             "e4", "design"}


CONDITION_KEYS = {"foreground", "policy", "jobs", "foreground_offsets_sha256"}


def heldout_plan_problems(plan):
    """Checks for the held-out additions: conditions, arm table, run order, offered sequences, stage references and
    the B4 stale interval against each condition's own minimum release gap."""
    problems = []
    stages = plan.get("stages", [])
    kinds = {s.get("kind") for s in stages}
    if not ({"heldout-block", "fault"} & kinds):
        return problems
    for key in ("conditions", "arm_table", "run_order", "offers"):
        if key not in plan:
            problems.append(f"a held-out plan needs {key}")
    if problems:
        return problems
    for name, cond in plan["conditions"].items():
        if set(cond) - CONDITION_KEYS:
            problems.append(f"condition {name}: unexpected keys {sorted(set(cond) - CONDITION_KEYS)}")
            continue
        problems += regime_problems({**FG_DEFAULTS, **cond["foreground"]}, f"condition {name} foreground")
        for section in ("estimator", "variants", "b3", "b4", "foreground"):
            extra = set(cond["policy"].get(section, {})) ^ set(SCHEMA[section])
            if extra:
                problems.append(f"condition {name} policy.{section}: unexpected or missing keys {sorted(extra)}")
        gap = min_gap_ms(foreground_offsets({**FG_DEFAULTS, **cond["foreground"]}, plan["window_s"]))
        stale = cond["policy"].get("b4", {}).get("stale_ms")
        if gap is not None and stale is not None and stale > gap:
            problems.append(f"condition {name}: STALE4 {stale} ms exceeds the minimum release gap {gap} ms")
    for stage in stages:
        if stage.get("kind") == "heldout-block":
            if stage.get("condition") not in plan["conditions"]:
                problems.append(f"stage {stage.get('id')}: unknown condition {stage.get('condition')!r}")
            block = str(stage.get("block"))
            if block not in plan["offers"] or block not in plan["run_order"]:
                problems.append(f"stage {stage.get('id')}: block {block} has no offers or run order")
            elif stage.get("condition") in plan["conditions"]:
                for row in plan["run_order"][block]:
                    if row["pair"] not in plan["arm_table"].get(stage["condition"], {}):
                        problems.append(f"stage {stage['id']}: arm {row['pair']} is not in the arm table")
        if stage.get("kind") == "fault" and not plan.get("e4"):
            problems.append(f"stage {stage.get('id')}: a fault stage needs the plan's e4 section")
    return problems


# Foreground regime: steady (period only) or variable (period plus a seeded jitter), per plan and per stage ----------


FG_DEFAULTS = {"regime": "steady", "jitter_ms": 0, "seed": 0}


def foreground_regime(plan, stage=None):
    """The foreground schedule settings for a stage: the plan's `foreground` with the stage's own `foreground`
    entries on top. A plan that gives only `period_ms` is a steady schedule (the earlier behaviour)."""
    return {**FG_DEFAULTS, **plan.get("foreground", {}), **((stage or {}).get("foreground") or {})}


def regime_problems(fg, where):
    if any(fg.get(k) is None for k in ("regime", "period_ms", "jitter_ms", "seed")):
        return []                                               # nulls are reported by `nulls`
    period, jitter = fg["period_ms"], fg["jitter_ms"]
    if fg["regime"] not in ("steady", "variable"):
        return [f"{where}: regime must be steady or variable"]
    if not isinstance(period, int) or period < 1:
        return [f"{where}: period_ms must be a positive integer"]
    if fg["regime"] == "steady" and jitter != 0:
        return [f"{where}: a steady regime needs jitter_ms 0"]
    if fg["regime"] == "variable" and not (isinstance(jitter, int) and 0 < jitter < period):
        return [f"{where}: a variable regime needs 0 < jitter_ms < period_ms"]
    return []


def foreground_offsets(fg, window_s):
    """Release offsets (ms) that cover the whole arm window: every release before `window_s`, so the foreground
    runs for the full measured window. A variable regime draws each gap as period + randint(-jitter, jitter)
    from `random.Random(seed)`, so one seed gives the same schedule in every arm."""
    window_ms, rng, offsets, at = window_s * 1000, random.Random(fg["seed"]), [], 0
    while at < window_ms:
        offsets.append(at)
        at += fg["period_ms"] + (rng.randint(-fg["jitter_ms"], fg["jitter_ms"]) if fg["jitter_ms"] else 0)
    return offsets


def min_gap_ms(offsets):
    return min(b - a for a, b in zip(offsets, offsets[1:])) if len(offsets) > 1 else None


def plan_offsets(plan):
    window_ms, rate = plan["window_s"] * 1000, plan["requester"]["rate_per_s"]
    if plan["requester"]["shape"] == "bursts":
        period = 2000 // rate                         # a pair every period: `rate` offers per second
        gap = plan["requester"]["pair_gap_ms"]
        return [n * period + k * gap for n in range(window_ms // period) for k in (0, 1)]
    return [n * (1000 // rate) for n in range(window_ms // (1000 // rate) )]


def expand_plan(plan, stages=None):
    """Flat ordered arm specs. Each: name, stage, kind (regression|treatment|control|smoke|stale), policy, guard,
    allowance_ms, pair, estimate_min, reference, repeat. Pair order alternates per point and per repeat."""
    specs, by_stage = [], {}

    def pair_specs(stage, key, policy, repeat, reverse, allowance=None, reference=False, extra=None):
        base = f"{key}" + ("" if repeat == 1 else f"-rep{repeat}")
        guard = "common" if reference else ps.HELPER_GUARD.get(policy, "common")
        treat = dict(name=base, stage=stage, kind="treatment", policy=policy, guard=guard, allowance_ms=allowance,
                     pair=base, reference=reference, repeat=repeat, **(extra or {}))
        ctrl = dict(name=f"{base}-control", stage=stage, kind="control", policy=None, guard=guard,
                    allowance_ms=allowance, pair=base, reference=reference, repeat=repeat, **(extra or {}))
        return [ctrl, treat] if reverse else [treat, ctrl]

    def stage_arms(stage, repeat=1, reverse=False):
        out = stage_specs(stage, repeat, reverse)
        fg = foreground_regime(plan, stage)                       # a repeat uses the regime of the stage it repeats
        for spec in out:
            spec.setdefault("fg", fg)
        return out

    def stage_specs(stage, repeat=1, reverse=False):
        out, kind = [], stage["kind"]
        if kind == "guard-check":
            for i, policy in enumerate(stage["pairs"]):
                out += pair_specs(stage["id"], f"b2-{policy.lower()}", policy, repeat, reverse != (i % 2 == 1))
            s = stage["stale_arm"]
            out.append(dict(name="b2-stale" + ("" if repeat == 1 else f"-rep{repeat}"), stage=stage["id"],
                            kind="stale", policy=s["policy"], guard=ps.HELPER_GUARD.get(s["policy"], "common"),
                            allowance_ms=None, pair=None, reference=False, repeat=repeat,
                            pause_publish_ms=s["pause_publish_ms"]))
        elif kind == "guard-sensitivity":
            # a clearly labelled extra pair: the policy with its helper-only control and per-arm policy overrides
            extra = {"label": stage["label"], "policy_overrides": copy.deepcopy(stage["policy_overrides"])}
            out += pair_specs(stage["id"], stage["arm"], stage["policy"], repeat, reverse, extra=extra)
        elif kind == "sweep":
            grid = list(plan["grid_ms"]) + ([None] if stage.get("reference_arm") else [])
            order = list(reversed(grid)) if reverse else grid
            for i, ms in enumerate(order):
                key = "b3-REF" if ms is None else f"b3-A{ms}"
                out += pair_specs(stage["id"], key, stage["policy"], repeat, reverse != (i % 2 == 1), ms, ms is None)
        elif kind == "heldout-block":
            out += heldout_block_specs(plan, stage)
        elif kind == "fault":
            out += fault_specs(plan, stage)
        elif kind == "smoke":
            for policy in stage["policies"]:
                out.append(dict(name=f"b1-{policy}", stage=stage["id"], kind="smoke", policy=policy,
                                guard=ps.HELPER_GUARD.get(policy, "common"), allowance_ms=None, pair=None,
                                reference=False, repeat=1))
        return out

    for stage in plan["stages"]:
        if stage["kind"] == "regression":
            by_stage[stage["id"]] = [dict(name=name, stage=stage["id"], kind="regression", policy=None, guard=None,
                                          pair=None, estimate_min=stage["estimate_min"], repeat=1)
                                     for name in (stage.get("scenarios") or [stage["scenario"]])]
        elif stage["kind"] != "repeat":
            by_stage[stage["id"]] = stage_arms(stage)
    for stage in plan["stages"]:
        if stage["kind"] == "repeat":
            by_stage[stage["id"]] = [spec for sid in stage["of"] for spec in
                                     stage_arms(next(s for s in plan["stages"] if s["id"] == sid), 2, stage["reverse"])]
    for stage in plan["stages"]:
        if stages is None or stage["id"] in stages:
            specs += by_stage[stage["id"]]
    for spec in specs:
        spec.setdefault("estimate_min", plan["arm_estimate_min"])
    return specs


def condition_fg(plan, name):
    return {**FG_DEFAULTS, **plan["conditions"][name]["foreground"]}


def heldout_block_specs(plan, stage):
    """The 18 arms of one held-out block of one condition, in the frozen run order (control first in blocks 1 and 3),
    named `<cond>-b<k>-<arm>[-control]`. Each carries its condition's foreground and policy base, the arm's own
    overrides and the digests the finished attempt is verified against."""
    cond, block = stage["condition"], str(stage["block"])
    base = plan["conditions"][cond]["policy"]
    offers = {**plan["offers"][block], "observation_ids": list(plan["offers"][block]["observation_ids"])}
    runtime = (plan.get("runtime_profile") or {}).get("sha256")
    out = []
    for row in plan["run_order"][block]:
        arm = plan["arm_table"][cond][row["pair"]]
        name = f"{cond.lower()}-b{block}-{row['pair']}" + ("-control" if row["kind"] == "control" else "")
        expected = {"policy_config_sha256": arm.get("policy_config_sha256"), "runtime_config_sha256": runtime,
                    "offers_sha256": offers["sequence_sha256"],
                    "foreground_offsets_sha256": plan["conditions"][cond].get("foreground_offsets_sha256"),
                    "dataset_sha256": (plan.get("requester_dataset") or {}).get("sha256"),
                    "requester_schedule_sha256": offers.get("schedule_sha256")}
        out.append(dict(name=name, stage=stage["id"], kind=row["kind"], policy=arm["policy"] if row["kind"] == "policy" else None,
                        guard=arm["guard"], allowance_ms=None, pair=f"{cond.lower()}-b{block}-{row['pair']}", reference=False,
                        repeat=1, arm=row["pair"], condition=cond, block=int(block), label=arm.get("label"),
                        policy_overrides=copy.deepcopy(arm.get("overrides") or {}), policy_base=copy.deepcopy(base),
                        fg=condition_fg(plan, cond), offers=copy.deepcopy(offers),
                        expected={k: v for k, v in expected.items() if v is not None}))
        if out[-1]["kind"] == "policy":
            out[-1]["kind"] = "treatment"
    return out


def fault_specs(plan, stage):
    """The E4 arms in the design's order: MAIN foreground and policy, the block 1 offered trace, one arm per cell,
    no controls. Each carries its case's fault settings and the case's expected runtime config digest."""
    e4 = plan["e4"]
    offers = {**plan["offers"][str(e4["offers_block"])]}
    offers["observation_ids"] = list(offers["observation_ids"])
    cond = e4["condition"]
    out = []
    for arm in e4["arms"]:
        case = e4["cases"][arm["case"]]
        expected = {"runtime_config_sha256": case.get("expected_runtime_config_sha256"), "offers_sha256": offers["sequence_sha256"],
                    "foreground_offsets_sha256": plan["conditions"][cond].get("foreground_offsets_sha256"),
                    "dataset_sha256": (plan.get("requester_dataset") or {}).get("sha256"),
                    "requester_schedule_sha256": offers.get("schedule_sha256")}
        spec = dict(name=arm["name"], stage=stage["id"], kind="treatment", policy=arm["policy"], guard=arm["guard"],
                    allowance_ms=None, pair=None, reference=False, repeat=1, arm=arm["name"], condition=cond,
                    block=e4["offers_block"], case=arm["case"], label=arm.get("label"), policy_overrides={},
                    policy_base=copy.deepcopy(plan["conditions"][cond]["policy"]), fg=condition_fg(plan, cond),
                    offers=offers, expected={k: v for k, v in expected.items() if v is not None},
                    expect_extra=copy.deepcopy(arm.get("expect") or {}),
                    fault={k: copy.deepcopy(v) for k, v in case.items()
                           if k in ("helper_config", "requester_config", "proxy_script", "helper_faults", "expect_require")})
        out.append(spec)
    return out


def spec_policy(spec, plan):
    """The policy dict an arm runs with: its condition's policy (else the plan's), the arm's overrides on top."""
    policy = copy.deepcopy(spec.get("policy_base") or plan["policy"])
    for section, values in (spec.get("policy_overrides") or {}).items():
        policy[section].update(values)
    if spec.get("allowance_ms") is not None:
        policy["b3"]["allowance_ms"] = spec["allowance_ms"]
    return policy


def spec_offsets(spec, plan):
    """The foreground release offsets (ms) of an arm spec: its own regime, else the plan's."""
    return foreground_offsets(spec.get("fg") or foreground_regime(plan), plan["window_s"])


def arm_requires(spec):
    """The case's required trace events that apply to this arm's policy (rev 3). An item with `except_policies` is
    dropped for those policies: par-nano withdraws its remote attempt after a local win, so the DEADLINE_EXCEEDED
    requirement of the timeout and expiry cases applies to the arms whose remote attempt is not withdrawn, and par-nano
    carries `par_remote_outcome` instead. The key itself never reaches the checker."""
    out = []
    for item in (spec.get("fault") or {}).get("expect_require", []):
        if spec.get("policy") in item.get("except_policies", ()):
            continue
        out.append({k: copy.deepcopy(v) for k, v in item.items() if k != "except_policies"})
    return out


def build_arm(spec, plan, attempt):
    """The `policy_runs` arm dict for a spec, named `attempt`. Board arms use the real detector (no fake service)."""
    fgc = spec.get("fg") or foreground_regime(plan)
    fg_offsets = spec_offsets(spec, plan)
    jobs = len(fg_offsets)
    overrides = copy.deepcopy(spec.get("policy_overrides") or {})
    if spec.get("allowance_ms") is not None:
        overrides.setdefault("b3", {})["allowance_ms"] = spec["allowance_ms"]
    fg = {"period_ms": fgc["period_ms"], "jobs": jobs, "offsets_ms": fg_offsets, "regime": fgc["regime"],
          "jitter_ms": fgc["jitter_ms"], "seed": fgc["seed"]}
    if spec.get("pause_publish_ms"):
        fg["pause_publish_ms"] = spec["pause_publish_ms"]
    inputs = (plan.get("foreground_inputs") or {}).get("observation_ids")
    if inputs:                                                   # OQ4: the foreground cycles the calibration images
        fg["observation_ids"] = [inputs[i % len(inputs)] for i in range(jobs)]
    offsets = plan_offsets(plan)
    requester = {"offsets_ms": offsets, "local_service_ms": 0, "config": {}}
    extra = {}
    offers = spec.get("offers")
    if offers:
        ids = list(offers["observation_ids"])
        if len(ids) != len(offsets) or offers_sha256(offsets, ids) != offers["sequence_sha256"]:
            raise ValueError(f"arm {spec['name']}: the offered sequence differs from the planned digest")
        if spec["policy"] is not None:
            requester["observation_ids"] = ids
        extra["provenance"] = {"heldout": {"condition": spec.get("condition"), "block": spec.get("block"),
                                           "arm": spec.get("arm"), "label": spec.get("label"),
                                           "rotation": offers.get("rule"),
                                           "planned_sequence_sha256": offers["sequence_sha256"]}}
    if spec.get("policy_base"):
        extra["policy_base"] = copy.deepcopy(spec["policy_base"])
    helper_config = {}
    if spec.get("fault"):                                        # E4: runtime overrides, proxy and helper fault plan
        requester["config"].update(spec["fault"].get("requester_config") or {})
        helper_config.update(spec["fault"].get("helper_config") or {})
        extra["fault"] = copy.deepcopy(spec["fault"])
    expect = {"foreground_jobs": jobs}
    expect.update(copy.deepcopy(spec.get("expect_extra") or {}))
    for item in arm_requires(spec):
        expect.setdefault("require", []).append(item)
    if spec["policy"] is not None:
        expect["offers"] = len(offsets)
    if spec.get("reference"):
        expect["guard_pairing_override"] = "common"
    return {"id": attempt, "policy": spec["policy"], "guard": spec["guard"], "seconds": plan["window_s"],
            "requester": requester,
            "helper": {"service_ms": 0, "jitter_ms": 0, "config": helper_config}, "foreground": fg,
            "policy_config": overrides, "expect": expect, "spec": spec["name"], **extra}


# Preflight ----------------------------------------------------------------------------------------------------


def evaluate_board_preflight(facts, deployment, plan, specs, profile=None, stand_in=False):
    """Pure check of collected facts; returns failure strings (empty means go). Exit 3 on any failure.

    The Week 2 `evaluate_preflight` plus the Week 3 checks. A stand-in checks only what loopback can know."""
    problems = []
    if not stand_in:
        problems += evaluate_preflight(facts, deployment, profile)
    elif facts.get("pi_revision") != deployment["revision"] or facts.get("jetson_revision") != deployment["revision"]:
        problems.append("revision differs from the deployment on a node")
    if facts.get("pi_config_sha256") != facts.get("jetson_config_sha256") or not facts.get("pi_config_sha256"):
        problems.append("runtime config digest differs between the Pi and the Jetson")
    if facts.get("pi_policy_sha256") != facts.get("jetson_policy_sha256") or not facts.get("pi_policy_sha256"):
        problems.append("policy config digest differs between the Pi and the Jetson")
    if facts.get("local_config_sha256") and facts.get("pi_config_sha256") != facts["local_config_sha256"]:
        problems.append("the staged runtime config is not a byte-exact copy of the approved profile")
    for spec in specs:
        if spec["kind"] == "regression":
            continue
        want = "common" if spec.get("reference") else ps.HELPER_GUARD.get(spec["policy"] or "", "common")
        if spec["policy"] is not None and spec["guard"] != want:
            problems.append(f"arm {spec['name']}: policy {spec['policy']} needs guard {want}, planned {spec['guard']}")
    regimes = {}
    for spec in specs:
        if spec.get("fg"):
            regimes.setdefault((tuple(sorted(spec["fg"].items())), spec_policy(spec, plan)["b4"]["stale_ms"]), spec)
    for (key, stale), spec in (regimes or {((), plan["policy"]["b4"]["stale_ms"]): {"name": "plan"}}).items():
        gap_ms = min_gap_ms(spec_offsets(spec, plan))              # the minimum release gap of the actual schedule
        if gap_ms is not None and stale > gap_ms:
            problems.append(f"STALE4 {stale} ms exceeds the foreground minimum release gap {gap_ms} ms ({dict(key)})")
    problems += requester_dataset_problems(facts, deployment, plan, specs, stand_in)
    dedup = profile["helper"]["dedup_max_keys"] if profile else facts.get("dedup_max_keys")
    offers = len(plan_offsets(plan))
    if dedup is not None and dedup < 2 * offers:
        problems.append(f"helper dedup_max_keys {dedup} is below twice the {offers} offers per arm ({2 * offers}): "
                        "the helper would refuse the tail of every arm with DEDUP_LIMIT")
    if not stand_in:
        if not deployment.get("nano_sha256") or facts.get("pi_nano_sha256") != deployment["nano_sha256"]:
            problems.append("the Nano artifact digest on the Pi does not match the deployment")
        if (facts.get("foreground_providers") or [None])[0] != "CUDAExecutionProvider":
            problems.append("the foreground session providers do not start with CUDAExecutionProvider")
        if facts.get("pi_throttled") != "0x0":
            problems.append(f"Pi get_throttled reads {facts.get('pi_throttled')!r}, not 0x0")
        offset = facts.get("clock_offset_s")
        if offset is None or abs(offset) > MAX_WALL_OFFSET_S:
            problems.append(f"Pi minus Jetson wall-clock offset {offset!r} s exceeds {MAX_WALL_OFFSET_S} s: the start anchor would never arrive")
        for node in ("pi", "jetson"):
            if not facts.get(f"{node}_hostname"):
                problems.append(f"ssh to the {node} alias {facts.get(f'{node}_ssh_target')!r} did not answer `hostname` "
                                "(a -wifi fallback alias is used only after the owner is told)")
        if deployment.get("ssh_config_sha256") and facts.get("ssh_config_sha256") != deployment["ssh_config_sha256"]:
            problems.append("~/.ssh/config differs from the baseline sha256 recorded in the deployment (the aliases are "
                            "permanent now; cleanup must not restore over them)")
        if not facts.get("udp_probe_ok"):
            problems.append("the Jetson loopback UDP state-channel probe failed")
        if facts.get("chrony_reference_id") != plan["clock"]["reference_id"]:
            problems.append(f"chrony reference {facts.get('chrony_reference_id')!r} is not {plan['clock']['reference_id']!r}")
    return problems


def requester_dataset_problems(facts, deployment, plan, specs, stand_in=False):
    """Held-out dataset checks (task T1). A plan with `requester_dataset` (sha256, count, annotation_sha256) needs the
    deployment's `requester_dataset` and the Pi's copy to match it: the manifest digest, the entry count, the annotation
    digest, and every offered observation listed in the manifest. A stand-in compares only the Pi copy with the
    deployment (its synthetic dataset has its own digest)."""
    want = plan.get("requester_dataset")
    offered = {i for spec in specs for i in (spec.get("offers") or {}).get("observation_ids", [])}
    if not want and not offered:
        return []
    problems, dep = [], deployment.get("requester_dataset") or {}
    if not dep:
        return ["the deployment lacks requester_dataset (the held-out manifest the requester reads)"]
    if not stand_in and want:
        for key, label in (("sha256", "manifest digest"), ("count", "entry count"), ("annotation_sha256", "annotation digest")):
            if dep.get(key) != want.get(key):
                problems.append(f"deployment requester_dataset {label} {dep.get(key)!r} differs from the plan {want.get(key)!r}")
    for key, label in (("sha256", "manifest digest"), ("count", "entry count"), ("annotation_sha256", "annotation digest")):
        if facts.get(f"pi_requester_dataset_{key}") != dep.get(key) or dep.get(key) is None:
            problems.append(f"the Pi's held-out {label} {facts.get(f'pi_requester_dataset_{key}')!r} differs from the "
                            f"deployment {dep.get(key)!r}")
    if dep.get("count") is not None and len(dep.get("observations", [])) != dep["count"]:
        problems.append("deployment requester_dataset lists a different number of observations than its count")
    listed = {o["id"] for o in dep.get("observations", [])}
    if offered - listed:
        problems.append(f"{len(offered - listed)} offered observation(s) are not in the held-out manifest "
                        f"(first {sorted(offered - listed)[:3]})")
    return problems


def idle_admission_notes(plan, specs):
    """Plan section 3.8: record whether `E4 + M4 + FG_SERVICE_ESTIMATE < foreground deadline` holds for each B4 arm
    (with the arm's own policy overrides). A failing arm still runs: B4 then refuses borrowed work even with an
    idle foreground, which is reported as its conservative behaviour and not tuned away."""
    notes, seen = [], set()
    for spec in specs:
        if spec.get("policy") != "B4" or spec["kind"] == "control":
            continue
        policy = spec_policy(spec, plan)
        b4, deadline = policy["b4"], policy["foreground"]["deadline_ms"]
        idle = b4["service_estimate_ms"] + b4["margin_ms"] + b4["foreground_service_estimate_ms"]
        key = (idle, spec.get("label"), spec.get("condition"))
        if key in seen:
            continue
        seen.add(key)
        label = (f" [{spec['label']}]" if spec.get("label") else "") + (f" ({spec['condition']})" if spec.get("condition") else "")
        verdict = "holds" if idle < deadline else "does NOT hold: B4 refuses borrowed work even when the foreground is idle"
        notes.append(f"idle-admission check{label}, first seen in {spec['name']}: E4 {b4['service_estimate_ms']} + M4 "
                     f"{b4['margin_ms']} + FG_E {b4['foreground_service_estimate_ms']} = {idle} ms vs foreground "
                     f"deadline {deadline} ms {verdict}")
    return notes


def deployment_config(deployment, root):
    """The runtime profile named in a private deployment file, mapped to where it is now (the deployment file itself
    is never edited, and its sha256 is pinned in `state.json`). Raises when the file is missing."""
    path = run_layout.relocate(deployment["config"], root) if root else Path(deployment["config"])
    if not path.is_file():
        raise FileNotFoundError(f"the runtime profile named in the deployment is missing: {path}")
    return path


def local_digests(deployment, plan, root=None):
    config = deployment_config(deployment, root).read_bytes() if deployment.get("config") else b""
    return (hashlib.sha256(config).hexdigest() if config else None,
            hashlib.sha256(json.dumps(plan["policy"], indent=1).encode()).hexdigest())


def chrony_reference_id(text):
    """The `Reference ID` hex word of `chronyc tracking` output, or None."""
    for line in (text or "").splitlines():
        if line.startswith("Reference ID") and ":" in line:
            words = line.split(":", 1)[1].split()
            return words[0] if words else None
    return None


def collect_board_facts(env, deployment, plan, rundir):
    """Facts only the boards can give (ssh). Written but not run against hardware."""
    from .acceptance import collect_facts
    facts = collect_facts(env, deployment, rundir)
    pi, jet = env.make_pi(rundir / "preflight"), env.make_jet(rundir / "preflight")
    for node, host in (("pi", pi), ("jetson", jet)):
        rc, out, _ = host.run(["sha256sum", deployment[node]["config_path"], deployment[node]["policy_path"]])
        digests = [line.split()[0] for line in out.splitlines()] if rc == 0 else [None, None]
        facts[f"{node}_config_sha256"], facts[f"{node}_policy_sha256"] = (digests + [None, None])[:2]
    rc, out, _ = pi.run(["sha256sum", deployment["pi"]["nano_path"]])
    facts["pi_nano_sha256"] = out.split()[0] if rc == 0 and out.split() else None
    rc, out, _ = pi.run(deployment["throttled_query"].split())
    facts["pi_throttled"] = out.strip().split("=")[-1] if rc == 0 else None
    probe = ("import socket;a=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);a.bind(('127.0.0.1',0));"
             "b=socket.socket(socket.AF_INET,socket.SOCK_DGRAM);b.sendto(b'x',a.getsockname());a.settimeout(2);print(a.recv(4)==b'x')")
    rc_p, out_p, _ = pi.run(["date", "+%s.%N"])
    rc_j, out_j, _ = jet.run(["date", "+%s.%N"])
    try:        # two back-to-back readings: good enough to tell seconds from years
        facts["clock_offset_s"] = float(out_p) - float(out_j) if rc_p == 0 and rc_j == 0 else None
    except ValueError:
        facts["clock_offset_s"] = None
    rc, out, _ = jet.run([env.python_jet, "-c", probe])
    facts["udp_probe_ok"] = rc == 0 and out.strip() == "True"
    rc, out, _ = jet.run(["chronyc", "-n", "tracking"])           # the Jetson is the local reference (7F7F0101); the Pi's own ID names the Jetson address
    facts["chrony_reference_id"] = chrony_reference_id(out) if rc == 0 else None
    rd = deployment.get("requester_dataset")
    if rd:                                            # the Pi's own copy of the held-out manifest and annotation
        rc, out, _ = pi.run(["sha256sum", rd["manifest"], rd["annotation_path"]])
        digests = [line.split()[0] for line in out.splitlines()] if rc == 0 else [None, None]
        facts["pi_requester_dataset_sha256"], facts["pi_requester_dataset_annotation_sha256"] = (digests + [None, None])[:2]
        rc, text, _ = pi.run(["cat", rd["manifest"]])
        try:
            facts["pi_requester_dataset_count"] = len(json.loads(text)["images"]) if rc == 0 else None
        except (ValueError, KeyError):
            facts["pi_requester_dataset_count"] = None
    for node, host in (("pi", pi), ("jetson", jet)):           # the ssh alias answers (the USB route aliases, no fallback)
        rc, out, _ = host.run(["hostname"])
        facts[f"{node}_hostname"] = out.strip() if rc == 0 else None
        facts[f"{node}_ssh_target"] = deployment[node].get("target")        # which alias was used (recorded, never an address)
    config = Path.home() / ".ssh" / "config"
    facts["ssh_config_sha256"] = hashlib.sha256(config.read_bytes()).hexdigest() if config.exists() else None
    facts["foreground_providers"] = facts.get("session_providers")
    facts["local_config_sha256"], _ = local_digests(deployment, plan, run_layout.runs_root_of(rundir) or rundir.parent)
    return facts


# Clock rules --------------------------------------------------------------------------------------------------


def evaluate_clock(result, plan):
    """(ok, reason) for one arm from a `clock_qualification bound` result. The bound must be at most the plan's
    limit (5 ms) and at most the plan's fraction (10 percent) of the smallest cross-host timing margin, with no
    continuity problem (step, daemon restart, reboot or source switch inside the window)."""
    if result is None or result.get("qualified") is False:
        return False, "no usable clock samples"
    c = plan["clock"]
    bound = result.get("CLOCK_UNCERTAINTY_MS")
    if result.get("continuity_problems"):
        return False, f"continuity problems: {result['continuity_problems'][:2]}"
    if bound is None or bound > c["bound_max_ms"]:
        return False, f"clock bound {bound} ms exceeds {c['bound_max_ms']} ms"
    if bound > c["margin_fraction"] * c["timing_margin_ms"]:
        return False, f"clock bound {bound} ms exceeds {c['margin_fraction']:.0%} of the {c['timing_margin_ms']} ms margin"
    return True, None


class BoardClock:
    """Per-arm chrony collectors on both boards (before, during and after phases) and the bound. Hooks for ArmRun."""

    def __init__(self, env, plan, deployment, pi, jet, attempt):
        self.env, self.plan, self.dep, self.pi, self.jet, self.attempt = env, plan, deployment, pi, jet, attempt
        self.procs, self.result = {}, None

    def _start(self, name, host, node):
        c = self.plan["clock"]
        host.put(f"{name}.phase", b"before")
        argv = ["python3", self.dep[node]["clock_script"], "collect", "--out", host.path(f"{name}.jsonl"),
                "--interval", str(c["interval_s"]), "--phase-file", host.path(f"{name}.phase"),
                "--stop-file", host.path(f"{name}.stop"), "--label", self.attempt]
        host.put(f"{name}.stop", b"")
        self.env.log(node, argv)
        self.procs[name] = (host, host.popen(argv, f"{name}.out", f"{name}.err"))

    def before(self):
        self._start("clock-pi", self.pi, "pi")
        self._start("clock-jetson", self.jet, "jetson")

    def anchored(self, anchor_ns):
        delay = max(0.0, (anchor_ns - time.time_ns()) / 1e9)
        timer = threading.Timer(delay, lambda: [h.put(f"{n}.phase", b"during") for n, (h, _) in self.procs.items()])
        timer.daemon = True
        timer.start()

    def end(self):
        for name, (host, _) in self.procs.items():
            host.put(f"{name}.phase", b"after")
        time.sleep(self.plan["clock"]["after_s"])
        for name, (host, proc) in self.procs.items():
            host.put(f"{name}.stop", b"stop")
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                host.kill(proc, f"{name}.out")
        sdir = self.env.rundir / "arms" / self.attempt
        for name, (host, _) in self.procs.items():
            data = host.get(f"{name}.jsonl")
            if data is not None:
                (sdir / f"{name}.jsonl").write_bytes(data)

    def verdict(self):
        sdir = self.env.rundir / "arms" / self.attempt
        if not (sdir / "clock-pi.jsonl").exists() or not (sdir / "clock-jetson.jsonl").exists():
            return False, "clock collectors produced no data", None
        argv = [sys.executable, str(ROOT / "src" / "clock_qualification.py"), "bound", "--mode", "local", "--client",
                str(sdir / "clock-pi.jsonl"), "--reference", str(sdir / "clock-jetson.jsonl"), "--phases",
                "before,during,after", "--timing-margin-ms", str(self.plan["clock"]["timing_margin_ms"])]
        done = subprocess.run(argv, capture_output=True, text=True)
        (sdir / "clock-bound.json").write_text(done.stdout)
        try:
            result = json.loads(done.stdout)
        except json.JSONDecodeError:
            result = None
        ok, reason = evaluate_clock(result, self.plan)
        return ok, reason, result


# Session ------------------------------------------------------------------------------------------------------


class BoardSession:
    """Runs arm specs in order with resume, a budget gate and one repeat for a failed or rejected arm.

    `run_arm(spec, attempt)` returns {"pass": bool, "rejected": reason or None, "dir", "seconds", "error"}. The
    session keeps `state.json` current after every attempt, so an interrupted run resumes where it stopped."""

    def __init__(self, rundir, specs, run_arm, *, budget_min, gate_margin_min, clock=time.monotonic, log=print,
                 meta=None, extra_attempt=()):
        self.rundir, self.specs, self.run_arm = Path(rundir), specs, run_arm
        self.extra_attempt = set(extra_attempt)         # arms the owner explicitly allowed one more attempt, as -a2, -a3, ...
        self.extra_used = set()                         # arms that already ran their one extra attempt in this session
        self.budget_min, self.gate_margin_min, self.clock, self.log = budget_min, gate_margin_min, clock, log
        self.path = self.rundir / "state.json"
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {
            "status": "running", "arms": {}, **(meta or {})}
        self.started = None

    def save(self):
        self.path.write_text(json.dumps(self.state, indent=1, sort_keys=True))

    def remaining_min(self):
        return self.budget_min - (self.clock() - self.started) / 60

    def entry(self, spec):
        return self.state["arms"].setdefault(spec["name"], {"status": "pending", "attempts": [], "stage": spec["stage"]})

    def pending_attempt(self, spec):
        """The attempt name to run next, or None when the arm is done or has used its one repeat."""
        entry = self.entry(spec)
        done_marker = self.rundir / "arms" / spec["name"] / ".done"
        if entry["status"] == "done" or done_marker.exists() or (self.rundir / "arms" / f"{spec['name']}-a1" / ".done").exists():
            entry["status"] = "done"
            return None
        if not entry["attempts"]:
            return spec["name"]
        if len(entry["attempts"]) == 1:
            return f"{spec['name']}-a1"                  # at most one repeat, named -a1
        if len(entry["attempts"]) >= 2 and spec["name"] in self.extra_attempt and spec["name"] not in self.extra_used:
            return f"{spec['name']}-a{len(entry['attempts'])}"   # owner-directed extra attempt, one per session, named arm only
        return None

    def run(self):
        self.started = self.clock()
        self.state["status"] = "running"
        try:
            for spec in self.specs:
                attempt = self.pending_attempt(spec)
                while attempt is not None:
                    need = spec["estimate_min"] + self.gate_margin_min
                    if self.remaining_min() < need:
                        self.log(f"paused-budget before {attempt}: {self.remaining_min():.1f} min left, needs {need:.1f}")
                        self.state["status"] = "paused-budget"
                        self.state["paused_before"] = attempt
                        return EXIT_PAUSED
                    if len(self.entry(spec)["attempts"]) >= 2:
                        self.extra_used.add(spec["name"])
                    self.log(f"[{attempt}] running")
                    t0 = self.clock()
                    try:
                        result = self.run_arm(spec, attempt)
                    except Exception as exc:                  # an orchestration error is a failed attempt, raw data kept
                        result = {"pass": False, "rejected": None, "error": f"{type(exc).__name__}: {exc}",
                                  "traceback": traceback.format_exc()}
                    entry = self.entry(spec)
                    status = "done" if result["pass"] and not result.get("rejected") else (
                        "rejected" if result.get("rejected") else "failed")
                    entry["attempts"].append({"name": attempt, "status": status, "reason": result.get("rejected")
                                              or result.get("error"), "dir": f"arms/{attempt}",
                                              "seconds": round(self.clock() - t0, 1),
                                              **({"correctness_finding": result["finding"]} if result.get("finding") else {}),
                                              **({"traceback": result["traceback"]} if result.get("traceback") else {})})
                    entry["status"] = "done" if status == "done" else status
                    if status == "done":
                        (self.rundir / "arms" / attempt).mkdir(parents=True, exist_ok=True)
                        (self.rundir / "arms" / attempt / ".done").write_text("accepted\n")
                    self.save()
                    self.log(f"[{attempt}] {status}")
                    attempt = None if status == "done" else self.pending_attempt(spec)
            failed = [n for n, e in self.state["arms"].items() if e["status"] != "done"]
            self.state["status"] = "completed" if not failed else "failed"
            return EXIT_OK if not failed else EXIT_FAILED
        except KeyboardInterrupt:
            self.state["status"] = "interrupted"
            raise
        finally:
            self.save()


def accepted_dir(rundir, entry):
    for attempt in entry["attempts"]:
        if attempt["status"] == "done":
            return Path(rundir) / attempt["dir"]
    return None


def assemble(rundir, specs, state, layer, plan):
    """Pairs, sweep and stage notes from accepted arms only. Rejected and failed arms stay as retained raw data."""
    rundir, pairs, rows, notes = Path(rundir), {}, [], []
    by_pair = {}
    for spec in specs:
        if spec.get("pair"):
            by_pair.setdefault(spec["pair"], {})["control" if spec["kind"] == "control" else "treatment"] = spec
    for pair_id, members in by_pair.items():
        dirs = {k: accepted_dir(rundir, state["arms"].get(spec["name"], {"attempts": []})) for k, spec in members.items()}
        if len(dirs) != 2 or None in dirs.values():
            notes.append(f"{pair_id}: not paired (an arm is missing, failed or rejected)")
            continue
        try:
            arms = {k: {"foreground": evaluation.read_trace(d / "foreground.jsonl"),
                        "jetson": evaluation.read_trace(d / "jetson.jsonl")} for k, d in dirs.items()}
            spec = members["treatment"]
            result = evaluation.pair(arms["treatment"], arms["control"], policy=spec["policy"],
                                     scheduled_jobs=len(spec_offsets(spec, plan)))
        except (ValueError, OSError) as exc:
            notes.append(f"{pair_id}: pairing failed: {exc}")
            continue
        pairs[pair_id] = result
        if spec["stage"].startswith("B-3") or spec["name"].startswith("b3-"):
            summary = json.loads((dirs["treatment"] / "summary.json").read_text()).get("requester", {})
            rows.append({"point": pair_id, "repeat": spec["repeat"], "reference": spec.get("reference") or None,
                         "allowance_ms": spec.get("allowance_ms"), "layer": layer,
                         "offered": summary.get("offered"), "timely_valid_rate": summary.get("timely_valid_rate"),
                         "fallback_rate": summary.get("fallback_rate"), "delta_pp": result["delta_pp"],
                         "p95_delta_ms": result["p95_delta_ms"], "p99_delta_ms": result["p99_delta_ms"],
                         "min_slack_ns": result["min_slack_ns"], "foreground_miss_rate": result["treatment"]["miss_rate"]})
    (rundir / "pairs.json").write_text(json.dumps(pairs, indent=1, sort_keys=True))
    if rows:
        table = evaluation.sweep(rows)
        table["layer"] = layer
        evaluation.dump(table, rundir / "sweep.json")
        (rundir / "sweep.csv").write_text(evaluation.sweep_csv(table))
        (rundir / "sweep.txt").write_text(evaluation.sweep_text(table, f"B3 allowance sweep: {layer}"))
    return pairs, notes


# Driver -------------------------------------------------------------------------------------------------------


class DryHost:
    kind = "dry"

    def __init__(self, workdir):
        self.workdir = workdir

    def path(self, rel):
        return posixpath.join(str(self.workdir).replace("\\", "/"), rel)


def standin_plan():
    """A short loopback plan with fixture values. Test-only: never a board setting."""
    policy = copy.deepcopy(ps.FIXTURE_POLICY)
    return {"status": "test-provisional", "window_s": 4, "start_lead_s": 4, "arm_estimate_min": 0.5,
            "arm_timeout_min": 3, "gate_margin_min": 0.1,
            "requester": {"shape": "bursts", "rate_per_s": 8, "pair_gap_ms": 10},
            "foreground": {"period_ms": ps.HEAVY_FG},
            "clock": {"interval_s": 5, "after_s": 0, "bound_max_ms": 5, "margin_fraction": 0.1,
                      "timing_margin_ms": 100, "reference_id": "7F7F0101"},
            "grid_ms": [100], "policy": policy,
            "stages": [{"id": "B-2", "kind": "guard-check", "pairs": ["B4"],
                        "stale_arm": {"policy": "B4", "pause_publish_ms": "1000:3000"}},
                       {"id": "B-3", "kind": "sweep", "policy": "B3", "reference_arm": False},
                       {"id": "B-1", "kind": "smoke", "policies": ["B1"]}]}


def standin_runtime(plan):
    """The stand-in's fixture runtime profile, with the helper dedup ledger raised to twice the plan's offers per arm
    when the fixture's is smaller, so a real plan's 30 s arms pass the same dedup preflight a board run does."""
    config = copy.deepcopy(ps.FIXTURE_RUNTIME)
    config["helper"]["dedup_max_keys"] = max(config["helper"]["dedup_max_keys"], 2 * len(plan_offsets(plan)))
    return config


def redacted(deployment, path):
    out = {k: deployment[k] for k in REDACTED_KEYS if k in deployment}
    out["deployment_file_sha256"] = sha256_file(path)
    out["note"] = "addresses, users, keys, paths and board commands are kept out of this record (private file in its deploy directory under runs/)"
    return out


def build_env(args, deployment, plan, rundir, stand_in):
    detector = "fake" if stand_in else "tiny"
    if stand_in:
        workspace = build_workspace(rundir / "workspace")
        offered = sorted({i for o in (plan.get("offers") or {}).values() for i in o["observation_ids"]})
        requester_dataset = build_requester_workspace(workspace["root"], offered) if offered else None
        env = Env(name=rundir.name, rundir=rundir, make_pi=LocalHost, make_jet=LocalHost, base_config=standin_runtime(plan),
                  revision=deployment["revision"], detector="fake", dataset=workspace, pi_root=workspace["root"],
                  jet_root=workspace["root"], ready_timeout=60, run_timeout=180)
        env.requester_dataset = requester_dataset
        env.fake_device = True
        env.standin_state_port = env.port("state")      # one port for the whole run: a pair shares one policy file
    else:
        def maker(node):
            cfg = deployment[node]
            return lambda sdir: SshHost(cfg["target"], posixpath.join(cfg["workdir"], rundir.name, sdir.name), cfg.get("key"))
        port = deployment["port"]
        env = Env(name=rundir.name, rundir=rundir, make_pi=maker("pi"), make_jet=maker("jetson"),
                  base_config=json.loads(deployment_config(deployment, getattr(args, "runs_dir", None)).read_text()), revision=deployment["revision"],
                  detector=detector, dataset=deployment["dataset"], pi_root=deployment["pi"]["root"],
                  jet_root=deployment["jetson"]["root"], python_pi=deployment["pi"]["python"],
                  python_jet=deployment["jetson"]["python"], scale=deployment["scale"],
                  ports={"helper": port, "state": plan["policy"]["foreground"]["state_port"], "device": 0,
                         "proxy": deployment.get("proxy_port", port + 1)},
                  bind=deployment.get("bind", "127.0.0.1"), pi_ip=deployment.get("pi_ip", "127.0.0.1"),
                  target_ip=deployment.get("target_ip", "127.0.0.1"), manifest_sha=deployment.get("manifest_sha256"),
                  warmup_calls=deployment.get("warmup_calls", 3), ready_timeout=deployment.get("ready_timeout_s", 600),
                  run_timeout=deployment.get("run_timeout_s", 600), requester_dataset=deployment.get("requester_dataset"))
        env.fake_device = False
        env.fg_providers = deployment.get("foreground_providers", ["CUDAExecutionProvider", "CPUExecutionProvider"])
        env.fg_warmup = deployment.get("warmup_calls", 3)
    env.policy_base = plan["policy"]
    env.start_lead_ms = plan["start_lead_s"] * 1000
    env.arm_timeout_s = int(plan["arm_timeout_min"] * 60)
    return env


def run_regression(rundir, deployment_path, spec, attempt, arm_timeout_min):
    """Run the Week 2 scenario through `acceptance boards`. The acceptance tool insists that the deployment file lives
    under its `--runs-dir`, so it gets the runs root (the folder with `_layout.json`, else rundir's parent); the run
    directory it creates in the `week2-direct` group is moved into this arm's directory afterwards."""
    root = run_layout.runs_root_of(rundir) or rundir.parent
    runs = run_layout.parent_for_new(root, "week2-direct")
    before = {path.name for path in runs.iterdir()}
    argv = [sys.executable, "-m", "fleetmesh.acceptance", "--runs-dir", str(root), "boards",
            "--deployment", str(deployment_path), "--only", spec["name"]]
    done = subprocess.run(argv, capture_output=True, text=True, timeout=int(arm_timeout_min * 60) * 3)
    sdir = rundir / "arms" / attempt
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "acceptance.txt").write_text("command: " + " ".join(argv) + "\n" + done.stdout + done.stderr)
    for name in sorted({path.name for path in runs.iterdir()} - before):
        if (runs / name).is_dir():
            shutil.move(str(runs / name), str(sdir / name))
    return {"pass": done.returncode == 0, "rejected": None, "error": None if done.returncode == 0 else f"rc {done.returncode}"}


def read_node_state(deployment, pi, jet, stand_in):
    """Both boot IDs and the Jetson power mode, read before and after each arm (a change disrupts the arm)."""
    if stand_in:
        return {"stand_in": True}
    state = {}
    for key, host in (("pi_boot_id", pi), ("jetson_boot_id", jet)):
        rc, out, _ = host.run(["cat", "/proc/sys/kernel/random/boot_id"])
        state[key] = out.strip() if rc == 0 else None
    rc, out, _ = jet.run(deployment["power_query"].split())
    state["power_mode"] = out.strip() if rc == 0 else None
    return state


def make_arm_runner(env, plan, deployment, rundir, stand_in, ledger):
    from .policy_runs import run_arm

    def anchor_fn_for(pi):
        if stand_in:
            return lambda: time.time_ns() + env.start_lead_ms * 1_000_000

        def anchor():                                    # the Pi clock, with the plan's lead (Week 1 paired runs)
            rc, out, _ = pi.run(["date", "+%s%N"])
            return int(out.strip()) + env.start_lead_ms * 1_000_000
        return anchor

    def regression(spec, attempt):
        return run_regression(rundir, env.deployment_path, spec, attempt, plan["arm_timeout_min"])

    def runner(spec, attempt):
        if spec["kind"] == "regression":
            return regression(spec, attempt)
        wire = wire_run_id(env.name, attempt)
        ledger.register(attempt, wire)
        arm = build_arm(spec, plan, attempt)
        if stand_in:                                    # the fake-service model; boards use the real detector
            arm["requester"]["local_service_ms"] = ps.FAKE["pi_nano_ms" if spec["policy"] in ("seq-nano", "par-nano")
                                                              else "pi_tiny_ms"]
            arm["helper"].update(service_ms=ps.FAKE["helper_ms"], jitter_ms=ps.FAKE["jitter_ms"])
        hooks, clock = {}, None
        pi_host = env.make_pi(rundir / "arms" / attempt)
        if not stand_in:
            clock = BoardClock(env, plan, deployment, pi_host, env.make_jet(rundir / "arms" / attempt), attempt)
            hooks = {"before": clock.before, "anchored": clock.anchored, "end": clock.end}
        jet_host = env.make_jet(rundir / "arms" / attempt)
        state_before = read_node_state(deployment, pi_host, jet_host, stand_in)
        res = run_arm(env, arm, "arms", state_port=env.standin_state_port if stand_in else plan["policy"]["foreground"]["state_port"],
                      run_hex=wire, anchor_fn=anchor_fn_for(pi_host), hooks=hooks)
        expected = dict(spec.get("expected") or {})
        if stand_in:             # the stand-in's foreground state port differs from the board's 50071, so the policy bytes do too
            expected.pop("policy_config_sha256", None)
        verified = arm_verify.verify_arm(rundir / "arms" / attempt, expected, control=spec["kind"] == "control",
                                         fault_allowed=bool(spec.get("fault")) or env.detector == "fake", state_before=state_before,
                                         state_after=read_node_state(deployment, pi_host, jet_host, stand_in))
        (rundir / "arms" / attempt / "verification.json").write_text(json.dumps(verified, indent=1))
        why = arm_verify.reason(verified)
        if not res["pass"] and verified["findings"]:                  # a checker failure is a correctness finding
            head = arm_verify.reason({"mismatches": [], "disruptions": [], "findings": verified["findings"]})
            others = f" | also: {why}" if verified["mismatches"] or verified["disruptions"] else ""
            return {"pass": False, "rejected": None, "error": head + others, "finding": verified["findings"]}
        rejected = None
        if res["pass"]:
            if clock is not None:
                ok, reason, _ = clock.verdict()
            else:
                ok, reason = evaluate_clock({"CLOCK_UNCERTAINTY_MS": 1, "continuity_problems": [], "synthetic": True}, plan)
                (rundir / "arms" / attempt / "clock-bound.json").write_text(json.dumps(
                    {"synthetic": True, "note": "stand-in clock result, not board evidence", "CLOCK_UNCERTAINTY_MS": 1}))
            rejected = None if ok else f"clock rule: {reason}"
            rejected = rejected or why
        return {"pass": res["pass"], "rejected": rejected, "error": res["error"] or (None if res["pass"] else "checker failed")}
    return runner


class Ledger:
    """Wire run IDs used in this run directory: a reused ID is refused before the helper starts."""

    def __init__(self, path):
        self.path = Path(path)
        self.seen = set(line.split()[0] for line in self.path.read_text().splitlines() if line) if self.path.exists() else set()

    def register(self, attempt, wire):
        if wire in self.seen:
            raise RuntimeError(f"wire run ID {wire} was already used in this run")
        self.seen.add(wire)
        with self.path.open("a") as stream:
            stream.write(f"{wire} {attempt}\n")


def dry_run(args, deployment, plan, specs, stand_in):
    print(f"dry run (nothing started, nothing written): {len(specs)} arms")
    total = 0.0
    for spec in specs:
        total += spec["estimate_min"]
        gate = spec["estimate_min"] + plan["gate_margin_min"]
        label = f"  [{spec['label']}]" if spec.get("label") else ""
        print(f"  {spec['stage']:4} {spec['name']:20} policy={spec['policy']} guard={spec['guard']} "
              f"estimate={spec['estimate_min']} min (gate {gate}){label}")
    for note in idle_admission_notes(plan, specs):
        print("  note:", note)
    print(f"total estimate {total:.1f} min; budget {args.budget_min} min")
    if specs and specs[0]["kind"] != "regression":
        env = type("E", (), {})()
        env.name, env.rundir = "dry", Path("dry")
        env.make_pi = env.make_jet = lambda sdir: DryHost(f"dry/{sdir.name}")
        for key, value in dict(base_config=standin_runtime(plan) if stand_in else json.loads(
                deployment_config(deployment, getattr(args, "runs_dir", None)).read_text()), revision=deployment["revision"],
                detector="fake" if stand_in else "tiny", python_pi="python", python_jet="python", bind="127.0.0.1",
                pi_ip="127.0.0.1", target_ip="127.0.0.1", policy_base=plan["policy"], fake_device=False,
                dataset={"manifest": "<dataset.json>"}, pi_root="<pi-root>", jet_root="<jetson-root>",
                ports={"helper": deployment.get("port", 1), "state": 1, "device": 0}, port=lambda w, e=None: 1,
                arm_timeout_s=1, ready_timeout=1).items():
            setattr(env, key, value)
        env.port = lambda which: env.ports[which]
        env.log = lambda *a: None
        from .policy_runs import ArmRun
        runner = ArmRun(env, build_arm(specs[0], plan, specs[0]["name"]), "arms")
        print("first arm helper command:", " ".join(runner.helper_argv()))
    return EXIT_OK


def cmd_boards(args, facts_fn=None):
    runs_dir = Path(args.runs_dir).resolve()
    if args.resume:
        resume = Path(args.resume)
        if not resume.exists() and len(resume.parts) == 1:        # a run ID: find it through the layout
            resume = run_layout.locate(runs_dir, resume.name) or resume
        rundir = run_layout.resolve_arg(resume, runs_dir if run_layout.load(runs_dir) else None).resolve()  # processes run in the arm directory: a relative path would break
        state = json.loads((rundir / "state.json").read_text())
        deployment_path = run_layout.relocate(state["deployment"]["path"], runs_dir)    # recorded before any move
        plan_path = run_layout.relocate(state["plan"]["path"], runs_dir)
        for item, path in (("deployment", deployment_path), ("plan", plan_path)):
            if sha256_file(path) != state[item]["sha256"]:
                print(f"the {item} file changed since the run started; refusing to resume")
                return EXIT_PREFLIGHT
    else:
        if not args.deployment:
            print("--deployment is required (or --resume)")
            return EXIT_PREFLIGHT
        deployment_path, plan_path, rundir, state = Path(args.deployment), None, None, None
        deployment_path = run_layout.resolve_arg(deployment_path, runs_dir if run_layout.load(runs_dir) else None)
    deployment = load_deployment(deployment_path, runs_dir)
    stand_in = deployment["kind"] == "stand-in"
    if plan_path is None:
        plan_path = run_layout.resolve_arg(args.plan, runs_dir if run_layout.load(runs_dir) else None) if args.plan else None
    if plan_path is not None:
        if runs_dir.resolve() not in plan_path.resolve().parents:
            print("the plan file must live under runs/ (private)")
            return EXIT_PREFLIGHT
        plan = json.loads(plan_path.read_text())
    elif stand_in:
        plan = standin_plan()
    else:
        print("--plan is required for a board run")
        return EXIT_PREFLIGHT
    problems = validate_plan(plan, stand_in=stand_in)
    if problems:
        print("plan not usable:\n  " + "\n  ".join(problems))
        return EXIT_PREFLIGHT
    specs = expand_plan(plan, set(args.stages.split(",")) if args.stages else None)
    if args.dry_run:
        return dry_run(args, deployment, plan, specs, stand_in)
    if rundir is None:
        short = deployment["revision"][:7]
        rundir = new_rundir(runs_dir, "week3-standin" if stand_in else "week3-board", short, getattr(args, "group", None))
    layer = "loopback stand-in (orchestration only, not board evidence)" if stand_in else "boards"
    env = build_env(args, deployment, plan, rundir, stand_in)
    env.deployment_path = deployment_path
    if stand_in and env.requester_dataset:                      # the stand-in's synthetic held-out dataset
        deployment = {**deployment, "requester_dataset": env.requester_dataset}
    resumes = 0
    if args.resume:
        # a helper refuses a wire run ID it has already closed, so a resumed session derives fresh ones (the preflight
        # probe and any arm that was interrupted) from a distinct name
        resumes = state.get("resumes", 0) + 1
        env.name = f"{rundir.name}-resume{resumes}"
    write_common(rundir, env, {"policy_plan.json": hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()})
    (rundir / "deployment-redacted.json").write_text(json.dumps(redacted(deployment, deployment_path), indent=1))
    local_config, local_policy = local_digests(deployment, plan, runs_dir) if not stand_in else (None, None)
    if facts_fn is not None:
        facts = facts_fn(env, deployment, plan, rundir)
    elif stand_in:
        digest = hashlib.sha256(json.dumps(standin_runtime(plan), indent=1).encode()).hexdigest()
        policy_digest = hashlib.sha256(json.dumps(plan["policy"], indent=1).encode()).hexdigest()
        facts = {"pi_revision": deployment["revision"], "jetson_revision": deployment["revision"], "stand_in": True,
                 "pi_config_sha256": digest, "jetson_config_sha256": digest, "pi_policy_sha256": policy_digest,
                 "jetson_policy_sha256": policy_digest}
        if env.requester_dataset:
            facts.update({f"pi_requester_dataset_{k}": env.requester_dataset[k] for k in ("sha256", "count", "annotation_sha256")})
        facts.update(deployment.get("facts_override", {}))        # test-only: simulate a mismatch
    else:
        facts = collect_board_facts(env, deployment, plan, rundir)
    problems = evaluate_board_preflight(facts, deployment, plan, specs, env.base_config, stand_in)
    notes = idle_admission_notes(plan, specs)
    (rundir / "preflight.json").write_text(json.dumps({"facts": facts, "problems": problems, "notes": notes}, indent=1))
    if problems:
        failed_path = rundir / ("preflight-failed.json" if args.resume else "state.json")     # never overwrite a resumable state
        failed_path.write_text(json.dumps({"status": "preflight-failed", "problems": problems}, indent=1))
        print("preflight failed:\n  " + "\n  ".join(problems))
        return EXIT_PREFLIGHT
    meta = {"run": rundir.name, "layer": layer, "revision": deployment["revision"], "preflight_notes": notes,
            "deployment": {"path": str(deployment_path), "sha256": sha256_file(deployment_path)},
            "plan": {"path": str(plan_path) if plan_path else "<stand-in plan>",
                     "sha256": sha256_file(plan_path) if plan_path else "-"}}
    if plan_path is None:                                       # a stand-in with the built-in plan: keep a copy
        plan_path = rundir / "plan.json"
        plan_path.write_text(json.dumps(plan, indent=1))
        meta["plan"] = {"path": str(plan_path), "sha256": sha256_file(plan_path)}
    if args.resume:
        meta = {**state, "resumes": resumes}
        (rundir / "state.json").write_text(json.dumps(meta, indent=1, sort_keys=True))
    ledger = Ledger(rundir / "wire-run-ids.txt")
    session = BoardSession(rundir, specs, make_arm_runner(env, plan, deployment, rundir, stand_in, ledger),
                           budget_min=args.budget_min, gate_margin_min=plan["gate_margin_min"], meta=meta,
                           extra_attempt=set((getattr(args, "extra_attempt", None) or "").split(",")) - {""})
    code = session.run()
    pairs, notes = assemble(rundir, specs, session.state, layer, plan)
    write_summary(rundir, session, specs, pairs, notes, layer, code)
    print(f"{rundir}: {session.state['status']} (exit {code})")
    return code


def stage_report(specs, state):
    """Per stage: arm counts and, for stages with pairs, each pair's outcome and the control's position. A pair is
    `complete` when both arms have an accepted attempt, `excluded` when an arm used its repeats without one (the pair
    then has fewer than three repeats, stated with n), else `pending`. Reads no performance metric."""
    stages = {}
    for spec in specs:
        entry = state["arms"].get(spec["name"], {"status": "pending", "attempts": []})
        row = stages.setdefault(spec["stage"], {"arms": 0, "accepted": 0, "excluded": 0, "pending": 0, "pairs": {}})
        row["arms"] += 1
        excluded = entry["status"] != "done" and len(entry["attempts"]) >= 2
        row["accepted" if entry["status"] == "done" else "excluded" if excluded else "pending"] += 1
        if spec.get("pair") and spec["kind"] in ("treatment", "control"):
            pair = row["pairs"].setdefault(spec["pair"], {"arms": {}})
            pair["arms"][spec["kind"]] = "accepted" if entry["status"] == "done" else "excluded" if excluded else "pending"
            pair.setdefault("order", []).append(spec["kind"])
    for row in stages.values():
        for pair in row["pairs"].values():
            states = set(pair["arms"].values())
            pair["outcome"] = ("complete" if states == {"accepted"} and len(pair["arms"]) == 2 else
                               "excluded" if "excluded" in states else "pending")
            pair["control_position"] = pair.pop("order")[0] == "control" and "first" or "second"
        row["complete_pairs"] = sum(p["outcome"] == "complete" for p in row["pairs"].values())
        row["stage_complete"] = row["pending"] == 0 and row["excluded"] == 0
    return stages


def write_summary(rundir, session, specs, pairs, notes, layer, code):
    state = session.state
    not_run = [s["name"] for s in specs if state["arms"].get(s["name"], {}).get("status", "pending") != "done"]
    (rundir / "summary.json").write_text(json.dumps({"run": rundir.name, "layer": layer, "status": state["status"],
                                                     "exit": code, "arms": state["arms"], "pairs": sorted(pairs),
                                                     "stages": stage_report(specs, state),
                                                     "not_run": not_run, "notes": notes}, indent=1))
    lines = [f"# Week 3 {'stand-in' if 'stand-in' in layer else 'board'} run ({rundir.name})", "",
             f"Layer: **{layer}**. Status: **{state['status']}** (exit {code}).", ""]
    if "stand-in" in layer:
        lines += ["This is a loopback orchestration check with a synthetic clock result and the fake-service model. "
                  "It is not board evidence and no board column is met by it.", ""]
    stages = {}
    for spec in specs:
        stages.setdefault(spec["stage"], []).append(spec["name"])
    report = stage_report(specs, state)
    for stage, names in stages.items():
        row = report[stage]
        lines.append(f"## Stage {stage}")
        if row["pairs"]:
            lines.append(f"Stage boundary: {row['accepted']} of {row['arms']} arms accepted, {row['excluded']} excluded after "
                         f"their repeat, {row['pending']} pending; {row['complete_pairs']} of {len(row['pairs'])} pairs complete "
                         f"({'stage complete' if row['stage_complete'] else 'stage not complete'}).")
            lines.append("Control position per pair (control first in blocks 1 and 3, second in block 2; tied to the "
                         "block, so a B0 delta measures this order effect with noise): "
                         + ", ".join(f"{p} {v['control_position']}" for p, v in row["pairs"].items()))
        for name in names:
            entry = state["arms"].get(name, {"status": "pending", "attempts": []})
            attempts = ", ".join(f"{a['name']}: {a['status']}" + (f" ({a['reason']})" if a.get("reason") else "")
                                 for a in entry["attempts"]) or "not started"
            label = next((f" [{s['label']}]" for s in specs if s["name"] == name and s.get("label")), "")
            lines.append(f"- {name}{label}: **{entry['status']}** ({attempts})")
        lines.append("")
    lines += ["Preflight notes (recorded, not failures):"] + [f"- {n}" for n in state.get("preflight_notes", [])] + [""]
    lines += ["Not run or not accepted (no evidence from this run; do not read as passed): " + (", ".join(not_run) or "none")]
    lines += [f"- {n}" for n in notes]
    (rundir / "README.md").write_text("\n".join(lines) + "\n")
