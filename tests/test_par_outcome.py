"""Unit tests for the rev 3 par-nano timeout and expiry expectation `par_remote_outcome: local_win_withdrawn`
(freeze doc 11.4b): a withdrawn (CANCELLED) remote attempt replaces the DEADLINE_EXCEEDED requirement."""
import unittest

from fleetmesh import policy_check as pc

OUTCOME = {"par_remote_outcome": "local_win_withdrawn"}
NOISE = {"schema", "run_start", "run_end", "proto_sha256", "one_terminal", "waiter_end", "guard_pairing", "policy_digest",
         "run_id", "event_seq", "monotonic"}
MS = 1_000_000


def trace(requests=("a", "b"), *, policy="par-nano", status="CANCELLED", cancelled=True, winner="local", reason="SUCCESS",
          commit_route="local", committed=True, commit_seq=3, end_seq=5, commit_ms=60, cutoff_ms=250, timeout_ms=250):
    """A Pi trace: each request has one remote attempt (started at 0 ms) and a local result committed at `commit_ms`."""
    pi = [{"event_type": "run_start", "policy": policy, "role": "requester"}]
    for r in requests:
        pi += [{"event_type": "rpc_start", "request_id": r, "attempt_number": 1, "event_seq": 1, "monotonic_ns": 1000 * MS,
                "timeout_ns": timeout_ms * MS},
               {"event_type": "result_validation", "request_id": r, "route": commit_route, "committed": committed,
                "event_seq": commit_seq, "commit_check_ns": (1000 + commit_ms) * MS, "cutoff_ns": (1000 + cutoff_ms) * MS},
               {"event_type": "app_terminal", "request_id": r, "reason": reason, "winner_route": winner,
                "terminal_ns": (1000 + commit_ms) * MS, "cutoff_ns": (1000 + cutoff_ms) * MS}]
        end = {"event_type": "rpc_end", "request_id": r, "attempt_number": 1, "status": status, "event_seq": end_seq,
               "monotonic_ns": (1000 + commit_ms + 1) * MS}
        if cancelled is not None:
            end["requester_cancelled"] = cancelled
        pi.append(end)
    return pi


def check(pi, expect=OUTCOME):
    out = []
    pc.check_par_remote_outcome(pi, expect, out)
    return sorted(v["rule"] for v in out)


class ParOutcomeTests(unittest.TestCase):
    def test_1_a_withdrawn_remote_after_a_local_win_before_the_cutoff_passes(self):
        self.assertEqual(check(trace()), [])

    def test_2_cancelled_without_requester_cancelled_fails(self):
        for flag in (False, None):
            rules = check(trace(cancelled=flag))
            self.assertIn("par_cancelled_without_withdrawal", rules, flag)
            self.assertIn("par_no_withdrawal", rules, flag)

    def test_3_cancelled_with_a_remote_winner_fails(self):
        rules = check(trace(winner="remote", commit_route="remote"))
        self.assertIn("par_remote_won", rules)
        self.assertIn("par_cancelled_without_withdrawal", rules)

    def test_4_a_remote_win_beside_valid_withdrawals_fails(self):
        pi = trace(("a",)) + trace(("b",))[1:]
        for e in pi:
            if e.get("request_id") == "b" and e["event_type"] == "app_terminal":
                e["winner_route"] = "remote"
        self.assertIn("par_remote_won", check(pi))

    def test_5_cancelled_without_a_local_commit_fails(self):
        rules = check(trace(winner=None, reason="ALL_ROUTES_FAILED", committed=False))
        self.assertIn("par_cancelled_without_withdrawal", rules)

    def test_6_a_local_commit_after_the_cancel_in_event_order_fails(self):
        self.assertIn("par_cancelled_without_withdrawal", check(trace(commit_seq=9, end_seq=5)))

    def test_7_a_local_commit_after_the_request_cutoff_fails(self):
        self.assertIn("par_local_after_cutoff", check(trace(commit_ms=260, cutoff_ms=250, timeout_ms=400)))

    def test_8_a_local_commit_after_the_remote_attempt_deadline_fails(self):
        self.assertIn("par_local_after_cutoff", check(trace(commit_ms=150, cutoff_ms=250, timeout_ms=100)))

    def test_9_an_arm_with_no_withdrawal_at_all_fails(self):
        pi = trace(status="DEADLINE_EXCEEDED", cancelled=False)
        self.assertEqual(check(pi), ["par_no_withdrawal"])

    def test_10_other_remote_endings_beside_a_withdrawal_are_allowed(self):
        pi = trace(("a",)) + trace(("b",), status="UNAVAILABLE", cancelled=False)[1:]
        self.assertEqual(check(pi), [])

    def test_11_the_key_on_another_policy_is_refused(self):
        for policy in ("seq-nano", "B1", "B5"):
            self.assertEqual(check(trace(policy=policy)), ["par_remote_outcome_not_applicable"], policy)

    def test_12_an_unknown_name_is_refused(self):
        with self.assertRaises(ValueError):
            check(trace(), {"par_remote_outcome": "anything_goes"})

    def test_13_full_report_carries_the_rule_as_a_policy_violation(self):
        jet = [{"event_type": "run_start", "role": "helper"}]
        good = pc.full_report(trace(), jet, None, OUTCOME)
        bad = pc.full_report(trace(cancelled=False), jet, None, OUTCOME)
        self.assertNotIn("par_cancelled_without_withdrawal", [v["rule"] for v in good["policy_violations"]])
        self.assertIn("par_cancelled_without_withdrawal", [v["rule"] for v in bad["policy_violations"]])
        self.assertFalse(bad["pass"])

    def test_14_without_the_key_nothing_is_added(self):
        jet = [{"event_type": "run_start", "role": "helper"}]
        rep = pc.full_report(trace(cancelled=False), jet, None, {})
        self.assertNotIn("par_no_withdrawal", [v["rule"] for v in rep["policy_violations"]])


if __name__ == "__main__":
    unittest.main()
