"""Week 3 trace invariants: policy, guard, parallel and foreground rules on top of the Week 2 trace checker.

`check_policy(pi, jetson, foreground, expect)` returns a list of violations (dicts with `rule` and `message`).
`python -m fleetmesh.policy_check --pi --jetson [--foreground] --expect` runs the Week 2 checker plus these rules
and writes one `check.json`. The Week 2 module is unchanged; this one is applied per `run_start.policy` and
`run_start.guard`. Expectation keys used here: `guard_pairing_override` (a deliberate reference arm, for example the
B3 requester rule with the common helper guard), `foreground_jobs` (the schedule length) and `foreground_scripted`
(a canned-snapshot monitor with no jobs), and `unobserved_send_rule: withdrawn_after_local_win` (par-nano only: an
unobserved send is allowed exactly when its attempt was withdrawn after the local result won; see `apply_unobserved_rule`).
"""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import sys

from . import trace_check

REQUESTER_GUARD = {"B3": "fixed-allowance", "B4": "foreground"}
GUARD_REASONS = {"FIXED_ALLOWANCE": "fixed-allowance", "FOREGROUND_RISK": "foreground",
                 "STALE_FOREGROUND_STATE": "foreground"}
SCREEN_REASONS = {"LOCAL_ESTIMATE_LATE", "REMOTE_ESTIMATE_LATE"}
FALLBACK_POLICIES = {"B2", "B3", "B4", "B5", "seq-nano"}


def _start(rows):
    return next((e for e in rows if e.get("event_type") == "run_start"), {})


def _group(rows, event_type):
    grouped = defaultdict(list)
    for e in rows:
        if e.get("event_type") == event_type and "request_id" in e:
            grouped[e["request_id"]].append(e)
    return grouped


def check_requester_policy(pi, jetson, expect, out):
    start, jet_start = _start(pi), _start(jetson)
    policy = start.get("policy")
    if policy is None:
        return                                   # a Week 2 mode run: nothing to add

    def fail(rule, message):
        out.append({"rule": rule, "message": message})

    starts, ends = _group(pi, "rpc_start"), _group(pi, "rpc_end")
    placements, queues = _group(pi, "placement"), _group(pi, "queue")
    validations = _group(pi, "result_validation")
    if policy == "B0" and starts:
        fail("b0_no_rpc", f"B0 started {len(starts)} request(s) over RPC")
    if policy == "B1" and any(q["action"] == "enqueue" for rows in queues.values() for q in rows):
        fail("b1_no_lane", "B1 enqueued work on the local lane")
    if policy in FALLBACK_POLICIES:
        for rid, rows in placements.items():
            initial = [p for p in rows if p.get("phase") == "initial"]
            fallbacks = [p for p in rows if p.get("phase") == "fallback" and p.get("decision") == "local"]
            if len(fallbacks) > 1:
                fail("fallback_count", f"request {rid}: {len(fallbacks)} fallbacks")
            if initial and initial[0].get("decision") == "local" and rid in starts:
                fail("local_terminal", f"request {rid}: a remote attempt followed a local initial attempt")
            if fallbacks and not any(e.get("status") != "OK" for e in ends.get(rid, [])):
                fail("fallback_after_failure", f"request {rid}: fallback without a failed remote attempt")
    for rid, rows in placements.items():
        for p in rows:
            if p.get("phase") != "initial" or "eligible" not in p:
                continue
            excluded, eligible, decision = p.get("excluded") or {}, p["eligible"], p.get("decision")
            if policy == "B2" and SCREEN_REASONS & set(excluded.values()):
                fail("b2_no_screen", f"request {rid}: B2 recorded a screen exclusion {excluded}")
            if policy in ("B3", "B4"):
                if decision in ("local", "remote") and decision not in eligible:
                    fail("screen_consistency", f"request {rid}: decision {decision} not in eligible {eligible}")
                if decision in eligible and decision in excluded:
                    fail("screen_consistency", f"request {rid}: {decision} both eligible and excluded")
                if set(eligible) == {"local", "remote"} and "local_estimate_ns" in p and "remote_estimate_ns" in p:
                    want = "local" if p["local_estimate_ns"] <= p["remote_estimate_ns"] else "remote"
                    if decision != want:
                        fail("fastest", f"request {rid}: chose {decision}, the faster eligible route is {want}")
                if decision == "skip" and eligible:
                    fail("screen_consistency", f"request {rid}: skip with eligible routes {eligible}")
    # guard pairing and guard reasons
    wanted = expect.get("guard_pairing_override") or REQUESTER_GUARD.get(policy, "common")
    if policy != "B0" and jet_start.get("guard") != wanted:
        fail("guard_pairing", f"{policy} needs helper guard {wanted!r}, found {jet_start.get('guard')!r}")
    if policy != "B0" and start.get("guard") not in (None, REQUESTER_GUARD.get(policy, "common")):
        fail("guard_pairing", f"requester run_start guard {start.get('guard')!r} does not match {policy}")
    guard = jet_start.get("guard")
    for e in jetson:
        if e.get("event_type") in ("admission", "queue", "guard"):
            for reason in (e.get("failure_reason"), e.get("reason")):
                if reason in GUARD_REASONS and GUARD_REASONS[reason] != guard:
                    fail("guard_reason", f"{reason} appears under the {guard!r} guard")
        if e.get("event_type") == "guard" and e.get("guard") not in (None, guard):
            fail("guard_reason", f"guard event for {e.get('guard')!r} under the {guard!r} guard")
    stale = expect.get("stale_ns")
    for e in jetson:
        if (stale is not None and e.get("event_type") == "guard" and e.get("reason") == "STALE_FOREGROUND_STATE"
                and "sample_age_ns" in e and e["sample_age_ns"] < stale):
            fail("stale_age", f"request {e['request_id']}: stale refusal at sample age {e['sample_age_ns']} ns < {stale}")
    # refused work never dispatches (a refused key with no later accept)
    accepted = {e["request_id"] for e in jetson if e.get("event_type") == "admission" and e.get("action") == "accept"}
    dispatched_ids = {e["request_id"] for e in jetson if e.get("event_type") == "dispatch"}
    for e in jetson:
        if (e.get("event_type") == "admission" and e.get("action") == "refuse" and e["request_id"] not in accepted
                and e["request_id"] in dispatched_ids):
            fail("refused_never_dispatches", f"request {e['request_id']}: dispatch after a refused admission")
    dispatched = {e["request_id"] for e in jetson if e.get("event_type") == "dispatch"}
    for e in jetson:
        if (e.get("event_type") == "guard" and e.get("action") in ("refuse", "recheck_refuse")
                and e["request_id"] in dispatched):
            fail("refused_never_dispatches", f"request {e['request_id']}: dispatch after a guard {e['action']}")
    # digests equal across files
    digests = {name: e.get("policy_config_sha256") for name, e in (("pi", start), ("jetson", jet_start)) if e}
    if len(set(digests.values())) != 1 or None in digests.values():
        fail("policy_digest", f"policy config digests differ or are missing: {digests}")
    # parallel variant
    if policy == "par-nano":
        for rid, rows in validations.items():
            if sum(bool(v.get("committed")) for v in rows) > 1:
                fail("par_single_commit", f"request {rid}: more than one commit")
        for rid, rows in starts.items():
            for s in rows:
                if not any(e.get("attempt_number") == s.get("attempt_number") for e in ends.get(rid, [])):
                    fail("par_losing_traced", f"request {rid}: a remote branch was started but never ended")
        work_ends = _group(pi, "work_end")
        for rid in _group(pi, "dispatch"):
            if rid not in work_ends:
                fail("par_losing_traced", f"request {rid}: local branch dispatched without a work_end")


def check_foreground(foreground, expect, out):
    def fail(rule, message):
        out.append({"rule": rule, "message": message})

    start = _start(foreground)
    if start.get("role") != "foreground":
        fail("foreground_role", "foreground trace run_start role is not 'foreground'")
    releases, terminals, release_seq = defaultdict(list), defaultdict(list), {}
    for e in foreground:
        if e.get("event_type") == "foreground_release":
            releases[e["schedule_index"]].append(e)
            release_seq[e["schedule_index"]] = e["event_seq"]
        elif e.get("event_type") == "foreground_terminal":
            terminals[e["schedule_index"]].append(e)
    for index, rows in releases.items():
        if len(rows) != 1:
            fail("foreground_release", f"schedule index {index}: {len(rows)} releases")
    for index, rows in terminals.items():
        if len(rows) > 1:
            fail("foreground_terminal", f"schedule index {index}: {len(rows)} terminals")
        if index not in releases:
            fail("foreground_terminal", f"schedule index {index}: terminal without a release")
        elif rows[0]["event_seq"] < release_seq[index]:
            fail("foreground_terminal", f"schedule index {index}: terminal before release")
    jobs = expect.get("foreground_jobs")
    if jobs is not None:
        missing = [i for i in range(jobs) if i not in releases]
        if missing:
            fail("foreground_release", f"{len(missing)} schedule indices have no release (first {missing[:3]})")
        extra = [i for i in releases if i >= jobs]
        if extra:
            fail("foreground_release", f"releases beyond the schedule length: {extra[:3]}")
    end = next((e for e in foreground if e.get("event_type") == "run_end"), None)
    if end is None:
        fail("foreground_run_end", "foreground trace has no run_end")
    elif end.get("outcome") == "completed":
        for index in releases:
            if index not in terminals:
                fail("foreground_terminal", f"schedule index {index}: no terminal in a completed run")


def check_policy(pi=None, jetson=None, foreground=None, expect=None):
    expect, out = expect or {}, []
    if pi is not None and jetson is not None:
        check_requester_policy(pi, jetson, expect, out)
    if foreground is not None and not expect.get("foreground_scripted"):
        check_foreground(foreground, expect, out)
    return out


UNOBSERVED_RULES = ("withdrawn_after_local_win",)
RULE_POLICY = "par-nano"


def _key(event):
    return (event.get("request_id"), event.get("attempt_number"))


def withdrawn_after_local_win(pi):
    """W: the attempts the requester withdrew after the local result won. Keys (request ID, attempt number) whose Pi
    `rpc_end` has status CANCELLED with `requester_cancelled` true, whose request has a committed local
    `result_validation` with an `event_seq` below that `rpc_end`'s, and whose `app_terminal` is SUCCESS won by local."""
    local_commit = defaultdict(list)
    for e in pi:
        if e.get("event_type") == "result_validation" and e.get("committed") is True and e.get("route") == "local":
            local_commit[e.get("request_id")].append(e.get("event_seq"))
    won = {e.get("request_id") for e in pi if e.get("event_type") == "app_terminal"
           and e.get("reason") == "SUCCESS" and e.get("winner_route") == "local"}
    out = {}
    for e in pi:
        if (e.get("event_type") == "rpc_end" and e.get("status") == "CANCELLED" and e.get("requester_cancelled") is True
                and e.get("request_id") in won and e.get("event_seq") is not None
                and any(s is not None and s < e["event_seq"] for s in local_commit.get(e.get("request_id"), ()))):
            out[_key(e)] = e
    return out


def apply_unobserved_rule(report, pi, jetson, expect):
    """Apply the owner-approved prospective par-nano rule (`unobserved_send_rule: withdrawn_after_local_win`) to a
    `trace_check` report in place and return the extra policy violations. U, the unobserved sends, must be a subset of
    W, the withdrawn attempts; only then is the `unobserved_send` expectation failure cleared. Any other policy keeps
    the default expectation of 0, and the key is refused there. Raises ValueError for an unknown rule name or for the
    key combined with `unobserved_send` or `unobserved_send_max`."""
    rule = expect.get("unobserved_send_rule")
    if rule is None:
        return []
    if rule not in UNOBSERVED_RULES:
        raise ValueError(f"unknown unobserved_send_rule {rule!r}; known: {UNOBSERVED_RULES}")
    clash = [k for k in ("unobserved_send", "unobserved_send_max") if k in expect]
    if clash:
        raise ValueError(f"unobserved_send_rule cannot be combined with {clash}")
    policy = _start(pi).get("policy")
    if policy != RULE_POLICY:
        return [{"rule": "unobserved_send_rule_not_applicable",
                 "message": f"unobserved_send_rule {rule!r} applies to {RULE_POLICY} only, not {policy!r}"}]
    unobserved = {(u["request_id"], u["attempt_number"]) for u in report.get("unobserved_send", [])}
    withdrawn = withdrawn_after_local_win(pi)
    explained, unexplained = unobserved & set(withdrawn), unobserved - set(withdrawn)
    starts = {_key(e): e for e in pi if e.get("event_type") == "rpc_start"}
    sends = {_key(e): e for e in jetson if e.get("event_type") == "waiter_end" and e.get("outcome") == "sent_ok"}
    report["par_withdrawal"] = {
        "rule": rule, "unobserved_send": len(unobserved), "explained": len(explained),
        "unexplained": [{"request_id": r, "attempt_number": n} for r, n in sorted(unexplained, key=str)],
        "withdrawn_after_local_win": len(withdrawn),
        "diagnostic_not_a_pass_criterion": [
            {"request_id": r, "attempt_number": n,
             "pi_attempt_ms_at_cancel": round((withdrawn[(r, n)]["monotonic_ns"] - starts[(r, n)]["monotonic_ns"]) / 1e6, 3)
             if (r, n) in starts and "monotonic_ns" in withdrawn[(r, n)] and "monotonic_ns" in starts[(r, n)] else None,
             "helper_send_check_ns": sends.get((r, n), {}).get("send_check_ns")}
            for r, n in sorted(explained, key=str)]}
    if unexplained:
        return [{"rule": "unobserved_send_unexplained",
                 "message": f"{len(unexplained)} unobserved send(s) not withdrawn after a local win: "
                            + ", ".join(f"{r} attempt {n}" for r, n in sorted(unexplained, key=str)[:5])}]
    for result in report.get("expectations", []):
        if result.get("expect") == "unobserved_send" and not result.get("ok"):
            result.update(ok=True, cleared_by=rule)
    report["violations"] = [v for v in report["violations"]
                            if not (v["rule"] == "expectation" and '"unobserved_send"' in v["message"])]
    report["pass"] = not report["violations"]
    return []


def full_report(pi, jetson, foreground=None, expect=None, proxy=None):
    """The Week 2 report plus the policy, guard, parallel and foreground rules (what the CLI writes)."""
    expect = expect or {}
    report = trace_check.check(pi, jetson, proxy, expect)
    limit = expect.get("unobserved_send_max")       # a cross-clock late result is allowed, within this bound
    if limit is not None and report["counts"].get("unobserved_send", 0) <= limit:
        report["violations"] = [v for v in report["violations"]
                                if not (v["rule"] == "expectation" and '"unobserved_send"' in v["message"])]
        report["pass"] = not report["violations"]
    extra = apply_unobserved_rule(report, pi, jetson, expect) + check_policy(pi, jetson, foreground, expect)
    report["policy_violations"] = extra
    report["pass"] = report["pass"] and not extra
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Week 2 checker plus Week 3 policy and foreground invariants")
    parser.add_argument("--pi", type=Path, required=True)
    parser.add_argument("--jetson", type=Path, required=True)
    parser.add_argument("--foreground", type=Path)
    parser.add_argument("--proxy", type=Path)
    parser.add_argument("--expect", type=Path)
    parser.add_argument("--out", type=Path, default=Path("check.json"))
    args = parser.parse_args(argv)
    expect = json.loads(args.expect.read_text()) if args.expect else {}
    pi, jetson = trace_check.load(args.pi), trace_check.load(args.jetson)
    foreground = trace_check.load(args.foreground) if args.foreground else None
    proxy = trace_check.load(args.proxy) if args.proxy else None
    report = full_report(pi, jetson, foreground, expect, proxy)
    extra = report["policy_violations"]
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"{'PASS' if report['pass'] else 'FAIL'}: {len(report['violations'])} + {len(extra)} violation(s) -> {args.out}")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
