"""Held-out (E3) and fault (E4) plan generator and checker.

    build_plan(design_dir, requester_dataset=None, standin=False) -> plan dict for `policy_runs boards`
    check_plan(plan, design_dir) -> problems (empty means the plan equals the frozen design)

The design folder (private, under `runs/`) holds the frozen design files: `heldout-design.json`, `run-order.json`,
`arm-policies.json`, `offers-block-<k>.json`, `policy-<COND>.json`, `e4-design.json`, `runtime-profile.json` and
`scoring.json`. The generator copies their values into the plan and never invents one; every open-question value
(order seed, MAIN foreground seed, offer rotation, foreground images, FG_E, E4 settings) lives in the design files
and reaches the plan unchanged, so changing one means a new design folder and a regenerated plan.

The plan has no `null` values (the driver refuses a plan with one): absent labels and counts are left out.
"""

import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from . import policy_boards as pb, run_layout
from .acceptance import offers_sha256, schedule_bytes

FOREGROUND_INPUT_IDS = (1, 2, 3)      # OQ4: the foreground keeps the calibration images (a design-file field, `foreground_inputs`)
E4_WEEK2_ARM_ESTIMATE_MIN = 3.4        # E4-W: about 1.3 min per run with the Week 2 repeats, 14 runs over 6 scenarios
REGRESSION_ESTIMATE_MIN = 15


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load(design_dir, name):
    return json.loads((Path(design_dir) / name).read_text(encoding="utf-8"))


def drop_none(value):
    if isinstance(value, dict):
        return {k: drop_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [drop_none(v) for v in value]
    return value


def block_schedule_sha256(offsets_ms, observation_ids, dataset):
    """The sha256 of the requester schedule file a block writes for the held-out dataset (digest the Pi's
    `run_start.schedule_sha256` must equal). Computed after the verified fetch and recorded before B-0."""
    data = schedule_bytes(SimpleNamespace(dataset=dataset), offsets_ms, observation_ids=list(observation_ids), dataset=dataset)
    return sha(data)


def build_plan(design_dir, *, requester_dataset=None, standin=False, standin_lead_s=20):
    """The plan for the whole stage list. `requester_dataset` is the verified held-out manifest's record
    (`sha256`, `count`, `annotation_sha256` and `observations`: [{id, sha256}]); with it each block also records its
    requester schedule digest. `standin` labels the plan test-provisional (a loopback plan, never a board plan)."""
    design = load(design_dir, "heldout-design.json")
    order = load(design_dir, "run-order.json")
    arm_policies = load(design_dir, "arm-policies.json")["arms"]
    e4 = load(design_dir, "e4-design.json")
    conditions, arm_table = {}, {}
    for name, cond in design["conditions"].items():
        fg = {k: cond["foreground"][k] for k in ("regime", "period_ms", "jitter_ms", "seed")}
        conditions[name] = {"foreground": fg, "jobs": cond["foreground"]["jobs"],
                            "foreground_offsets_sha256": cond["foreground"]["offsets_sha256"],
                            "policy": load(design_dir, cond["policy_file"])}
        arm_table[name] = {}
        labels = {a["arm"]: a.get("label") for a in design["arms"]}
        for arm, row in arm_policies[name].items():
            arm_table[name][arm] = drop_none({"policy": row["policy"], "guard": row["guard"], "overrides": row["overrides"],
                                              "policy_config_sha256": row["policy_config_sha256"], "label": labels.get(arm)})
    window_ms = design["window_s"] * 1000
    period = 2000 // design["requester"]["rate_per_s"]
    offsets = [n * period + k * design["requester"]["pair_gap_ms"] for n in range(window_ms // period) for k in (0, 1)]
    offers = {}
    for block, ref in design["offers"].items():
        file = load(design_dir, ref["file"])
        ids = [o["observation_id"] for o in file["sequence"]]
        assert offers_sha256(offsets, ids) == file["sequence_sha256"] == ref["sequence_sha256"], f"block {block} sequence digest"
        offers[block] = {"observation_ids": ids, "sequence_sha256": file["sequence_sha256"], "rule": file["rule"]}
        if requester_dataset:
            offers[block]["schedule_sha256"] = block_schedule_sha256(offsets, ids, requester_dataset)
    e4_plan = {"condition": "MAIN", "offers_block": e4["offers"]["file"].split("-")[-1].split(".")[0],
               "cases": {c: drop_none({k: v for k, v in case.items() if k not in ("source", "what")})
                         for c, case in e4["cases"].items()},
               "arms": [drop_none({k: a[k] for k in ("name", "case", "policy", "guard", "label", "expect")}) for a in e4["arms"]]}
    e4_plan["offers_block"] = int(e4_plan["offers_block"])
    stages = []
    for stage in design["stages"]:
        if stage["kind"] == "regression":
            stages.append({"id": stage["id"], "kind": "regression", "scenario": "B01", "estimate_min": REGRESSION_ESTIMATE_MIN})
        elif stage["kind"] == "heldout-block":
            stages.append({k: stage[k] for k in ("id", "kind", "condition", "block")})
        elif stage["kind"] == "fault":
            stages += [{"id": "E4", "kind": "fault"},
                       {"id": "E4-W", "kind": "regression", "estimate_min": E4_WEEK2_ARM_ESTIMATE_MIN,
                        "scenarios": list(e4["week2_contract_cases"]["scenarios"])}]
    main = conditions["MAIN"]
    plan = {"status": "test-provisional" if standin else "approved",
            "window_s": design["window_s"], "start_lead_s": design["start_lead_s"], "arm_estimate_min": design["arm_estimate_min"],
            "arm_timeout_min": design["arm_timeout_min"], "gate_margin_min": 5,
            "requester": {k: design["requester"][k] for k in ("shape", "rate_per_s", "pair_gap_ms")},
            "foreground": dict(main["foreground"]), "clock": design["clock"], "policy": copy.deepcopy(main["policy"]),
            "conditions": conditions, "arm_table": arm_table, "run_order": {
                block: [{"pair": row["pair"], "kind": row["kind"]} for row in rows] for block, rows in order["blocks"].items()},
            "offers": offers, "foreground_inputs": {"observation_ids": list(FOREGROUND_INPUT_IDS)},
            "runtime_profile": design["runtime_profile"] if "runtime_profile" in design else {},
            "e4": e4_plan, "stages": stages,
            "design": {"folder": Path(design_dir).name, "heldout_design_sha256": sha((Path(design_dir) / "heldout-design.json").read_bytes()),
                       "e4_design_sha256": sha((Path(design_dir) / "e4-design.json").read_bytes())}}
    if requester_dataset:
        plan["requester_dataset"] = {k: requester_dataset[k] for k in ("sha256", "count", "annotation_sha256")}
    if standin:         # the loopback stand-in runs a fixture runtime profile: no frozen runtime digest applies
        plan["runtime_profile"] = {}
        plan["start_lead_s"] = standin_lead_s
        for case in plan["e4"]["cases"].values():
            case.pop("expected_runtime_config_sha256", None)
    return plan


def expected_names(order, conditions, stages):
    names = []
    for stage in stages:
        if stage["kind"] == "heldout-block":
            for row in order["blocks"][str(stage["block"])]:
                names.append(f"{stage['condition'].lower()}-b{stage['block']}-{row['pair']}"
                             + ("-control" if row["kind"] == "control" else ""))
    return names


def check_plan(plan, design_dir):
    """Assertions before any board run (task T3). Returns problems; empty means the plan equals the frozen design:
    every arm's policy bytes (the `ArmRun.stage` rule) hash to the `arm-policies.json` digest, the arm order equals
    `run-order.json`, every requester sequence equals its `offers-block-<k>.json`, the foreground offsets digest equals
    `heldout-design.json`, the runtime profile and scoring digests, the stage order, the E4 arm list and its expected
    runtime digests, and plan status approved."""
    design = load(design_dir, "heldout-design.json")
    order = load(design_dir, "run-order.json")
    arm_policies = load(design_dir, "arm-policies.json")["arms"]
    e4 = load(design_dir, "e4-design.json")
    problems = list(pb.validate_plan(plan, stand_in=plan.get("status") != "approved"))
    if plan.get("status") != "approved":
        problems.append(f"plan status is {plan.get('status')!r}, not approved")
    if sha((Path(design_dir) / "runtime-profile.json").read_bytes()) != design["runtime_profile"]["sha256"]:
        problems.append("the design's runtime profile file does not match its recorded digest")
    if (plan.get("runtime_profile") or {}).get("sha256") != design["runtime_profile"]["sha256"]:
        problems.append("plan runtime profile digest differs from the design")
    if sha((Path(design_dir) / design["scoring"]["file"]).read_bytes()) != design["scoring"]["sha256"]:
        problems.append("the design's scoring file does not match its recorded digest")
    want_stages = [s["id"] for s in design["stages"]]
    got_stages = [s["id"] for s in plan["stages"] if s["id"] != "E4-W"]
    if got_stages != want_stages:
        problems.append(f"stage order {got_stages} differs from the design {want_stages}")
    try:
        specs = pb.expand_plan(plan)
    except (KeyError, ValueError) as exc:
        return problems + [f"plan does not expand: {exc!r}"]
    heldout = [s for s in specs if s.get("block") and s["stage"].startswith("H-")]
    want_names = expected_names(order, design["conditions"], [s for s in plan["stages"] if s["kind"] == "heldout-block"])
    if [s["name"] for s in heldout] != want_names:
        problems.append("held-out arm order or names differ from run-order.json")
    for spec in heldout:
        cond, arm = spec["condition"], spec["arm"]
        want = arm_policies[cond][arm]["policy_config_sha256"]
        if sha(json.dumps(pb.spec_policy(spec, plan), indent=1).encode()) != want:
            problems.append(f"{spec['name']}: policy bytes do not hash to the arm-policies digest")
        if spec["expected"].get("policy_config_sha256") != want:
            problems.append(f"{spec['name']}: expected policy digest differs from arm-policies.json")
        offers = load(design_dir, f"offers-block-{spec['block']}.json")
        if spec["offers"]["observation_ids"] != [o["observation_id"] for o in offers["sequence"]] \
                or spec["offers"]["sequence_sha256"] != offers["sequence_sha256"]:
            problems.append(f"{spec['name']}: requester sequence differs from offers-block-{spec['block']}.json")
        want_fg = design["conditions"][cond]["foreground"]["offsets_sha256"]
        if sha(json.dumps(pb.spec_offsets(spec, plan)).encode()) != want_fg:
            problems.append(f"{spec['name']}: foreground offsets digest differs from heldout-design.json")
        if len(pb.spec_offsets(spec, plan)) != design["conditions"][cond]["foreground"]["jobs"]:
            problems.append(f"{spec['name']}: foreground job count differs from the design")
        arm_row = next(a for a in design["arms"] if a["arm"] == arm)
        if (spec["policy"] or arm_row["policy"]) != arm_row["policy"] or spec["guard"] != arm_row["guard"]:
            problems.append(f"{spec['name']}: policy or guard differs from the design")
    if "requester_dataset" in plan:
        for block in plan["offers"]:
            if not plan["offers"][block].get("schedule_sha256"):
                problems.append(f"block {block}: requester schedule digest not recorded")
    faults = [s for s in specs if s["stage"] == "E4"]
    if [s["name"] for s in faults] != [a["name"] for a in e4["arms"]]:
        problems.append("E4 arm list or order differs from e4-design.json")
    for spec, arm in zip(faults, e4["arms"]):
        case = e4["cases"][arm["case"]]
        if spec["expected"].get("runtime_config_sha256") != case["expected_runtime_config_sha256"]:
            problems.append(f"{spec['name']}: expected runtime digest differs from the design case value")
        if spec["expect_extra"] != arm["expect"]:
            problems.append(f"{spec['name']}: expectation differs from the design")
        want = sorted(json.dumps([i["node"], i["match"]], sort_keys=True) for i in case["expect_require"]
                      if arm["policy"] not in i.get("except_policies", ()))
        got = sorted(json.dumps([i["node"], i["match"]], sort_keys=True) for i in pb.arm_requires(spec))
        if got != want:
            problems.append(f"{spec['name']}: required trace events differ from the design case for policy {arm['policy']}")
    return problems


def main(argv=None):
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Held-out and fault plan generator and checker")
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build", help="write a plan from a design folder (the board plan needs the verified dataset record)")
    build.add_argument("--design", type=Path, required=True)
    build.add_argument("--out", type=Path, required=True, help="a new plan file in its plan directory under runs/ (never overwritten)")
    build.add_argument("--dataset-record", type=Path, help="heldout dataset record (`<manifest>.record.json`); records each block's schedule digest")
    build.add_argument("--standin", action="store_true", help="a loopback stand-in plan (test-provisional, no frozen runtime digest)")
    check = sub.add_parser("check", help="assert a plan equals its design; exit 1 with the problems listed otherwise")
    check.add_argument("--design", type=Path, required=True)
    check.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args(argv)
    args.design = run_layout.resolve_arg(args.design)                # an old flat path is mapped and printed
    if args.command == "check":
        args.plan = run_layout.resolve_arg(args.plan)
    if args.command == "build":
        if args.out.exists():
            parser.error(f"{args.out} exists; plans are never overwritten")
        record = json.loads(args.dataset_record.read_text()) if args.dataset_record else None
        plan = build_plan(args.design, requester_dataset=record, standin=args.standin)
        args.out.write_text(json.dumps(plan, indent=1))
        print(f"wrote {args.out} (sha256 {sha(args.out.read_bytes())})")
        return 0
    problems = check_plan(json.loads(args.plan.read_text()), args.design)
    print("\n".join(problems) if problems else f"plan matches the design ({args.design.name}): no problems")
    return 1 if problems else 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
