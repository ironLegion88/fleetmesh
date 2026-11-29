"""Unit tests for the rev 3 disconnect rule `unobserved_send_reset_rule: tied_to_proxy_reset` (freeze doc 11.4a)."""
import unittest

from fleetmesh import policy_check as pc

DIS = {"unobserved_send_reset_rule": "tied_to_proxy_reset"}
PAR_DIS = {"unobserved_send_rule": "withdrawn_after_local_win", **DIS}
NOISE = {"schema", "run_start", "run_end", "proxy_run_start", "proxy_run_end", "proto_sha256", "one_terminal", "waiter_end",
         "guard_pairing", "policy_digest", "run_id", "event_seq", "monotonic"}
MS = 1_000_000


def trace(policy, keys, *, status="UNAVAILABLE", sent=True, resets=None, start_ms=100):
    """A Pi trace, a helper trace and a proxy trace. Each key (request, attempt) is one remote attempt that ended
    `status` 30 ms after it started; the helper replied for each when `sent`. `resets` lists the proxy reset event times
    in ms (default: one per key, 1 ms after that attempt's start)."""
    pi = [{"event_type": "run_start", "policy": policy, "role": "requester"}]
    jet = [{"event_type": "run_start", "role": "helper"}]
    times = []
    for i, (request, attempt) in enumerate(keys):
        t = start_ms + i * 100
        times.append(t + 1)
        pi.append({"event_type": "rpc_start", "request_id": request, "attempt_number": attempt, "event_seq": 2 * i + 1,
                   "monotonic_ns": t * MS})
        pi.append({"event_type": "rpc_end", "request_id": request, "attempt_number": attempt, "status": status,
                   "event_seq": 2 * i + 2, "monotonic_ns": (t + 30) * MS})
        if sent:
            jet.append({"event_type": "waiter_end", "request_id": request, "attempt_number": attempt,
                        "outcome": "sent_ok", "send_check_ns": 7})
    marks = times if resets is None else resets
    proxy = [{"event_type": "fault", "hook": "proxy", "action": f"reset_after#{n + 1}", "monotonic_ns": int(m * MS),
              "event_seq": n} for n, m in enumerate(marks)]
    return pi, jet, proxy


def report(pi, jet, proxy, expect=DIS):
    return pc.full_report(pi, jet, None, expect, proxy)


def rules(items):
    return sorted(v["rule"] for v in items)


def extra(rep):
    return sorted(r for r in rules(rep["violations"]) + rules(rep["policy_violations"]) if r not in NOISE)


class DisconnectRuleTests(unittest.TestCase):
    def test_1_unobserved_sends_tied_to_resets_pass_for_every_policy(self):
        for policy in ("seq-nano", "par-nano", "B1", "B5"):
            pi, jet, proxy = trace(policy, [("a", 1), ("b", 1), ("c", 2)])
            rep = report(pi, jet, proxy)
            self.assertEqual(extra(rep), [], policy)
            self.assertEqual({k: rep["disconnect_reset"][k] for k in ("unobserved_send", "proxy_reset_events", "tied_to_reset")},
                             {"unobserved_send": 3, "proxy_reset_events": 3, "tied_to_reset": 3})
            self.assertTrue(all(r["ok"] for r in rep["expectations"] if r["expect"] == "unobserved_send"))

    def test_2_more_unobserved_sends_than_resets_fails(self):
        pi, jet, proxy = trace("seq-nano", [("a", 1), ("b", 1), ("c", 1)], resets=[101, 201])
        rep = report(pi, jet, proxy)
        self.assertIn("unobserved_send_exceeds_resets", extra(rep))
        self.assertIn("unobserved_send_unexplained", extra(rep))
        self.assertIn("expectation", extra(rep))
        self.assertFalse(rep["pass"])

    def test_3_one_reset_cannot_explain_two_replies(self):
        pi, jet, proxy = trace("B1", [("a", 1), ("b", 1)], resets=[101])
        rep = report(pi, jet, proxy)
        self.assertEqual(rep["disconnect_reset"]["tied_to_reset"], 1)
        self.assertEqual(len(rep["disconnect_reset"]["unexplained"]), 1)
        self.assertFalse(rep["pass"])

    def test_4_an_attempt_that_did_not_end_in_a_lost_connection_is_not_tied(self):
        for status in ("DEADLINE_EXCEEDED", "CANCELLED", "RESOURCE_EXHAUSTED"):
            pi, jet, proxy = trace("seq-nano", [("a", 1)], status=status)
            rep = report(pi, jet, proxy)
            self.assertIn("unobserved_send_unexplained", extra(rep), status)

    def test_5_a_reset_outside_the_attempt_window_does_not_tie_it(self):
        for when in (10, 200):
            pi, jet, proxy = trace("seq-nano", [("a", 1)], resets=[when])
            self.assertIn("unobserved_send_unexplained", extra(report(pi, jet, proxy)), when)

    def test_6_a_reset_just_before_the_attempt_start_within_the_slack_ties(self):
        pi, jet, proxy = trace("seq-nano", [("a", 1)], resets=[100 - 40])
        self.assertEqual(extra(report(pi, jet, proxy)), [])

    def test_7_a_reset_event_of_another_mode_is_not_a_reset(self):
        pi, jet, proxy = trace("seq-nano", [("a", 1)])
        proxy[0]["action"] = "refuse#1"
        rep = report(pi, jet, proxy)
        self.assertEqual(rep["disconnect_reset"]["proxy_reset_events"], 0)
        self.assertIn("unobserved_send_exceeds_resets", extra(rep))

    def test_8_no_proxy_trace_means_no_ties(self):
        pi, jet, _ = trace("seq-nano", [("a", 1)])
        rep = report(pi, jet, None)
        self.assertIn("unobserved_send_exceeds_resets", extra(rep))
        self.assertFalse(rep["pass"])

    def test_9_the_same_unobserved_sends_in_an_arm_without_the_key_fail(self):
        for policy in ("seq-nano", "par-nano", "B1", "B5"):
            pi, jet, proxy = trace(policy, [("a", 1), ("b", 1)])
            rep = report(pi, jet, proxy, {})
            self.assertIn("expectation", extra(rep), policy)
            self.assertNotIn("disconnect_reset", rep)
            self.assertFalse(rep["pass"])

    def test_10_no_unobserved_send_passes_with_the_key(self):
        pi, jet, proxy = trace("seq-nano", [("a", 1), ("b", 1)], sent=False)
        rep = report(pi, jet, proxy)
        self.assertEqual(extra(rep), [])
        self.assertEqual(rep["disconnect_reset"]["unobserved_send"], 0)

    def test_11_an_unrelated_violation_remains_a_failure(self):
        pi, jet, proxy = trace("seq-nano", [("a", 1)])
        rep = report(pi, jet, proxy)
        rep2 = report(pi, jet + [{"event_type": "waiter_end", "request_id": "z", "attempt_number": 1,
                                  "outcome": "sent_ok", "send_check_ns": 1}], proxy)
        self.assertEqual(extra(rep), [])
        self.assertIn("join", extra(rep2))                      # a helper send with no Pi attempt is still a join violation
        self.assertFalse(rep2["pass"])

    def test_12_par_nano_disconnect_covers_unobserved_sends_by_withdrawal_or_reset(self):
        pi, jet, proxy = trace("par-nano", [("a", 1), ("b", 1)])
        # a: a withdrawn attempt (CANCELLED after a local commit); b: tied to a reset
        for e in pi:
            if e.get("request_id") == "a" and e["event_type"] == "rpc_end":
                e.update(status="CANCELLED", requester_cancelled=True, event_seq=9)
        pi += [{"event_type": "result_validation", "request_id": "a", "route": "local", "committed": True, "event_seq": 5},
               {"event_type": "app_terminal", "request_id": "a", "reason": "SUCCESS", "winner_route": "local"}]
        rep = report(pi, jet, proxy, PAR_DIS)
        self.assertEqual(extra(rep), [])
        self.assertEqual(rep["disconnect_reset"]["explained_by_withdrawal"], 1)
        self.assertEqual(rep["disconnect_reset"]["tied_to_reset"], 1)

    def test_13_par_nano_disconnect_still_fails_for_a_send_with_neither_explanation(self):
        pi, jet, proxy = trace("par-nano", [("a", 1), ("b", 1)], status="DEADLINE_EXCEEDED")
        rep = report(pi, jet, proxy, PAR_DIS)
        self.assertIn("unobserved_send_unexplained", extra(rep))
        self.assertFalse(rep["pass"])

    def test_14_the_par_rule_alone_does_not_accept_a_reset_tied_send(self):
        pi, jet, proxy = trace("par-nano", [("a", 1)])
        rep = report(pi, jet, proxy, {"unobserved_send_rule": "withdrawn_after_local_win"})
        self.assertIn("unobserved_send_unexplained", extra(rep))

    def test_15_unknown_names_and_clashing_keys_are_refused(self):
        pi, jet, proxy = trace("seq-nano", [("a", 1)])
        with self.assertRaises(ValueError):
            report(pi, jet, proxy, {"unobserved_send_reset_rule": "anything_goes"})
        for other in ({"unobserved_send": 1}, {"unobserved_send_max": 2}):
            with self.assertRaises(ValueError):
                report(pi, jet, proxy, {**DIS, **other})

    def test_16_the_greedy_tie_finds_a_matching_when_windows_overlap(self):
        # two overlapping attempts: windows [50, 130] and [60, 140]; resets at 55 and 135 can only match a->55, b->135
        pi, jet, proxy = trace("B1", [("a", 1), ("b", 1)], resets=[55, 135])
        for e in pi:
            if e["event_type"] == "rpc_start":
                e["monotonic_ns"] = (100 if e["request_id"] == "a" else 110) * MS
            if e["event_type"] == "rpc_end":
                e["monotonic_ns"] = (130 if e["request_id"] == "a" else 140) * MS
        self.assertEqual(extra(report(pi, jet, proxy)), [])


if __name__ == "__main__":
    unittest.main()
