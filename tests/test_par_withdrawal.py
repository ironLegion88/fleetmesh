"""Unit tests for the prospective par-nano rule `unobserved_send_rule: withdrawn_after_local_win` (freeze doc 11.4)."""
import json
from pathlib import Path
import tempfile
import unittest

from fleetmesh import policy_check as pc

RULE = {"unobserved_send_rule": "withdrawn_after_local_win"}


def trace(policy, keys, *, status="CANCELLED", cancelled=True, winner="local", reason="SUCCESS", commit_seq=3,
          end_seq=5, commit_route="local", committed=True, sent=True, started=True):
    """A Pi and a helper trace for requests `keys` (request, attempt). Each request has one remote attempt with the
    given end status, a local commit and an app terminal; the helper sent a reply for each when `sent`."""
    pi = [{"event_type": "run_start", "policy": policy, "role": "requester"}]
    jet = [{"event_type": "run_start", "role": "helper"}]
    for request, attempt in keys:
        if started:
            pi.append({"event_type": "rpc_start", "request_id": request, "attempt_number": attempt, "event_seq": 1,
                       "monotonic_ns": 1_000_000})
        pi.append({"event_type": "result_validation", "request_id": request, "route": commit_route,
                   "committed": committed, "event_seq": commit_seq})
        end = {"event_type": "rpc_end", "request_id": request, "attempt_number": attempt, "status": status,
               "event_seq": end_seq, "monotonic_ns": 41_000_000}
        if cancelled is not None:
            end["requester_cancelled"] = cancelled
        pi.append(end)
        pi.append({"event_type": "app_terminal", "request_id": request, "reason": reason, "winner_route": winner})
        if sent:
            jet.append({"event_type": "waiter_end", "request_id": request, "attempt_number": attempt,
                        "outcome": "sent_ok", "send_check_ns": 7})
    return pi, jet


def report(pi, jet, expect=RULE):
    return pc.full_report(pi, jet, None, expect)


def rules(items):
    return sorted(v["rule"] for v in items)


NOISE = {"schema", "run_start", "run_end", "proto_sha256", "one_terminal", "waiter_end", "guard_pairing", "policy_digest"}
BASE = None            # the minimal synthetic traces carry these unrelated violations; the tests look at the rest


def extra(rep, base=None):
    """The violation rules other than the synthetic traces' constant noise."""
    return sorted(rule for rule in rules(rep["violations"]) + rules(rep["policy_violations"]) if rule not in NOISE)


class WithdrawalRuleTests(unittest.TestCase):
    def test_1_three_unobserved_sends_all_withdrawn_after_a_local_win_pass(self):
        pi, jet = trace("par-nano", [("a", 1), ("b", 1), ("c", 1)])
        rep = report(pi, jet)
        self.assertEqual(extra(rep, BASE), [])
        self.assertEqual({k: rep["par_withdrawal"][k] for k in ("unobserved_send", "explained", "withdrawn_after_local_win")},
                         {"unobserved_send": 3, "explained": 3, "withdrawn_after_local_win": 3})
        self.assertEqual(rep["par_withdrawal"]["unexplained"], [])
        self.assertTrue(all(r["ok"] for r in rep["expectations"] if r["expect"] == "unobserved_send"))

    def test_2_an_unobserved_send_that_timed_out_is_a_violation(self):
        pi, jet = trace("par-nano", [("a", 1)], status="DEADLINE_EXCEEDED", cancelled=False)
        rep = report(pi, jet)
        self.assertEqual(rep["par_withdrawal"]["unexplained"], [{"request_id": "a", "attempt_number": 1}])
        self.assertIn("unobserved_send_unexplained", extra(rep, BASE))
        self.assertIn("expectation", extra(rep, BASE))                 # the default 0 failure stays
        self.assertFalse(rep["pass"])

    def test_3_cancelled_without_requester_cancelled_is_not_a_withdrawal(self):
        for flag in (False, None):
            pi, jet = trace("par-nano", [("a", 1)], cancelled=flag)
            rep = report(pi, jet)
            self.assertEqual(rep["par_withdrawal"]["explained"], 0)
            self.assertIn("unobserved_send_unexplained", extra(rep, BASE))

    def test_4_a_remote_winner_is_not_a_withdrawal(self):
        pi, jet = trace("par-nano", [("a", 1)], winner="remote", commit_route="remote")
        self.assertIn("unobserved_send_unexplained", extra(report(pi, jet), BASE))

    def test_5_no_commit_is_not_a_withdrawal(self):
        pi, jet = trace("par-nano", [("a", 1)], winner=None, reason="ALL_ROUTES_FAILED", committed=False)
        self.assertIn("unobserved_send_unexplained", extra(report(pi, jet), BASE))

    def test_6_a_local_commit_after_the_cancelled_rpc_end_is_not_a_withdrawal(self):
        pi, jet = trace("par-nano", [("a", 1)], commit_seq=9, end_seq=5)
        self.assertIn("unobserved_send_unexplained", extra(report(pi, jet), BASE))

    def test_7_withdrawals_without_an_unobserved_send_pass(self):
        pi, jet = trace("par-nano", [("a", 1), ("b", 1)], sent=False)
        rep = report(pi, jet)
        self.assertEqual(extra(rep, BASE), [])
        self.assertEqual((rep["par_withdrawal"]["unobserved_send"], rep["par_withdrawal"]["explained"],
                          rep["par_withdrawal"]["withdrawn_after_local_win"]), (0, 0, 2))

    def test_8_explained_and_unexplained_mixed_fail_and_list_the_unexplained_keys(self):
        good_pi, good_jet = trace("par-nano", [("a", 1), ("b", 1)])
        bad_pi, bad_jet = trace("par-nano", [("c", 1)], status="UNAVAILABLE", cancelled=False)
        rep = report(good_pi + bad_pi[1:], good_jet + bad_jet[1:])
        self.assertEqual((rep["par_withdrawal"]["explained"], rep["par_withdrawal"]["unobserved_send"]), (2, 3))
        self.assertEqual(rep["par_withdrawal"]["unexplained"], [{"request_id": "c", "attempt_number": 1}])
        violation = next(v for v in rep["policy_violations"] if v["rule"] == "unobserved_send_unexplained")
        self.assertIn("c attempt 1", violation["message"])

    def test_9_a_helper_send_with_no_pi_attempt_is_still_a_join_violation(self):
        pi, jet = trace("par-nano", [("a", 1)], started=False)
        rep = report(pi, jet)
        self.assertIn("join", rules(rep["violations"]))
        self.assertEqual(rep["par_withdrawal"]["unobserved_send"], 0)

    def test_10_sequential_nano_keeps_the_default_zero(self):
        pi, jet = trace("seq-nano", [("a", 1)])
        with_key = report(pi, jet)
        self.assertIn("unobserved_send_rule_not_applicable", extra(with_key, BASE))
        self.assertIn("expectation", extra(with_key, BASE))
        self.assertNotIn("par_withdrawal", with_key)
        without = report(pi, jet, {})
        self.assertIn("expectation", extra(without, BASE))
        self.assertNotIn("unobserved_send_rule_not_applicable", extra(without, BASE))

    def test_11_other_policies_refuse_the_key(self):
        for policy in ("B1", "B5", "B0"):
            pi, jet = trace(policy, [("a", 1)])
            self.assertIn("unobserved_send_rule_not_applicable", extra(report(pi, jet), BASE), policy)

    def test_12_the_key_cannot_be_combined_and_unknown_rules_are_refused(self):
        pi, jet = trace("par-nano", [("a", 1)])
        for other in ({"unobserved_send": 1}, {"unobserved_send_max": 2}):
            with self.assertRaises(ValueError):
                report(pi, jet, {**RULE, **other})
        with self.assertRaises(ValueError):
            report(pi, jet, {"unobserved_send_rule": "anything_goes"})

    def test_13_the_cli_writes_the_par_withdrawal_block(self):
        pi, jet = trace("par-nano", [("a", 1), ("b", 1)])
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for name, rows in (("pi.jsonl", pi), ("jet.jsonl", jet)):
                (tmp / name).write_text("".join(json.dumps(e) + "\n" for e in rows))
            (tmp / "expect.json").write_text(json.dumps(RULE))
            pc.main(["--pi", str(tmp / "pi.jsonl"), "--jetson", str(tmp / "jet.jsonl"), "--expect",
                     str(tmp / "expect.json"), "--out", str(tmp / "check.json")])
            block = json.loads((tmp / "check.json").read_text())["par_withdrawal"]
        self.assertEqual((block["unobserved_send"], block["explained"], block["withdrawn_after_local_win"]), (2, 2, 2))
        self.assertEqual(block["unexplained"], [])

    def test_14_par_nano_without_the_key_still_fails_on_the_default_zero(self):
        pi, jet = trace("par-nano", [("a", 1), ("b", 1), ("c", 1)])
        rep = report(pi, jet, {})                                # the four excluded calibration attempts: no key
        self.assertIn("expectation", extra(rep, BASE))
        self.assertFalse(rep["pass"])
        self.assertNotIn("par_withdrawal", rep)
        want = next(r for r in rep["expectations"] if r["expect"] == "unobserved_send")
        self.assertEqual((want["want"], want["got"], want["ok"]), (0, 3, False))

    def test_15_a_withdrawn_attempt_two_passes_and_fails_when_a_condition_is_missing(self):
        pi, jet = trace("par-nano", [("a", 2)])
        self.assertEqual(extra(report(pi, jet), BASE), [])
        self.assertEqual(report(pi, jet)["par_withdrawal"]["explained"], 1)
        for broken in (dict(cancelled=False), dict(winner="remote"), dict(commit_seq=9), dict(status="OK")):
            pi, jet = trace("par-nano", [("a", 2)], **broken)
            self.assertTrue(report(pi, jet)["par_withdrawal"]["explained"] == 0 or broken == {"status": "OK"}, broken)

    def test_16_a_passing_rule_does_not_hide_an_unrelated_violation(self):
        pi, jet = trace("par-nano", [("a", 1)])
        pi.append({"event_type": "result_validation", "request_id": "a", "route": "local", "committed": True,
                   "event_seq": 4})                              # a second commit: par_single_commit
        rep = report(pi, jet)
        self.assertEqual(rep["par_withdrawal"]["unexplained"], [])
        self.assertIn("par_single_commit", extra(rep, BASE))
        self.assertFalse(rep["pass"])
        expectation = [v for v in rep["violations"] if v["rule"] == "expectation"]
        self.assertEqual(expectation, [])                       # only the unobserved_send failure was cleared

    def test_diagnostic_reports_the_pi_attempt_time_at_cancel(self):
        pi, jet = trace("par-nano", [("a", 1)])
        item = report(pi, jet)["par_withdrawal"]["diagnostic_not_a_pass_criterion"][0]
        self.assertEqual((item["pi_attempt_ms_at_cancel"], item["helper_send_check_ns"]), (40.0, 7))


if __name__ == "__main__":
    unittest.main()
