"""Per-arm verification of the held-out (E3) and fault (E4) runs: provenance, digests, disruption and correctness.

`verify_arm(sdir, expected, ...)` reads an attempt directory (`arm-manifest.json`, `pi.jsonl`, `jetson.jsonl`,
`foreground.jsonl`, `check.json`) after the arm ran and returns three lists:

- `mismatches`: the attempt is not the frozen design (a policy, runtime, dataset, schedule, offered-sequence or
  foreground digest differs from the expected value or from the arm's own manifest, the Pi's `offer` events do not
  carry the planned observation IDs in order, or fault injection was not inert in an E3 arm). The arm is excluded.
- `disruptions`: infrastructure disruptions (a trace does not end `completed`, a drain failed, the Jetson power mode or
  a boot ID changed, a helper-only control shows borrowed activity). The arm is excluded and repeats once.
- `findings`: correctness findings, one per failing checker rule with its message (which names the keys). A checker
  failure is a disruption too (the arm repeats once) but it is reported as a correctness finding, never as noise.

Nothing here reads a latency, a miss rate or a useful rate: exclusions never depend on performance metrics.
"""

import json
from pathlib import Path

from . import trace_check


def _rows(path):
    path = Path(path)
    return trace_check.load(path) if path.exists() else None


def _start(rows):
    return next((e for e in rows or () if e.get("event_type") == "run_start"), {})


def _end(rows):
    return next((e for e in reversed(rows or []) if e.get("event_type") == "run_end"), None)


def verify_arm(sdir, expected=None, *, control=False, fault_allowed=False, state_before=None, state_after=None):
    """Verify one attempt directory. `expected` keys (all optional): `policy_config_sha256`, `runtime_config_sha256`,
    `dataset_sha256`, `requester_schedule_sha256`, `offers_sha256`, `foreground_schedule_sha256`,
    `foreground_offsets_sha256`, `foreground_dataset_sha256`. `state_before` and `state_after` are
    `{"pi_boot_id", "jetson_boot_id", "power_mode"}` snapshots."""
    sdir, expected = Path(sdir), expected or {}
    mismatches, disruptions, findings = [], [], []
    manifest_path = sdir / "arm-manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    pi, jetson, fg = _rows(sdir / "pi.jsonl"), _rows(sdir / "jetson.jsonl"), _rows(sdir / "foreground.jsonl")
    if manifest is None:
        mismatches.append("arm-manifest.json is missing")
        manifest = {}

    def same(label, found, want):
        if want is not None and found != want:
            mismatches.append(f"{label}: found {found!r}, expected {want!r}")

    for node, rows in (("pi", pi), ("jetson", jetson), ("foreground", fg)):
        if rows is None:
            continue
        start = _start(rows)
        same(f"{node} policy_config_sha256", start.get("policy_config_sha256"),
             expected.get("policy_config_sha256", manifest.get("policy_config_sha256")))
        same(f"{node} config_sha256", start.get("config_sha256"), expected.get("runtime_config_sha256"))
    requester = manifest.get("requester")
    if pi is not None and requester:
        start = _start(pi)
        same("requester dataset_manifest_sha256", start.get("dataset_manifest_sha256"),
             expected.get("dataset_sha256", requester["dataset_sha256"]))
        same("requester dataset digest against the arm manifest", start.get("dataset_manifest_sha256"),
             requester["dataset_sha256"])
        same("requester schedule_sha256", start.get("schedule_sha256"),
             expected.get("requester_schedule_sha256", requester.get("schedule_sha256")))
        same("requester schedule digest against the arm manifest", start.get("schedule_sha256"),
             requester.get("schedule_sha256"))
        same("offered sequence digest", requester.get("sequence_sha256"), expected.get("offers_sha256"))
        offers = [e for e in pi if e.get("event_type") == "offer"]
        offered = {e["schedule_index"]: e.get("observation_id") for e in offers}
        planned = {o["index"]: o["observation_id"] for o in requester["offered"]}
        if offered != planned:
            wrong = sorted(i for i in set(offered) | set(planned) if offered.get(i) != planned.get(i))
            mismatches.append(f"the Pi offer observation IDs differ from the planned sequence at {len(wrong)} "
                              f"index(es), first {wrong[:3]}")
        jpeg = {o["index"]: o["jpeg_sha256"] for o in requester["offered"]}
        if any(e.get("jpeg_sha256") not in (None, jpeg.get(e["schedule_index"])) for e in offers):
            mismatches.append("a Pi offer carries a JPEG digest that differs from the planned held-out image digest")
    fgm = manifest.get("foreground")
    if fg is not None and fgm:
        start = _start(fg)
        same("foreground schedule_sha256", start.get("schedule_sha256"),
             expected.get("foreground_schedule_sha256", fgm.get("schedule_sha256")))
        same("foreground dataset_manifest_sha256", start.get("dataset_manifest_sha256"),
             expected.get("foreground_dataset_sha256", fgm.get("dataset_sha256")))
        same("foreground offsets digest", fgm.get("offsets_sha256"), expected.get("foreground_offsets_sha256"))
    if not fault_allowed:
        for node, rows in (("pi", pi), ("jetson", jetson)):
            if rows is not None and _start(rows).get("fault_plan_sha256") is not None:
                mismatches.append(f"{node} run_start has a fault plan in an arm that must be fault-free")
        if fg is not None and (_start(fg).get("limits") or {}).get("fault_injection_allowed") not in (0, None):
            mismatches.append("foreground run_start allows fault injection in an arm that must be fault-free")
    for node, rows in (("pi", pi), ("jetson", jetson), ("foreground", fg)):
        if rows is None:
            continue
        end = _end(rows)
        if end is None:
            disruptions.append(f"{node} trace has no run_end")
        elif end.get("outcome") != "completed":
            disruptions.append(f"{node} run_end outcome {end.get('outcome')!r}"
                               + (f" (reason {end.get('reason')})" if end.get("reason") else ""))
    if state_before is not None and state_after is not None:
        for key in sorted(set(state_before) | set(state_after)):
            if state_before.get(key) != state_after.get(key):
                disruptions.append(f"{key} changed during the arm: {state_before.get(key)!r} to {state_after.get(key)!r}")
    if control and jetson is not None and any(e.get("event_type") in ("admission", "dispatch") for e in jetson):
        disruptions.append("helper-only control shows borrowed activity (admission or dispatch)")
    check_path = sdir / "check.json"
    if check_path.exists():
        report = json.loads(check_path.read_text())
        if not report.get("pass", True):
            findings += [{"rule": v.get("rule"), "message": v.get("message")}
                         for v in report.get("violations", []) + report.get("policy_violations", [])
                         if isinstance(v, dict)]
            findings += [{"rule": "expectation", "message": json.dumps(e, sort_keys=True)}
                         for e in report.get("expectations", []) if not e.get("ok", True)]
    return {"mismatches": mismatches, "disruptions": disruptions, "findings": findings}


def reason(result):
    """The single exclusion reason for a verification result, or None when the attempt is clean."""
    if result["mismatches"]:
        return "design digest or provenance mismatch: " + "; ".join(result["mismatches"][:3])
    if result["disruptions"]:
        return "disrupted: " + "; ".join(result["disruptions"][:3])
    if result["findings"]:
        head = "; ".join(f"{f['rule']}: {f['message']}" for f in result["findings"][:3])
        more = f" (+{len(result['findings']) - 3} more)" if len(result["findings"]) > 3 else ""
        return f"correctness finding (checker failure): {head}{more}"
    return None
