import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from fleetmesh import policy_boards as pb


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_session(tmp, specs, outcomes, clock, budget, calls, margin=5):
    """A session whose arms succeed or fail by a script keyed by attempt name; each attempt takes its estimate."""
    def run_arm(spec, attempt):
        calls.append(attempt)
        clock.t += spec["estimate_min"] * 60
        sdir = Path(tmp) / "arms" / attempt
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "raw.jsonl").write_text("raw\n")
        return {"rejected": None, "error": None, **outcomes.get(attempt, {"pass": True})}
    return pb.BoardSession(tmp, specs, run_arm, budget_min=budget, gate_margin_min=margin, clock=clock,
                           log=lambda *a: None)


def spec(name, estimate=4):
    return {"name": name, "stage": "B-X", "estimate_min": estimate, "kind": "smoke", "policy": "B1", "guard": "common"}


class BoardSessionTests(unittest.TestCase):
    def test_resume_skips_done_arms_and_repeats_failed_as_aN(self):
        with tempfile.TemporaryDirectory() as tmp:
            specs, calls, clock = [spec("a"), spec("b")], [], FakeClock()
            first = make_session(tmp, specs, {"b": {"pass": False, "error": "boom"}}, clock, 14, calls)
            self.assertEqual(first.run(), pb.EXIT_PAUSED)           # b failed, then no budget for its repeat
            self.assertEqual(calls, ["a", "b"])
            self.assertEqual(first.state["arms"]["b"]["status"], "failed")
            calls.clear()
            second = make_session(tmp, specs, {"b-a1": {"pass": False}}, FakeClock(), 30, calls)
            self.assertEqual(second.run(), pb.EXIT_FAILED)          # a skipped, b repeated once as b-a1, no third try
            self.assertEqual(calls, ["b-a1"])
            self.assertEqual([a["name"] for a in second.state["arms"]["b"]["attempts"]], ["b", "b-a1"])
            self.assertTrue((Path(tmp) / "arms" / "a" / ".done").exists())
            self.assertTrue((Path(tmp) / "arms" / "b" / "raw.jsonl").exists())     # raw data of the failure is kept
            calls.clear()
            third = make_session(tmp, specs, {}, FakeClock(), 30, calls)
            self.assertEqual(third.run(), pb.EXIT_FAILED)
            self.assertEqual(calls, [])                                # nothing left to run

    def test_budget_gate_pauses_before_an_arm_that_does_not_fit(self):
        with tempfile.TemporaryDirectory() as tmp:
            specs, calls = [spec("a"), spec("b"), spec("c")], []
            session = make_session(tmp, specs, {}, FakeClock(), 10, calls)    # a needs 4 + 5 = 9 <= 10, then 6 left
            self.assertEqual(session.run(), pb.EXIT_PAUSED)
            self.assertEqual(calls, ["a"])
            self.assertEqual((session.state["status"], session.state["paused_before"]), ("paused-budget", "b"))
            resumed = make_session(tmp, specs, {}, FakeClock(), 30, calls)
            self.assertEqual(resumed.run(), pb.EXIT_OK)
            self.assertEqual(calls, ["a", "b", "c"])

    def test_clock_bound_failure_rejects_arm_and_keeps_raw_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            session = make_session(tmp, [spec("a")], {"a": {"pass": True, "rejected": "clock rule: bound 7 ms"}},
                                   FakeClock(), 60, calls)
            self.assertEqual(session.run(), pb.EXIT_OK)             # the repeat a-a1 is accepted
            attempts = session.state["arms"]["a"]["attempts"]
            self.assertEqual([(a["name"], a["status"]) for a in attempts], [("a", "rejected"), ("a-a1", "done")])
            self.assertTrue((Path(tmp) / "arms" / "a" / "raw.jsonl").exists())
            self.assertFalse((Path(tmp) / "arms" / "a" / ".done").exists())
            self.assertEqual(pb.accepted_dir(tmp, session.state["arms"]["a"]), Path(tmp) / "arms" / "a-a1")
        plan = pb.standin_plan()
        good = {"CLOCK_UNCERTAINTY_MS": 2, "continuity_problems": []}
        self.assertEqual(pb.evaluate_clock(good, plan), (True, None))
        self.assertFalse(pb.evaluate_clock({**good, "CLOCK_UNCERTAINTY_MS": 6}, plan)[0])          # above 5 ms
        self.assertFalse(pb.evaluate_clock({**good, "CLOCK_UNCERTAINTY_MS": 11}, plan)[0])         # above 10% of 100 ms
        self.assertFalse(pb.evaluate_clock({**good, "continuity_problems": ["step"]}, plan)[0])
        self.assertFalse(pb.evaluate_clock(None, plan)[0])


def write_deployment(runs, **extra):
    (runs / "dep.json").write_text(json.dumps({"kind": "stand-in", "revision": "r" * 40, "port": 1,
                                               "connect_allowance_ms": 1, "config": "x", "scale": 1, "dataset": {},
                                               **extra}))
    return SimpleNamespace(runs_dir=runs, deployment=runs / "dep.json", plan=None, resume=None, budget_min=30,
                           stages=None, dry_run=False)


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.plan = pb.standin_plan()
        self.specs = pb.expand_plan(self.plan)
        self.deployment = {"revision": "r" * 40}
        self.facts = {"pi_revision": "r" * 40, "jetson_revision": "r" * 40, "pi_config_sha256": "d" * 64,
                      "jetson_config_sha256": "d" * 64, "pi_policy_sha256": "e" * 64, "jetson_policy_sha256": "e" * 64}

    def problems(self, **facts):
        return pb.evaluate_board_preflight({**self.facts, **facts}, self.deployment, self.plan, self.specs, None, True)

    def test_preflight_flags_policy_guard_digest_and_revision_mismatch_with_exit_3(self):
        self.assertEqual(self.problems(), [])
        self.assertTrue(any("revision" in p for p in self.problems(jetson_revision="x" * 40)))
        self.assertTrue(any("policy config digest" in p for p in self.problems(jetson_policy_sha256="f" * 64)))
        self.assertTrue(any("runtime config digest" in p for p in self.problems(pi_config_sha256="f" * 64)))
        bad = [dict(s, guard="common") if s["policy"] == "B4" else s for s in self.specs]
        found = pb.evaluate_board_preflight(self.facts, self.deployment, self.plan, bad, None, True)
        self.assertTrue(any("needs guard foreground" in p for p in found))
        self.plan["policy"]["b4"]["stale_ms"] = self.plan["foreground"]["period_ms"] + 1
        self.assertTrue(any("STALE4" in p for p in self.problems()))
        self.plan["policy"]["b4"]["stale_ms"] = 40
        self.plan["policy"]["b4"]["margin_ms"] = 60
        self.assertTrue(any("idle admission" in p for p in self.problems()))
        self.plan["policy"]["b4"]["margin_ms"] = 5
        board = pb.evaluate_board_preflight(self.facts, {**self.deployment, "nano_sha256": "n", "power_mode": "25W", "port": 50051, "connect_allowance_ms": 100,
                                             "manifest_sha256": "m", "pins": {},
                                             "dataset": {"observations": [{"id": 1}, {"id": 2}, {"id": 3}]}}, self.plan, self.specs,
                                            None, False)        # a board preflight adds the hardware checks
        joined = " ".join(board)
        for word in ("Nano", "CUDAExecutionProvider", "get_throttled", "UDP", "chrony"):
            self.assertIn(word, joined)
        with tempfile.TemporaryDirectory() as tmp:               # the driver exits 3 and runs no arm
            runs = Path(tmp)
            args = write_deployment(runs, facts_override={"jetson_policy_sha256": "f" * 64})
            self.assertEqual(pb.cmd_boards(args), pb.EXIT_PREFLIGHT)
            (state,) = list(runs.glob("week3-standin-*/state.json"))
            self.assertEqual(json.loads(state.read_text())["status"], "preflight-failed")
            self.assertFalse(list(runs.glob("week3-standin-*/arms/*")))

    def test_preflight_checks_the_dedup_limit_against_offers_per_arm(self):
        offers = len(pb.plan_offsets(self.plan))
        self.assertEqual(self.problems(dedup_max_keys=2 * offers), [])
        self.assertTrue(any("dedup_max_keys" in p for p in self.problems(dedup_max_keys=2 * offers - 1)))
        profile = {"helper": {"dedup_max_keys": 64}}
        self.plan["window_s"] = 30
        found = pb.evaluate_board_preflight(self.facts, self.deployment, self.plan, self.specs, profile, True)
        self.assertTrue(any("DEDUP_LIMIT" in p and "240 offers" in p for p in found))
        profile["helper"]["dedup_max_keys"] = 480
        self.assertEqual(pb.evaluate_board_preflight(self.facts, self.deployment, self.plan, self.specs, profile, True), [])


class StandInTests(unittest.TestCase):
    def test_stand_in_run_completes_on_loopback(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            args = write_deployment(runs, host="10.9.9.9", key="secret-key")
            args.stages, args.dry_run = "B-1", True
            self.assertEqual(pb.cmd_boards(args), pb.EXIT_OK)                  # a dry run writes nothing
            self.assertFalse(list(runs.glob("week3-standin-*")))
            args.dry_run = False
            self.assertEqual(pb.cmd_boards(args), pb.EXIT_OK)
            (rundir,) = list(runs.glob("week3-standin-*"))
            self.assertEqual(json.loads((rundir / "state.json").read_text())["status"], "completed")
            self.assertTrue((rundir / "arms" / "b1-B1" / ".done").exists())
            self.assertTrue((rundir / "arms" / "b1-B1" / "check.json").exists())
            self.assertIn("not board evidence", (rundir / "README.md").read_text())
            self.assertEqual(len((rundir / "wire-run-ids.txt").read_text().splitlines()), 1)
            private = (rundir / "deployment-redacted.json").read_text()
            self.assertNotIn("10.9.9.9", private)
            self.assertNotIn("secret-key", private)

    def test_template_plan_cannot_run_and_expansion_alternates_pair_order(self):
        template = json.loads((Path(__file__).parent.parent / "configs" / "week3-board-plan.template.json").read_text())
        self.assertTrue(pb.validate_plan(template))
        plan = pb.standin_plan()
        plan["grid_ms"] = [0, 100, 200]
        order = [s["name"] for s in pb.expand_plan(plan, {"B-3"})]
        self.assertEqual(order, ["b3-A0", "b3-A0-control", "b3-A100-control", "b3-A100", "b3-A200", "b3-A200-control"])


if __name__ == "__main__":
    unittest.main()
