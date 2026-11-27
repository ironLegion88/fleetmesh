import unittest

from fleetmesh import policy_check as pc

D = "d" * 64
R1, R2 = "01" * 16, "02" * 16


def pi_trace(policy, events=(), **start):
    return [{"event_type": "run_start", "policy": policy, "guard": start.pop("guard", None) or
             pc.REQUESTER_GUARD.get(policy, "common"), "policy_config_sha256": D, **start}, *events]


def jet_trace(guard, events=()):
    return [{"event_type": "run_start", "guard": guard, "policy_config_sha256": D}, *events]


def placement(rid, decision, phase="initial", eligible=("local", "remote"), excluded=None, **extra):
    return {"event_type": "placement", "request_id": rid, "phase": phase, "decision": decision,
            "eligible": list(eligible), "excluded": excluded or {}, "local_estimate_ns": 100,
            "remote_estimate_ns": 150, **extra}


def rules(violations):
    return sorted({v["rule"] for v in violations})


class PolicyInvariantTests(unittest.TestCase):
    def test_policy_invariants_accept_valid_and_flag_each_violation(self):
        ok = pc.check_policy(pi_trace("B3", [placement(R1, "local")]), jet_trace("fixed-allowance"))
        self.assertEqual(ok, [])
        valid_remote = pc.check_policy(
            pi_trace("B4", [placement(R1, "remote", eligible=("remote",), excluded={"local": "LOCAL_ESTIMATE_LATE"}),
                            {"event_type": "rpc_start", "request_id": R1, "attempt_number": 1},
                            {"event_type": "rpc_end", "request_id": R1, "attempt_number": 1, "status": "OK"}]),
            jet_trace("foreground"))
        self.assertEqual(valid_remote, [])

        def bad(policy, events, guard, **kw):
            return rules(pc.check_policy(pi_trace(policy, events), jet_trace(guard, kw.get("jet", ())),
                                         expect=kw.get("expect")))

        rpc = {"event_type": "rpc_start", "request_id": R1, "attempt_number": 1}
        self.assertIn("b0_no_rpc", bad("B0", [rpc], "common"))
        self.assertIn("b1_no_lane", bad("B1", [{"event_type": "queue", "request_id": R1, "action": "enqueue"}], "common"))
        self.assertIn("local_terminal", bad("B2", [placement(R1, "local"), rpc], "common"))
        self.assertIn("fallback_after_failure", bad("B5", [placement(R1, "remote"), placement(R1, "local", "fallback")],
                                                    "common"))
        self.assertIn("b2_no_screen", bad("B2", [placement(R1, "remote", excluded={"local": "LOCAL_ESTIMATE_LATE"})],
                                         "common"))
        self.assertIn("screen_consistency", bad("B3", [placement(R1, "remote", eligible=("local",))],
                                               "fixed-allowance"))
        self.assertIn("fastest", bad("B4", [placement(R1, "remote")], "foreground"))
        self.assertIn("guard_pairing", bad("B3", [], "common"))
        self.assertEqual(bad("B3", [], "common", expect={"guard_pairing_override": "common"}), [])
        self.assertIn("guard_reason", bad("B3", [], "fixed-allowance",
                                          jet=[{"event_type": "admission", "request_id": R1,
                                                "failure_reason": "FOREGROUND_RISK"}]))
        self.assertIn("refused_never_dispatches", bad("B4", [], "foreground", jet=[
            {"event_type": "guard", "request_id": R1, "guard": "foreground", "action": "recheck_refuse"},
            {"event_type": "dispatch", "request_id": R1}]))
        mismatch = pc.check_policy(pi_trace("B1", []), [{"event_type": "run_start", "guard": "common",
                                                          "policy_config_sha256": "e" * 64}])
        self.assertIn("policy_digest", rules(mismatch))
        parallel = bad("par-nano", [
            {"event_type": "result_validation", "request_id": R1, "committed": True},
            {"event_type": "result_validation", "request_id": R1, "committed": True},
            rpc, {"event_type": "dispatch", "request_id": R2}], "common")
        self.assertEqual(sorted(set(parallel) & {"par_single_commit", "par_losing_traced"}),
                         ["par_losing_traced", "par_single_commit"])


def fg(*events, role="foreground", end="completed"):
    rows = [{"event_type": "run_start", "role": role}]
    for seq, (kind, index) in enumerate(events, 1):
        rows.append({"event_type": f"foreground_{kind}", "schedule_index": index, "event_seq": seq})
    rows.append({"event_type": "run_end", "outcome": end})
    return rows


class ForegroundInvariantTests(unittest.TestCase):
    def test_foreground_invariants_one_release_and_terminal_per_job(self):
        good = fg(("release", 0), ("terminal", 0), ("release", 1), ("terminal", 1))
        self.assertEqual(pc.check_policy(foreground=good, expect={"foreground_jobs": 2}), [])
        for name, rows, rule in (
                ("double release", fg(("release", 0), ("release", 0), ("terminal", 0)), "foreground_release"),
                ("double terminal", fg(("release", 0), ("terminal", 0), ("terminal", 0)), "foreground_terminal"),
                ("terminal without release", fg(("terminal", 3)), "foreground_terminal"),
                ("no terminal in a completed run", fg(("release", 0)), "foreground_terminal"),
                ("wrong role", fg(("release", 0), ("terminal", 0), role="requester"), "foreground_role")):
            self.assertIn(rule, rules(pc.check_policy(foreground=rows, expect={})), name)
        self.assertIn("foreground_release", rules(pc.check_policy(foreground=good, expect={"foreground_jobs": 3})))
        # a disrupted run may leave jobs without a terminal (counted as NOT_COMPLETED in the analysis)
        disrupted = fg(("release", 0), end="disrupted")
        self.assertEqual(pc.check_policy(foreground=disrupted, expect={}), [])
        self.assertEqual(pc.check_policy(foreground=fg(("release", 0)), expect={"foreground_scripted": True}), [])


if __name__ == "__main__":
    unittest.main()
