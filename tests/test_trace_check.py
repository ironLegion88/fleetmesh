"""Layer W: the trace checker on synthetic positive and negative traces."""

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from fleetmesh.telemetry import TraceWriter
from fleetmesh.trace_check import check, load, main

RUN = "ab" * 16
RID = "11" * 16
MS = 1_000_000
LIMITS = {"workers": 1, "max_pending": 2, "ingress_limit": 8, "ingress_headroom": 2, "waiter_limit": 2,
          "dedup_max_keys": 16, "cache_max_entries": 4, "cache_max_bytes": 1000}
PI_LIMITS = {"inflight_cap": 4, "local_workers": 1, "local_max_pending": 2}


class Node:
    """Writes valid events through the real TraceWriter with a scripted clock."""

    def __init__(self, node):
        self.now = 0
        self.stream = io.StringIO()
        self.writer = TraceWriter(node, RUN, self.stream, lambda: self.now)

    def emit(self, at, event_type, **fields):
        self.now = at
        self.writer.emit(event_type, **fields)

    @property
    def events(self):
        return [json.loads(line) for line in self.stream.getvalue().splitlines()]


def start_fields(role, limits, base):
    return dict(revision="t", site="workstation", hostname="h", boot_id=f"boot{role}", process_id=1, role=role,
                mode="x", limits=limits, proto_sha256="cd" * 32, wall_unix_ns=base)


def build(*, retry=False, late=False, offers=1):
    """A requester run of one offer (clean success, retry after UNAVAILABLE, or the cross-clock late result)."""
    pi, jet = Node("pi"), Node("jetson")
    pi.emit(1_000_000, "run_start", **start_fields("requester", PI_LIMITS, 0))
    jet.emit(5_000_000_000, "run_start", **start_fields("helper", LIMITS, 0))
    p = 1_100_000_000                       # Pi clock; the helper clock sits at a far-away base
    cutoff = p + 1000 * MS
    pi.emit(p, "offer", request_id=RID, observation_id=1, jpeg_sha256="ee" * 32, schedule_index=0, release_ns=p,
            deadline_ns=cutoff, freshness_ns=cutoff, cutoff_ns=cutoff, handled_ns=p, in_flight=0)
    attempts = [(1, "UNAVAILABLE")] if retry else [(1, "OK")]
    if retry:
        attempts.append((2, "OK"))
    h = 5_200_000_000
    for k, status in attempts:
        pi.emit(p + k * 20 * MS, "placement", request_id=RID, phase="initial" if k == 1 else "retry", decision="remote",
                reserve_ns=0, caller_wait_ns=900 * MS, remote_estimate_ns=100 * MS, local_pending=0, local_active=0)
        pi.emit(p + k * 20 * MS + 1, "rpc_start", request_id=RID, attempt_number=k, wait_for_ready=k == 2,
                timeout_ns=900 * MS, remaining_validity_ns=900 * MS)
        if status == "UNAVAILABLE":
            pi.emit(p + 22 * MS, "rpc_end", request_id=RID, attempt_number=k, status="UNAVAILABLE",
                    status_source="library", rpc_ns=MS)
            continue
        entry, rem = h, 900 * MS
        expiry = entry + rem
        first = k == 1
        jet.emit(entry + 1, "admission", request_id=RID, attempt_number=k, observation_id=1,
                 action="accept" if first else "attach", status="OK", entry_ns=entry, rpc_remaining_ns=rem,
                 remaining_validity_ns=rem, waiter_deadline_ns=expiry, work_expiry_ns=expiry, pending=0, active=0,
                 ingress_active=1, ledger_keys=1, live_waiters=1, attempt_reuse=False, jpeg_bytes=100)
        if first:
            jet.emit(entry + 2, "queue", request_id=RID, action="enqueue", pending=1, active=0, work_expiry_ns=expiry)
            jet.emit(entry + 3, "dispatch", request_id=RID, origin_attempt_number=1, queue_wait_ns=1, pending=0,
                     active=1, guard="common")
            jet.emit(entry + 50 * MS, "work_end", request_id=RID, dispatch_ns=entry + 3,
                     physical_done_ns=entry + 40 * MS, service_ns=40 * MS, outcome="success",
                     publish_check_ns=entry + 41 * MS, cache_published=True, work_expiry_ns=expiry, live_waiters=1)
        send = entry + (800 * MS if late else 60 * MS)
        jet.emit(send, "waiter_end", request_id=RID, attempt_number=k, outcome="sent_ok",
                 disposition="EXECUTED" if first else "ATTACHED", origin_attempt_number=1, status="OK",
                 send_check_ns=send, waiter_deadline_ns=expiry, work_expiry_ns=expiry, response_proto_bytes=10)
        if late:
            pi.emit(p + 900 * MS, "rpc_end", request_id=RID, attempt_number=k, status="DEADLINE_EXCEEDED",
                    status_source="library", rpc_ns=900 * MS)
            pi.emit(p + 901 * MS, "app_terminal", request_id=RID, observation_id=1, outcome="failed",
                    reason="REMOTE_FAILED", terminal_ns=p + 901 * MS, cutoff_ns=cutoff, latency_ns=901 * MS,
                    retry_used=False, fallback_used=False)
            break
        pi.emit(p + 70 * MS, "rpc_end", request_id=RID, attempt_number=k, status="OK", status_source="ok",
                disposition="EXECUTED" if first else "ATTACHED", origin_attempt_number=1, rpc_ns=60 * MS,
                response_proto_bytes=10)
        pi.emit(p + 71 * MS, "result_validation", request_id=RID, route="remote", attempt_number=k, outcome="valid",
                validation_ns=MS, commit_check_ns=p + 71 * MS, cutoff_ns=cutoff, committed=True)
        pi.emit(p + 72 * MS, "app_terminal", request_id=RID, observation_id=1, outcome="success", reason="SUCCESS",
                terminal_ns=p + 72 * MS, cutoff_ns=cutoff, latency_ns=72 * MS, winner_route="remote",
                winner_attempt=k, retry_used=retry, fallback_used=False)
    pi.emit(p + 2000 * MS, "run_end", outcome="completed", counters={})
    jet.emit(h + 2000 * MS, "run_end", outcome="completed", counters={})
    return pi.events, jet.events


def renumber(events):
    """Restore strictly increasing event_seq and a nondecreasing clock after a test inserted events."""
    top = 0
    for number, event in enumerate(events, 1):
        event["event_seq"] = number
        top = event["monotonic_ns"] = max(top, event["monotonic_ns"])
    return events


def run(pi, jet, expect=None, proxy=None):
    return check(pi, jet, proxy, expect or {"offers": 1})


def rules(report):
    return {v["rule"] for v in report["violations"]}


def find(events, event_type, **match):
    return [e for e in events if e["event_type"] == event_type and all(e.get(k) == v for k, v in match.items())]


class PositiveTests(unittest.TestCase):
    def test_clean_success(self):
        report = run(*build())
        self.assertTrue(report["pass"], report["violations"])
        self.assertEqual((report["counts"]["offers"], report["counts"]["dispatches"], report["counts"]["unobserved_send"]),
                         (1, 1, 0))

    def test_retry_after_unavailable_attaches_with_one_dispatch(self):
        report = run(*build(retry=True))
        self.assertTrue(report["pass"], report["violations"])
        self.assertEqual(report["counts"]["retries"], 1)

    def test_cross_clock_late_result_is_an_unobserved_send_not_a_violation(self):
        report = run(*build(late=True), {"offers": 1, "unobserved_send": 1,
                                         "terminal_reasons": {"REMOTE_FAILED": 1}})
        self.assertTrue(report["pass"], report["violations"])
        self.assertEqual(report["unobserved_send"], [{"request_id": RID, "attempt_number": 1}])
        self.assertTrue(all(item["ok"] for item in report["expectations"]))

    def test_proxy_trace_and_require_expectations(self):
        pi, jet = build()
        proxy = Node("pi")
        proxy.emit(10, "fault", hook="proxy", action="pass#1")
        report = run(pi, jet, {"offers": 1, "require": [
            {"node": "proxy", "match": {"event_type": "fault", "action": "pass#1"}, "count": 1},
            {"node": "jetson", "match": {"event_type": "dispatch"}, "count": 1},
            {"node": "pi", "match": {"event_type": "rpc_end", "status": "OK"}}]}, proxy.events)
        self.assertTrue(report["pass"], report["violations"])

    def test_cli_writes_check_json_and_exit_codes(self):
        pi, jet = build()
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name, rows in (("pi", pi), ("jet", jet)):
                (tmp / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            (tmp / "expect.json").write_text(json.dumps({"offers": 1}))
            args = ["--pi", str(tmp / "pi.jsonl"), "--jetson", str(tmp / "jet.jsonl"),
                    "--expect", str(tmp / "expect.json"), "--out", str(tmp / "check.json")]
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 0)
            self.assertTrue(json.loads((tmp / "check.json").read_text())["pass"])
            (tmp / "expect.json").write_text(json.dumps({"offers": 2}))
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(main(args), 1)
            self.assertEqual(len(load(tmp / "pi.jsonl")), len(pi))


class NegativeTests(unittest.TestCase):
    def setUp(self):
        self.pi, self.jet = build()

    def mutate(self, edit, **kw):
        pi, jet = copy.deepcopy(self.pi), copy.deepcopy(self.jet)
        edit(pi, jet)
        return run(pi, jet, **kw)

    def assert_violation(self, rule, edit, **kw):
        report = self.mutate(edit, **kw)
        self.assertFalse(report["pass"])
        self.assertIn(rule, rules(report), report["violations"])

    def assert_message(self, rule, text, edit, **kw):
        report = self.mutate(edit, **kw)
        self.assertTrue(any(v["rule"] == rule and text in v["message"] for v in report["violations"]),
                        report["violations"])

    def test_zero_app_terminal_events(self):
        self.assert_message("one_terminal", "0 app_terminal", lambda pi, jet: pi.remove(find(pi, "app_terminal")[0]))

    def test_sent_ok_at_or_after_the_waiter_deadline(self):
        def edit(pi, jet):
            ended = find(jet, "waiter_end")[0]
            ended["waiter_deadline_ns"] = ended["send_check_ns"]       # E stays later: only w is violated
        self.assert_message("send", "waiter deadline", edit)

    def test_dispatch_at_or_after_expiry(self):
        def edit(pi, jet):
            find(jet, "dispatch")[0]["monotonic_ns"] = find(jet, "admission")[0]["work_expiry_ns"]
            renumber(jet)
        self.assert_message("dispatch", "at or after E", edit)

    def test_ingress_beyond_the_limit(self):
        self.assert_message("occupancy", "ingress_active",
                            lambda pi, jet: find(jet, "admission")[0].update(ingress_active=LIMITS["ingress_limit"] + 1))

    def test_pi_lane_occupancy_beyond_the_limits(self):
        self.assert_message("occupancy", "local_max_pending", lambda pi, jet: find(pi, "placement")[0].update(
            local_pending=PI_LIMITS["local_max_pending"] + 1))
        self.assert_message("occupancy", "local_workers", lambda pi, jet: find(pi, "placement")[0].update(
            local_active=PI_LIMITS["local_workers"] + 1))

    def test_inflight_beyond_the_cap(self):
        self.assert_message("occupancy", "in-flight", lambda pi, jet: find(pi, "offer")[0].update(
            in_flight=PI_LIMITS["inflight_cap"]))

    def test_retry_after_a_commit(self):
        def edit(pi, jet):
            second = find(pi, "rpc_start", attempt_number=2)[0]
            commit = copy.deepcopy(find(pi, "result_validation")[0])
            commit.update(committed=True, event_seq=second["event_seq"] - 1, monotonic_ns=second["monotonic_ns"],
                          commit_check_ns=second["monotonic_ns"] - 1)
            pi.insert(pi.index(second), commit)
        pi, jet = build(retry=True)
        edit(pi, jet)
        report = run(pi, jet)
        self.assertTrue(any(v["rule"] == "retry_gate" and "after a commit" in v["message"]
                            for v in report["violations"]), report["violations"])

    def test_retry_used_must_agree_with_the_attempts(self):
        pi, jet = build(retry=True)
        find(pi, "app_terminal")[0]["retry_used"] = False
        report = run(pi, jet)
        self.assertTrue(any(v["rule"] == "terminal" and "retry_used" in v["message"] for v in report["violations"]))
        pi, jet = build()
        find(pi, "app_terminal")[0]["retry_used"] = True
        self.assertIn("terminal", rules(run(pi, jet)))

    def test_sent_ok_with_no_pi_attempt(self):
        def edit(pi, jet):
            for event in [e for e in pi if e["event_type"] in ("rpc_start", "rpc_end")]:
                pi.remove(event)
        self.assert_message("join", "no Pi attempt", edit)

    def test_unexpected_unobserved_send_fails_every_scenario(self):
        pi, jet = build(late=True)
        report = run(pi, jet, {"offers": 1})
        self.assertFalse(report["pass"])
        self.assertIn("expectation", rules(report))
        self.assertTrue(run(pi, jet, {"offers": 1, "unobserved_send": 1})["pass"])

    def test_double_dispatch(self):
        def edit(pi, jet):
            extra = copy.deepcopy(find(jet, "dispatch")[0])
            extra["event_seq"] = 999
            jet.insert(-1, extra)
        self.assert_violation("dispatch", edit)

    def test_dispatch_for_a_refused_key(self):
        def edit(pi, jet):
            find(jet, "admission")[0].update(action="refuse", status="RESOURCE_EXHAUSTED",
                                             failure_reason="QUEUE_LIMIT")
        self.assert_violation("dispatch", edit)

    def test_dispatch_after_queue_expiry(self):
        def edit(pi, jet):
            find(jet, "queue")[0].update(action="expire")
        self.assert_violation("dispatch", edit)

    def test_dispatch_without_work_end(self):
        self.assert_violation("work_end", lambda pi, jet: jet.remove(find(jet, "work_end")[0]))

    def test_sent_ok_at_or_after_expiry(self):
        def edit(pi, jet):
            ended = find(jet, "waiter_end")[0]
            ended["send_check_ns"] = ended["work_expiry_ns"]
            ended["monotonic_ns"] = ended["work_expiry_ns"] + 1
        self.assert_violation("send", edit)

    def test_cache_published_at_or_after_expiry(self):
        def edit(pi, jet):
            work = find(jet, "work_end")[0]
            work["publish_check_ns"] = work["work_expiry_ns"]
            work["monotonic_ns"] = work["work_expiry_ns"] + 1
        self.assert_violation("publish", edit)

    def test_expiry_not_min_of_validity_and_rpc(self):
        self.assert_violation("expiry", lambda pi, jet: find(jet, "admission")[0].update(rpc_remaining_ns=1))

    def test_two_terminals_for_one_offer(self):
        def edit(pi, jet):
            extra = copy.deepcopy(find(pi, "app_terminal")[0])
            extra["event_seq"] = 999
            pi.insert(-1, extra)
        self.assert_violation("one_terminal", edit)

    def test_offers_not_equal_to_schedule_length(self):
        self.assert_violation("offers", lambda pi, jet: None, expect={"offers": 2})

    def test_commit_at_or_after_cutoff(self):
        def edit(pi, jet):
            find(pi, "result_validation")[0]["commit_check_ns"] = find(pi, "offer")[0]["cutoff_ns"]
        self.assert_violation("commit", edit)

    def test_attempt_two_without_unavailable(self):
        def edit(pi, jet):
            start = copy.deepcopy(find(pi, "rpc_start")[0])
            start.update(attempt_number=2, event_seq=900)
            pi.insert(-1, start)
        self.assert_violation("retry_gate", edit)

    def test_attempt_three(self):
        def edit(pi, jet):
            start = copy.deepcopy(find(pi, "rpc_start")[0])
            start.update(attempt_number=3, event_seq=900)
            pi.insert(-1, start)
        self.assert_violation("attempts", edit)

    def test_two_fallbacks(self):
        def edit(pi, jet):
            for seq in (901, 902):
                placement = copy.deepcopy(find(pi, "placement")[0])
                placement.update(phase="fallback", decision="local", event_seq=seq)
                pi.insert(-1, placement)
        self.assert_violation("fallback", edit)

    def test_pi_ok_without_a_helper_send(self):
        self.assert_violation("join", lambda pi, jet: jet.remove(find(jet, "waiter_end")[0]))

    def test_pi_ok_with_a_different_disposition(self):
        self.assert_violation("join", lambda pi, jet: find(jet, "waiter_end")[0].update(disposition="REPLAYED"))

    def test_occupancy_beyond_limits(self):
        self.assert_violation("occupancy", lambda pi, jet: find(jet, "admission")[0].update(live_waiters=3))
        self.assert_violation("occupancy", lambda pi, jet: find(jet, "dispatch")[0].update(active=2))

    def test_refusal_without_waiter_end(self):
        def edit(pi, jet):
            extra = copy.deepcopy(find(jet, "admission")[0])
            extra.update(action="refuse", status="RESOURCE_EXHAUSTED", failure_reason="INGRESS_LIMIT", event_seq=950)
            jet.insert(-1, extra)
        self.assert_violation("waiter_end", edit)

    def test_identityless_refusal_without_waiter_end(self):
        def edit(pi, jet):
            extra = copy.deepcopy(find(jet, "admission")[0])
            extra.update(action="refuse", status="PERMISSION_DENIED", failure_reason="PEER_NOT_ALLOWED",
                         event_seq=950)
            del extra["request_id"]
            jet.insert(-1, extra)
        self.assert_violation("waiter_end", edit)

    def test_refusal_with_its_waiter_end_passes(self):
        pi, jet = build()
        refusal = copy.deepcopy(find(jet, "admission")[0])
        refusal.update(action="refuse", status="RESOURCE_EXHAUSTED", failure_reason="INGRESS_LIMIT", event_seq=950)
        end = copy.deepcopy(find(jet, "waiter_end")[0])
        end.update(outcome="refused", status="RESOURCE_EXHAUSTED", failure_reason="INGRESS_LIMIT", event_seq=951)
        for key in ("disposition", "origin_attempt_number", "send_check_ns", "work_expiry_ns"):
            end.pop(key, None)
        report = run(pi, renumber(jet[:-1] + [refusal, end] + jet[-1:]))
        self.assertTrue(report["pass"], report["violations"])

    def test_retry_must_fit_exactly_caller_wait_above_the_estimate(self):
        pi, jet = build(retry=True)
        self.assertTrue(run(pi, jet)["pass"])
        retry = find(pi, "placement", phase="retry")[0]
        retry["caller_wait_ns"] = retry["remote_estimate_ns"] + 1
        self.assertTrue(run(pi, jet)["pass"])
        retry["caller_wait_ns"] = retry["remote_estimate_ns"]      # not strictly greater: exact boundary
        self.assertIn("retry_gate", rules(run(pi, jet)))
        retry["caller_wait_ns"] = 900 * MS
        retry["remote_estimate_ns"] = 2000 * MS
        self.assertIn("retry_gate", rules(run(pi, jet)))

    def local_lane(self, pi):
        base = find(pi, "offer")[0]["release_ns"]
        rows = [("queue", dict(action="enqueue", pending=1, active=0, work_expiry_ns=base + 1000 * MS)),
                ("dispatch", dict(origin_attempt_number=1, queue_wait_ns=1, pending=0, active=1, guard="none")),
                ("work_end", dict(dispatch_ns=base + 80 * MS, physical_done_ns=base + 90 * MS, service_ns=10 * MS,
                                  outcome="succeeded"))]
        for n, (kind, body) in enumerate(rows):
            event = copy.deepcopy(find(pi, "offer")[0])
            event = {k: v for k, v in event.items() if k in ("schema_version", "run_id", "node", "monotonic_ns")}
            event.update(event_type=kind, event_seq=800 + n, request_id=RID, **body)
            event["monotonic_ns"] = base + 95 * MS
            pi.insert(-1, event)
        renumber(pi)

    def test_local_lane_events_pass_and_need_their_pairs(self):
        pi, jet = build()
        self.local_lane(pi)
        self.assertTrue(run(pi, jet)["pass"], run(pi, jet)["violations"])
        self.assertEqual(run(pi, jet)["counts"]["local_dispatches"], 1)
        pi.remove(find(pi, "work_end")[0])
        self.assertIn("local_work_end", rules(run(pi, jet)))
        pi, jet = build()
        self.local_lane(pi)
        pi.remove(find(pi, "queue")[0])
        self.assertIn("local_dispatch", rules(run(pi, jet)))

    def test_event_seq_not_increasing(self):
        self.assert_violation("event_seq", lambda pi, jet: pi[3].update(event_seq=pi[2]["event_seq"]))

    def test_second_run_id(self):
        self.assert_violation("run_id", lambda pi, jet: jet[2].update(run_id="cd" * 16))

    def test_proto_mismatch(self):
        self.assert_violation("proto_sha256", lambda pi, jet: jet[0].update(proto_sha256="ee" * 32))

    def test_mixed_clock_domains(self):
        self.assert_violation("clock-domain", lambda pi, jet: jet[3].update(node="pi"))
        self.assert_violation("clock-domain", lambda pi, jet: find(jet, "admission")[0].update(
            entry_ns=find(jet, "admission")[0]["monotonic_ns"] + 1))

    def test_schema_violation(self):
        self.assert_violation("schema", lambda pi, jet: find(pi, "offer")[0].update(release_ns=-1))

    def test_missing_run_end(self):
        self.assert_violation("run_end", lambda pi, jet: pi.pop())


if __name__ == "__main__":
    unittest.main()
