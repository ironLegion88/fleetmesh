"""Week 2 trace checker: verifies Pi, helper and proxy JSONL traces against the runtime contract.

`python -m fleetmesh.trace_check --pi pi.jsonl --jetson jetson.jsonl [--proxy proxy.jsonl] --expect scenario.json
[--out check.json]` writes `check.json` and exits nonzero on any violation or unmet expectation.

Timestamps are compared only within a node (each node has its own monotonic clock). Cross-node checks join on
request ID and attempt number, never on time. A helper `sent_ok` whose Pi `rpc_end` is not OK is accepted and
counted as `unobserved_send` (the cross-clock late result: the Pi's relative timeout can expire before the
helper's view of the deadline).

Expectation file (all keys optional): {"offers": N, "terminal_reasons": {"SUCCESS": 3}, "unobserved_send": N (default 0: an unexpected one fails),
"require": [{"node": "pi"|"jetson"|"proxy", "match": {...fields...}, "count": N}]}. `match` is a subset match on an
event's fields; `count` omitted means at least one.
"""

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

from .telemetry import COMMON, EVENTS, SCHEMA_VERSION, validate_fields

# Event fields that are past timestamps on the emitting node's clock: never later than the event itself.
PAST_FIELDS = {"offer": ("release_ns", "handled_ns"), "admission": ("entry_ns",),
               "work_end": ("dispatch_ns", "physical_done_ns", "publish_check_ns"),
               "waiter_end": ("send_check_ns",), "app_terminal": ("terminal_ns",),
               "result_validation": ("commit_check_ns",)}
DISPOSITIONS = ("EXECUTED", "ATTACHED", "REPLAYED")


def load(path):
    rows = []
    with Path(path).open(encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    rows.append({"_parse_error": f"line {number}: {exc}"})
    return rows


class Report:
    def __init__(self):
        self.violations = []
        self.counts = Counter()
        self.unobserved = []

    def fail(self, rule, message, event=None):
        item = {"rule": rule, "message": message}
        if event is not None:
            item.update(node=event.get("node"), event_seq=event.get("event_seq"), event_type=event.get("event_type"))
        self.violations.append(item)


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def check_common(report, events, node, label):
    """Schema, common fields, one run, strictly increasing event_seq, one boot and process, same-node times."""
    previous_seq = previous_ns = None
    starts = [e for e in events if e.get("event_type") == "run_start"]
    for event in events:
        if "_parse_error" in event:
            report.fail("schema", f"{label}: {event['_parse_error']}")
            continue
        missing = [name for name in COMMON if name not in event]
        if missing:
            report.fail("schema", f"{label}: missing common fields {missing}", event)
            continue
        if event["schema_version"] != SCHEMA_VERSION or event["event_type"] not in EVENTS:
            report.fail("schema", f"{label}: bad schema_version or event_type", event)
            continue
        if event["node"] != node:
            report.fail("clock-domain", f"{label}: expected node {node!r}, found {event['node']!r}", event)
        body = {k: v for k, v in event.items() if k not in COMMON}
        try:
            validate_fields(event["event_type"], body)
        except ValueError as exc:
            report.fail("schema", f"{label}: {exc}", event)
        if not _is_int(event["event_seq"]) or (previous_seq is not None and event["event_seq"] <= previous_seq):
            report.fail("event_seq", f"{label}: event_seq not strictly increasing", event)
        if not _is_int(event["monotonic_ns"]) or (previous_ns is not None and event["monotonic_ns"] < previous_ns):
            report.fail("monotonic", f"{label}: monotonic_ns went backwards", event)
        previous_seq = event["event_seq"] if _is_int(event["event_seq"]) else previous_seq
        previous_ns = event["monotonic_ns"] if _is_int(event["monotonic_ns"]) else previous_ns
        for name in PAST_FIELDS.get(event["event_type"], ()):
            if name in event and _is_int(event["monotonic_ns"]) and event[name] > event["monotonic_ns"]:
                report.fail("clock-domain", f"{label}: {name} is later than the event's own clock reading", event)
    if label != "proxy":
        if len(starts) != 1 or not events or events[0].get("event_type") != "run_start":
            report.fail("run_start", f"{label}: expected exactly one run_start, first")
        elif not all(_is_int(starts[0].get(name)) or isinstance(starts[0].get(name), str)
                     for name in ("process_id", "boot_id")):
            report.fail("run_start", f"{label}: run_start lacks boot_id or process_id", starts[0])
        if not events or events[-1].get("event_type") != "run_end":
            report.fail("run_end", f"{label}: trace does not end with run_end")
    return starts[0] if starts else {}


def _by_request(events, event_type):
    grouped = defaultdict(list)
    for event in events:
        if event.get("event_type") == event_type and "request_id" in event:
            grouped[event["request_id"]].append(event)
    return grouped


def _retry_fits(placement):
    """The retry gate is exact on the placement's own numbers: caller wait (C - reserve - t) > remote estimate."""
    estimate, wait = placement.get("remote_estimate_ns"), placement.get("caller_wait_ns")
    return estimate is not None and wait is not None and wait > estimate


def check_local_lane(report, pi):
    """Every local `dispatch` follows an enqueue, is unique, and has a `work_end` with physical completion."""
    queues, dispatches, work_ends = _by_request(pi, "queue"), _by_request(pi, "dispatch"), _by_request(pi, "work_end")
    disrupted = any(e.get("event_type") == "run_end" and e.get("outcome") != "completed" for e in pi)
    for rid, rows in dispatches.items():
        report.counts["local_dispatches"] += len(rows)
        if len(rows) > 1:
            report.fail("local_dispatch", f"request {rid}: {len(rows)} local dispatches", rows[1])
        enqueue = next((q for q in queues.get(rid, []) if q.get("action") == "enqueue"), None)
        if enqueue is None or enqueue["event_seq"] > rows[0]["event_seq"]:
            report.fail("local_dispatch", f"request {rid}: local dispatch without a prior enqueue", rows[0])
        if any(q.get("action") in ("expire", "refuse") for q in queues.get(rid, [])):
            report.fail("local_dispatch", f"request {rid}: local dispatch after queue expire or refuse", rows[0])
        ends = work_ends.get(rid, [])
        if not disrupted and not any("physical_done_ns" in w for w in ends):
            report.fail("local_work_end", f"request {rid}: local dispatch without work_end physical_done_ns", rows[0])
        for w in ends:
            if "physical_done_ns" in w and "dispatch_ns" in w and w["physical_done_ns"] < w["dispatch_ns"]:
                report.fail("local_work_end", f"request {rid}: physical completion before dispatch", w)
    for rid in work_ends:
        if rid not in dispatches:
            report.fail("local_work_end", f"request {rid}: work_end without a dispatch", work_ends[rid][0])


def check_requester(report, pi, start, expect):
    limits = start.get("limits", {})
    offers = [e for e in pi if e.get("event_type") == "offer"]
    terminals = _by_request(pi, "app_terminal")
    report.counts["offers"] = len(offers)
    offered = Counter(e.get("request_id") for e in offers)
    if any(count > 1 for count in offered.values()):
        report.fail("offers", "duplicate offered request_id")
    if expect.get("offers") is not None and len(offers) != expect["offers"]:
        report.fail("offers", f"offers {len(offers)} != schedule length {expect['offers']}")
    for rid in offered:
        if len(terminals.get(rid, [])) != 1:
            report.fail("one_terminal", f"request {rid}: {len(terminals.get(rid, []))} app_terminal events")
    for rid in terminals:
        if rid not in offered:
            report.fail("one_terminal", f"app_terminal for unoffered request {rid}")
    for rid, rows in terminals.items():
        report.counts[f"terminal:{rows[0].get('reason')}"] += 1
    starts, ends = _by_request(pi, "rpc_start"), _by_request(pi, "rpc_end")
    placements, validations = _by_request(pi, "placement"), _by_request(pi, "result_validation")
    disrupted = any(e.get("event_type") == "run_end" and e.get("outcome") != "completed" for e in pi)
    for offer in offers:
        rid = offer.get("request_id")
        started = starts.get(rid, [])
        attempts = [e.get("attempt_number") for e in started]
        if any(a not in (1, 2) for a in attempts) or len(set(attempts)) != len(attempts):
            report.fail("attempts", f"request {rid}: attempts {attempts} outside {{1, 2}} or repeated", offer)
        if 2 in attempts and 1 not in attempts:
            report.fail("attempts", f"request {rid}: attempt 2 without attempt 1", offer)
        first_end = next((e for e in ends.get(rid, []) if e.get("attempt_number") == 1), None)
        if 2 in attempts:
            second = next(e for e in started if e["attempt_number"] == 2)
            retry = [p for p in placements.get(rid, []) if p.get("phase") == "retry" and p.get("decision") == "remote"]
            if first_end is None or first_end.get("status") != "UNAVAILABLE" or first_end["event_seq"] > second["event_seq"]:
                report.fail("retry_gate", f"request {rid}: attempt 2 without a prior attempt-1 UNAVAILABLE", second)
            elif len(retry) != 1 or not _retry_fits(retry[0]):
                report.fail("retry_gate", f"request {rid}: attempt 2 without a fitting retry placement", second)
            if any(v.get("committed") and v["event_seq"] < second["event_seq"] for v in validations.get(rid, [])):
                report.fail("retry_gate", f"request {rid}: attempt 2 after a commit", second)
            report.counts["retries"] += 1
        for event in started:
            if not disrupted and not any(e.get("attempt_number") == event.get("attempt_number")
                                         for e in ends.get(rid, [])):
                report.fail("rpc_pairing", f"request {rid}: rpc_start without rpc_end", event)
        fallbacks = [p for p in placements.get(rid, []) if p.get("phase") == "fallback" and p.get("decision") == "local"]
        if len(fallbacks) > 1:
            report.fail("fallback", f"request {rid}: {len(fallbacks)} fallbacks", offer)
        report.counts["fallbacks"] += len(fallbacks)
        committed = [v for v in validations.get(rid, []) if v.get("committed")]
        if len(committed) > 1:
            report.fail("commit", f"request {rid}: {len(committed)} commits", offer)
        for v in committed:
            if not v["commit_check_ns"] < v["cutoff_ns"]:
                report.fail("commit", f"request {rid}: committed at or after the cutoff", v)
        for v in validations.get(rid, []):
            if v.get("route") == "remote" and not any(
                    e.get("attempt_number") == v.get("attempt_number") and e.get("status") == "OK"
                    for e in ends.get(rid, [])):
                report.fail("commit", f"request {rid}: remote result without an OK rpc_end", v)
        for terminal in terminals.get(rid, []):
            if bool(terminal.get("retry_used")) != (2 in attempts) or bool(terminal.get("fallback_used")) != bool(fallbacks):
                report.fail("terminal", f"request {rid}: retry_used or fallback_used disagrees with the trace", terminal)
            if terminal.get("reason") == "SUCCESS" and not committed:
                report.fail("terminal", f"request {rid}: SUCCESS without a commit", terminal)
    check_local_lane(report, pi)
    cap = limits.get("inflight_cap")
    for offer in offers:
        overflow = any(t.get("reason") == "REQUESTER_OVERFLOW" for t in terminals.get(offer.get("request_id"), []))
        if cap is not None and not overflow and offer.get("in_flight", 0) >= cap:
            report.fail("occupancy", "in-flight beyond the cap for an admitted offer", offer)
    for event in pi:
        if event.get("event_type") in ("placement", "queue"):
            pending, active = event.get("local_pending", event.get("pending")), event.get("local_active", event.get("active"))
            if pending is not None and pending > limits.get("local_max_pending", pending):
                report.fail("occupancy", "local lane pending beyond local_max_pending", event)
            if active is not None and active > limits.get("local_workers", active):
                report.fail("occupancy", "local lane active beyond local_workers", event)


def check_helper(report, jetson, start):
    limits = start.get("limits", {})
    admissions, dispatches = _by_request(jetson, "admission"), _by_request(jetson, "dispatch")
    work_ends, queues = _by_request(jetson, "work_end"), _by_request(jetson, "queue")
    disrupted = any(e.get("event_type") == "run_end" and e.get("outcome") != "completed" for e in jetson)
    expiry = {}
    for rid, rows in admissions.items():
        accepts = [r for r in rows if r.get("action") == "accept"]
        if accepts:
            expiry[rid] = accepts[0].get("work_expiry_ns")
        for r in accepts:
            need = ("entry_ns", "rpc_remaining_ns", "remaining_validity_ns", "waiter_deadline_ns", "work_expiry_ns")
            if any(name not in r for name in need):
                report.fail("expiry", f"request {rid}: accept admission lacks timing fields", r)
            elif (r["waiter_deadline_ns"] != r["work_expiry_ns"] or r["work_expiry_ns"] - r["entry_ns"]
                  != min(r["remaining_validity_ns"], r["rpc_remaining_ns"])):
                report.fail("expiry", f"request {rid}: E - entry != min(validity, rpc_remaining)", r)
    waiter_ends = _by_request(jetson, "waiter_end")
    if not disrupted:
        invocations = sum(1 for e in jetson if e.get("event_type") == "admission")
        ends = sum(1 for e in jetson if e.get("event_type") == "waiter_end")
        if invocations != ends:
            report.fail("waiter_end", f"{invocations} handler invocations (admission events) but {ends} waiter_end events")
        for rid, rows in admissions.items():
            if len(rows) != len(waiter_ends.get(rid, [])):
                report.fail("waiter_end", f"request {rid}: {len(rows)} admissions, {len(waiter_ends.get(rid, []))} waiter_end", rows[0])
    for rid, rows in dispatches.items():
        report.counts["dispatches"] += len(rows)
        if len(rows) > 1:
            report.fail("dispatch", f"request {rid}: {len(rows)} dispatches", rows[1])
        first_accept = next((r for r in admissions.get(rid, []) if r.get("action") == "accept"), None)
        if first_accept is None or first_accept["event_seq"] > rows[0]["event_seq"]:
            report.fail("dispatch", f"request {rid}: dispatch without a prior accepted admission", rows[0])
        if rid in expiry and expiry[rid] is not None and not rows[0]["monotonic_ns"] < expiry[rid]:
            report.fail("dispatch", f"request {rid}: dispatch at or after E", rows[0])
        for q in queues.get(rid, []):
            if q.get("action") in ("expire", "guard_refuse"):
                report.fail("dispatch", f"request {rid}: dispatch after queue {q['action']}", rows[0])
        if not disrupted and not any("physical_done_ns" in w for w in work_ends.get(rid, [])):
            report.fail("work_end", f"request {rid}: dispatch without work_end physical_done_ns", rows[0])
    for rid, rows in work_ends.items():
        for w in rows:
            e = w.get("work_expiry_ns", expiry.get(rid))
            if w.get("cache_published") and e is not None and not w.get("publish_check_ns", e) < e:
                report.fail("publish", f"request {rid}: cache_published at or after E", w)
    for event in jetson:
        kind = event.get("event_type")
        if kind == "waiter_end" and event.get("outcome") == "sent_ok":
            e = event.get("work_expiry_ns", expiry.get(event.get("request_id")))
            if e is not None and not event["send_check_ns"] < e:
                report.fail("send", "sent_ok at or after E", event)
            if not event["send_check_ns"] < event.get("waiter_deadline_ns", event["send_check_ns"] + 1):
                report.fail("send", "sent_ok at or after the waiter deadline", event)
        if kind in ("admission", "queue", "dispatch"):
            pending, active = event.get("pending"), event.get("active")
            if active is not None and "workers" in limits and active > limits["workers"]:
                report.fail("occupancy", "active beyond workers", event)
            if None not in (pending, active) and "max_pending" in limits and pending + active > limits[
                    "workers"] + limits["max_pending"]:
                report.fail("occupancy", "pending + active beyond workers + max_pending", event)
        if kind == "admission":
            if event.get("failure_reason") != "INGRESS_LIMIT" and event.get("ingress_active", 0) > limits.get(
                    "ingress_limit", event.get("ingress_active", 0)):
                report.fail("occupancy", "ingress_active beyond ingress_limit", event)
            for name, bound in (("ledger_keys", "dedup_max_keys"), ("live_waiters", "waiter_limit")):
                if event.get(name, 0) > limits.get(bound, event.get(name, 0)):
                    report.fail("occupancy", f"{name} beyond {bound}", event)
        if kind == "cache":
            for name, bound in (("entries", "cache_max_entries"), ("bytes", "cache_max_bytes")):
                if event.get(name, 0) > limits.get(bound, event.get(name, 0)):
                    report.fail("occupancy", f"cache {name} beyond {bound}", event)


def check_join(report, pi, jetson):
    """Pi OK joins a helper sent_ok; a helper sent_ok with no Pi OK is an `unobserved_send`."""
    sent = defaultdict(list)
    for event in jetson:
        if event.get("event_type") == "waiter_end" and event.get("outcome") == "sent_ok":
            sent[(event.get("request_id"), event.get("attempt_number"))].append(event)
    pi_starts = {(e.get("request_id"), e.get("attempt_number")) for e in pi if e.get("event_type") == "rpc_start"}
    ok_ends = defaultdict(list)
    for event in pi:
        if event.get("event_type") == "rpc_end" and event.get("status") == "OK":
            ok_ends[(event.get("request_id"), event.get("attempt_number"))].append(event)
            if event.get("disposition") not in DISPOSITIONS or event.get("origin_attempt_number") not in (1, 2):
                report.fail("join", "Pi OK without a valid disposition and origin", event)
    for key, rows in ok_ends.items():
        for ok in rows:
            if not any(s.get("disposition") == ok.get("disposition")
                       and s.get("origin_attempt_number") == ok.get("origin_attempt_number") for s in sent.get(key, [])):
                report.fail("join", f"Pi OK for request {key[0]} attempt {key[1]} has no matching helper sent_ok", ok)
    for key, rows in sent.items():
        if key not in pi_starts:
            report.fail("join", f"helper sent_ok for request {key[0]} attempt {key[1]} with no Pi attempt", rows[0])
        elif key not in ok_ends:
            report.unobserved.append({"request_id": key[0], "attempt_number": key[1]})
    report.counts["unobserved_send"] = len(report.unobserved)


def _matches(event, match):
    return all(event.get(name) == value for name, value in match.items())


def check_expectations(report, expect, nodes):
    results = []
    # an unobserved_send is an anomaly unless the scenario expects it (default 0)
    want = expect.get("unobserved_send", 0)
    got = report.counts["unobserved_send"]
    results.append({"expect": "unobserved_send", "want": want, "got": got, "ok": got == want})
    if expect.get("terminal_reasons") is not None:
        got = {k.split(":", 1)[1]: v for k, v in report.counts.items() if k.startswith("terminal:")}
        results.append({"expect": "terminal_reasons", "want": expect["terminal_reasons"], "got": got,
                        "ok": got == expect["terminal_reasons"]})
    for item in expect.get("require", []):
        got = sum(_matches(e, item["match"]) for e in nodes.get(item["node"], []))
        want = item.get("count")
        results.append({"expect": "require", "node": item["node"], "match": item["match"], "want": want,
                        "got": got, "ok": got >= 1 if want is None else got == want})
    for result in results:
        if not result["ok"]:
            report.fail("expectation", json.dumps(result, sort_keys=True))
    return results


def check(pi, jetson, proxy=None, expect=None):
    """Return the check report dict. `pass` is false when anything violated an invariant or expectation."""
    expect = expect or {}
    report = Report()
    pi_start = check_common(report, pi, "pi", "pi")
    jetson_start = check_common(report, jetson, "jetson", "jetson")
    if proxy is not None:
        check_common(report, proxy, "pi", "proxy")
    run_ids = {e.get("run_id") for rows in (pi, jetson, proxy or []) for e in rows if "run_id" in e}
    if len(run_ids) > 1:
        report.fail("run_id", f"more than one run ID: {sorted(run_ids)}")
    if pi_start.get("proto_sha256") != jetson_start.get("proto_sha256") or not pi_start.get("proto_sha256"):
        report.fail("proto_sha256", "proto_sha256 missing or different between the nodes")
    if pi_start.get("role") == "requester":
        check_requester(report, pi, pi_start, expect)
    if jetson_start:
        check_helper(report, jetson, jetson_start)
    check_join(report, pi, jetson)
    results = check_expectations(report, expect, {"pi": pi, "jetson": jetson, "proxy": proxy or []})
    return {"pass": not report.violations, "violations": report.violations, "counts": dict(report.counts),
            "unobserved_send": report.unobserved, "expectations": results,
            "run_id": next(iter(run_ids)) if len(run_ids) == 1 else None}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check Week 2 traces against the runtime contract")
    parser.add_argument("--pi", type=Path, required=True)
    parser.add_argument("--jetson", type=Path, required=True)
    parser.add_argument("--proxy", type=Path)
    parser.add_argument("--expect", type=Path, help="scenario expectation JSON")
    parser.add_argument("--out", type=Path, default=Path("check.json"))
    args = parser.parse_args(argv)
    expect = json.loads(args.expect.read_text()) if args.expect else {}
    report = check(load(args.pi), load(args.jetson), load(args.proxy) if args.proxy else None, expect)
    args.out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    print(f"{'PASS' if report['pass'] else 'FAIL'}: {len(report['violations'])} violation(s), "
          f"{report['counts'].get('unobserved_send', 0)} unobserved_send -> {args.out}")
    return 0 if report["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
