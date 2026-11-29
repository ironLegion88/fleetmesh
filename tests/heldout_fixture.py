"""A synthetic stand-in for the private frozen design folder (same file names and shapes, fixture values).

`write_design(directory)` writes `heldout-design.json`, `run-order.json`, `arm-policies.json`, `offers-block-<k>.json`,
`policy-MAIN.json`, `policy-HEAVY.json`, `e4-design.json`, `runtime-profile.json` and `scoring.json`, with digests
computed the way the real `make-design.py` computes them. Test-only: no value here is a setting.
"""
import copy
import hashlib
import json
from pathlib import Path

from fleetmesh import evaluation, policy_boards as pb, policy_scenarios as ps
from fleetmesh.acceptance import offers_sha256

ARMS = ("B0", "B1", "B2", "B3-A100", "B3-A200", "B3-A400", "B4", "B4-onnx", "B5")
ARM_POLICY = {"B3-A100": "B3", "B3-A200": "B3", "B3-A400": "B3", "B4-onnx": "B4"}
GUARD = {"B3": "fixed-allowance", "B4": "foreground"}
SEED = 20261130
HELD = [100000 + 7 * i for i in range(300)]
CASES = ("NOM", "OVL", "UNA", "DIS", "TMO", "EXP")
RUNTIME_SHA = {"NOM": "r0", "DIS": "r0", "TMO": "r0", "EXP": "r0", "OVL": "r1", "UNA": "r2"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write(directory, name, obj):
    (Path(directory) / name).write_text(json.dumps(obj, indent=1) + "\n", encoding="utf-8")


def base_policy():
    policy = copy.deepcopy(ps.FIXTURE_POLICY)
    policy["b4"].update(service_estimate_ms=57, stale_ms=50, foreground_service_estimate_ms=54, margin_ms=5)
    policy["b3"].update(service_estimate_ms=57, allowance_ms=200)
    policy["foreground"].update(deadline_ms=100, publish_interval_ms=10, in_flight_cap=2, state_port=50071)
    return policy


def write_design(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    runtime = json.dumps(copy.deepcopy(ps.FIXTURE_RUNTIME), indent=1).encode()
    (directory / "runtime-profile.json").write_bytes(runtime)
    scoring = json.dumps({"status": "approved", "score_threshold": 0.35}).encode()
    (directory / "scoring.json").write_bytes(scoring)
    fg = {"MAIN": {"regime": "variable", "period_ms": 100, "jitter_ms": 40, "seed": SEED},
          "HEAVY": {"regime": "steady", "period_ms": 50, "jitter_ms": 0, "seed": 0}}
    fg_onnx = {"MAIN": 30, "HEAVY": 29}
    conditions, arm_policies = {}, {}
    for name, f in fg.items():
        policy = base_policy()
        policy["b4"]["foreground_service_estimate_ms"] = 54 if name == "MAIN" else 47
        write(directory, f"policy-{name}.json", policy)
        (directory / f"policy-{name}.json").write_text(json.dumps(policy, indent=1), encoding="utf-8")
        offs = pb.foreground_offsets(f, 30)
        conditions[name] = {"foreground": {**f, "deadline_ms": 100, "in_flight_cap": 2, "jobs": len(offs),
                                           "min_gap_ms": pb.min_gap_ms(offs),
                                           "offsets_sha256": sha(json.dumps(offs).encode())},
                            "policy_file": f"policy-{name}.json"}
        arm_policies[name] = {}
        for arm in ARMS:
            merged, overrides = copy.deepcopy(policy), {}
            if arm.startswith("B3-A"):
                overrides = {"b3": {"allowance_ms": int(arm[4:])}}
            if arm == "B4-onnx":
                overrides = {"b4": {"foreground_service_estimate_ms": fg_onnx[name]}}
            for section, values in overrides.items():
                merged[section].update(values)
            policy_name = ARM_POLICY.get(arm, arm)
            arm_policies[name][arm] = {"policy": policy_name, "guard": GUARD.get(policy_name, "common"),
                                       "overrides": overrides,
                                       "policy_config_sha256": sha(json.dumps(merged, indent=1).encode())}
    write(directory, "arm-policies.json", {"arms": arm_policies})
    offsets = pb.plan_offsets({"window_s": 30, "requester": {"shape": "bursts", "rate_per_s": 8, "pair_gap_ms": 10}})
    offers = {}
    for block in (1, 2, 3):
        ids = [HELD[((block - 1) * 240 + i) % 300] for i in range(240)]
        digest = offers_sha256(offsets, ids)
        write(directory, f"offers-block-{block}.json", {
            "block": block, "rule": "offer i of block k uses held_out[((k - 1) x 240 + i) mod 300]", "sequence_sha256": digest,
            "sequence": [{"index": i, "offset_ms": off, "observation_id": oid} for i, (off, oid) in enumerate(zip(offsets, ids))]})
        offers[str(block)] = {"file": f"offers-block-{block}.json", "sequence_sha256": digest}
    design_arms = [{"arm": a, "policy": arm_policies["MAIN"][a]["policy"], "guard": arm_policies["MAIN"][a]["guard"],
                    "label": "B4 SENSITIVITY" if a == "B4-onnx" else None} for a in ARMS]
    manifest = evaluation.build_manifest({"status": "approved", "seed": SEED, "blocks": 3, "arm_list": list(ARMS)},
                                         arms=ARMS)
    blocks = {}
    for block in (1, 2, 3):
        blocks[str(block)] = [{"slot": i + 1, "pair": a["pair"].split("-", 1)[1], "kind": a["kind"]}
                              for i, a in enumerate(x for x in manifest["arms"] if x["block"] == block)]
    write(directory, "run-order.json", {"arms": list(ARMS), "seed": SEED, "blocks": blocks})
    stages = [{"id": "B-0", "kind": "regression"}]
    for block in (1, 2):
        stages += [{"id": f"H-M{block}", "kind": "heldout-block", "condition": "MAIN", "block": block},
                   {"id": f"H-H{block}", "kind": "heldout-block", "condition": "HEAVY", "block": block}]
    stages.append({"id": "E4", "kind": "fault"})
    stages += [{"id": "H-M3", "kind": "heldout-block", "condition": "MAIN", "block": 3},
               {"id": "H-H3", "kind": "heldout-block", "condition": "HEAVY", "block": 3}]
    write(directory, "heldout-design.json", {
        "window_s": 30, "start_lead_s": 60, "arm_estimate_min": 2.8, "arm_timeout_min": 6,
        "requester": {"shape": "bursts", "rate_per_s": 8, "pair_gap_ms": 10, "offers_per_arm": 240},
        "runtime_profile": {"file": "runtime-profile.json", "sha256": sha(runtime)},
        "clock": {"interval_s": 5, "after_s": 10, "bound_max_ms": 5, "margin_fraction": 0.1, "timing_margin_ms": 100,
                  "reference_id": "7F7F0101"},
        "scoring": {"file": "scoring.json", "sha256": sha(scoring)},
        "conditions": conditions, "arms": design_arms, "blocks": 3, "run_order": "run-order.json", "offers": offers,
        "stages": stages})
    req = lambda node, count=None, **m: {"node": node, "match": m, "count": count}                  # noqa: E731
    seen = lambda **m: {**req("pi", **m), "except_policies": ["par-nano"]}                         # noqa: E731
    cases = {"NOM": {"mechanism": None, "expect_require": []},
             "OVL": {"mechanism": "helper runtime override", "helper_config": {"max_pending": 0},
                     "expect_require": [req("jetson", event_type="admission", action="refuse")]},
             "UNA": {"mechanism": "Pi fault proxy", "proxy_script": {"default": {"mode": "refuse"}},
                     "requester_config": {"connect_timeout_ms": 100}, "expect_require": [req("jetson", 0, event_type="admission")]},
             "DIS": {"mechanism": "Pi fault proxy", "proxy_script": {"default": {"mode": "reset_after", "ms": 0}},
                     "expect_require": [req("pi", event_type="rpc_end", status="UNAVAILABLE")]},
             "TMO": {"mechanism": "Pi fault proxy", "proxy_script": {"default": {"mode": "blackhole"}},
                     "expect_require": [seen(event_type="rpc_end", status="DEADLINE_EXCEEDED")]},
             "EXP": {"mechanism": "helper fault hook", "helper_faults": {"hook": "after_inference_delay", "delay_ms": 250},
                     "expect_require": [req("jetson", event_type="fault", hook="after_inference_delay"),
                                        seen(event_type="rpc_end", status="DEADLINE_EXCEEDED")]}}
    for case, row in cases.items():
        row["expected_runtime_config_sha256"] = RUNTIME_SHA[case]
    def arm_expect(case, par):
        expect = {"unobserved_send_rule": "withdrawn_after_local_win"} if par else {}
        if case == "DIS":
            expect["unobserved_send_reset_rule"] = "tied_to_proxy_reset"
        if par and case in ("TMO", "EXP"):
            expect["par_remote_outcome"] = "local_win_withdrawn"
        return expect
    e4_arms = []
    for i, case in enumerate(CASES):
        for variant in (["seq-nano", "par-nano"] if i % 2 == 0 else ["par-nano", "seq-nano"]):
            par = variant == "par-nano"
            e4_arms.append({"name": f"e4-{case.lower()}-{variant}" + ("-wr" if par else ""), "case": case, "policy": variant,
                            "guard": "common", "label": "par-nano under the prospective withdrawal rule" if par else None,
                            "expect": arm_expect(case, par)})
    for policy in ("B1", "B5"):
        for case in CASES[1:]:
            e4_arms.append({"name": f"e4-{case.lower()}-{policy}", "case": case, "policy": policy, "guard": "common",
                            "label": None, "expect": arm_expect(case, False)})
    write(directory, "e4-design.json", {
        "offers": offers["1"], "cases": cases, "arms": e4_arms,
        "week2_contract_cases": {"scenarios": ["F2", "F3", "F4", "F13", "F14", "F22"]}})
    return directory
