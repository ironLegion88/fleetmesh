import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from fleetmesh import policy_boards as pb
from fleetmesh import run_layout
from fleetmesh.acceptance import schedule_bytes as acceptance_schedule

from layout_fixture import make_runs


class FakeClock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_session(tmp, specs, outcomes, clock, budget, calls, margin=5, extra_attempt=()):
    """A session whose arms succeed or fail by a script keyed by attempt name; each attempt takes its estimate."""
    def run_arm(spec, attempt):
        calls.append(attempt)
        clock.t += spec["estimate_min"] * 60
        sdir = Path(tmp) / "arms" / attempt
        sdir.mkdir(parents=True, exist_ok=True)
        (sdir / "raw.jsonl").write_text("raw\n")
        return {"rejected": None, "error": None, **outcomes.get(attempt, {"pass": True})}
    return pb.BoardSession(tmp, specs, run_arm, budget_min=budget, gate_margin_min=margin, clock=clock,
                           log=lambda *a: None, extra_attempt=extra_attempt)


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

    def test_extra_attempt_gives_only_the_named_arm_one_more_try_as_a2(self):
        with tempfile.TemporaryDirectory() as tmp:
            specs, calls = [spec("a"), spec("b")], []
            fail = {"b": {"pass": False}, "b-a1": {"pass": False}, "b-a2": {"pass": False}}
            make_session(tmp, specs, fail, FakeClock(), 60, calls).run()
            self.assertEqual(calls, ["a", "b", "b-a1"])
            calls.clear()
            again = make_session(tmp, specs, fail, FakeClock(), 60, calls, extra_attempt={"a"})
            self.assertEqual(again.run(), pb.EXIT_FAILED)           # naming another arm changes nothing for b
            self.assertEqual(calls, [])
            again = make_session(tmp, specs, fail, FakeClock(), 60, calls, extra_attempt={"b"})
            self.assertEqual(again.run(), pb.EXIT_FAILED)           # b-a2 runs once, fails, no fourth attempt
            self.assertEqual(calls, ["b-a2"])
            self.assertEqual([a["name"] for a in again.state["arms"]["b"]["attempts"]], ["b", "b-a1", "b-a2"])
            calls.clear()
            fail["b-a3"] = {"pass": False}
            fourth = make_session(tmp, specs, fail, FakeClock(), 60, calls, extra_attempt={"b"})
            fourth.run()                                            # a later owner-directed session: b-a3 once, never two in one session
            self.assertEqual(calls, ["b-a3"])
            calls.clear()
            self.assertEqual(make_session(tmp, specs, fail, FakeClock(), 60, calls).run(), pb.EXIT_FAILED)
            self.assertEqual(calls, [])                             # without the flag nothing more runs
            self.assertTrue((Path(tmp) / "arms" / "b" / "raw.jsonl").exists())      # earlier attempts keep their data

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
        self.assertFalse(any("idle" in p for p in self.problems()))     # recorded as a note, never a failure
        self.assertTrue(any("does NOT hold" in n for n in pb.idle_admission_notes(self.plan, self.specs)))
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

    def test_board_preflight_requires_the_wall_clocks_to_agree(self):
        deployment = {**self.deployment, "nano_sha256": "n", "power_mode": "25W", "port": 50051, "connect_allowance_ms": 100,
                      "manifest_sha256": "m", "pins": {}, "dataset": {"observations": [{"id": 1}, {"id": 2}, {"id": 3}]}}

        def clock_problems(**facts):
            found = pb.evaluate_board_preflight({**self.facts, **facts}, deployment, self.plan, self.specs, None, False)
            return [p for p in found if "wall-clock" in p]
        self.assertEqual(clock_problems(clock_offset_s=0.02), [])
        self.assertEqual(clock_problems(clock_offset_s=-0.9), [])
        self.assertTrue(clock_problems(clock_offset_s=1795724928.0))      # the 29 Nov board state: 56.9 years apart
        self.assertTrue(clock_problems(clock_offset_s=-1.5))
        self.assertTrue(clock_problems())                                  # unmeasured offset fails closed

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


class ChronyReferenceTests(unittest.TestCase):
    """Board readbacks of 29 Nov: the Jetson is the local reference (7F7F0101) and the Pi's own ID is the Jetson address."""
    JETSON = "Reference ID    : 7F7F0101 ()\nStratum         : 10\n"
    PI = "Reference ID    : C0A83214 (192.168.50.20)\nStratum         : 11\n"

    def test_parser_reads_the_reference_word(self):
        self.assertEqual(pb.chrony_reference_id(self.JETSON), "7F7F0101")
        self.assertEqual(pb.chrony_reference_id(self.PI), "C0A83214")
        self.assertIsNone(pb.chrony_reference_id(""))
        self.assertIsNone(pb.chrony_reference_id("Stratum : 10"))

    def test_facts_take_the_reference_from_the_jetson(self):
        class Host:
            def __init__(self, tracking):
                self.tracking = tracking

            def run(self, argv, timeout=60):
                if argv[:2] == ["chronyc", "-n"]:
                    return 0, self.tracking, ""
                return 0, "", ""
        env = SimpleNamespace(make_pi=lambda d: Host(ChronyReferenceTests.PI), make_jet=lambda d: Host(ChronyReferenceTests.JETSON),
                              python_jet="python")
        deployment = {"pi": {"config_path": "c", "policy_path": "p", "nano_path": "n"},
                      "jetson": {"config_path": "c", "policy_path": "p"}, "throttled_query": "vcgencmd get_throttled"}
        from unittest import mock
        with mock.patch("fleetmesh.acceptance.collect_facts", return_value={}),                 mock.patch.object(pb, "local_digests", return_value=(None, None)):
            facts = pb.collect_board_facts(env, deployment, {}, Path("."))
        self.assertEqual(facts["chrony_reference_id"], "7F7F0101")


class BoardEnvTests(unittest.TestCase):
    """The helper probe of a board run asks the env for a proxy port even though no policy arm uses a proxy."""

    def test_board_env_has_a_proxy_port(self):
        config = {"helper": {"dedup_max_keys": 1}, "shared": {"max_pixels": 64}}
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "profile.json"
            cfg.write_text(json.dumps(config))
            node = {"target": "t", "workdir": "w", "root": "r", "python": "py"}
            deployment = {"port": 50051, "config": str(cfg), "revision": "r", "dataset": {}, "scale": 1,
                          "pi": node, "jetson": node}
            plan = {"policy": {"foreground": {"state_port": 50071}}, "start_lead_s": 60, "arm_timeout_min": 6}
            env = pb.build_env(None, deployment, plan, Path(tmp) / "run", False)
            self.assertEqual((env.port("helper"), env.port("state"), env.port("proxy")), (50051, 50071, 50052))
            env = pb.build_env(None, {**deployment, "proxy_port": 50099}, plan, Path(tmp) / "run", False)
            self.assertEqual(env.port("proxy"), 50099)


class RegressionRunTests(unittest.TestCase):
    """The B-0 regression calls `acceptance boards`, which refuses a deployment outside its --runs-dir."""

    def test_regression_uses_the_shared_runs_dir_and_keeps_its_run_directory(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            rundir = runs / "week3-board-x"
            rundir.mkdir()
            seen = {}

            def fake_run(argv, **kwargs):
                seen["argv"] = argv
                (runs / "week2-direct-x").mkdir()
                (runs / "week2-direct-x" / "summary.json").write_text("{}")
                return SimpleNamespace(returncode=0, stdout="PASS", stderr="")
            with mock.patch.object(pb.subprocess, "run", fake_run):
                result = pb.run_regression(rundir, runs / "deployment.json", {"name": "B01"}, "B01", 6)
            self.assertTrue(result["pass"])
            self.assertEqual(seen["argv"][seen["argv"].index("--runs-dir") + 1], str(runs))
            self.assertTrue((rundir / "arms" / "B01" / "week2-direct-x" / "summary.json").exists())
            self.assertFalse((runs / "week2-direct-x").exists())
            self.assertIn("PASS", (rundir / "arms" / "B01" / "acceptance.txt").read_text())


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

    def test_the_stand_in_ledger_grows_with_a_real_plans_offers_so_its_preflight_matches_a_board_run(self):
        plan = pb.standin_plan()
        self.assertEqual(pb.standin_runtime(plan)["helper"]["dedup_max_keys"], pb.ps.FIXTURE_RUNTIME["helper"]["dedup_max_keys"])
        plan["window_s"] = 30                                              # 240 offers per arm
        config = pb.standin_runtime(plan)
        self.assertEqual(config["helper"]["dedup_max_keys"], 480)
        self.assertEqual(pb.ps.FIXTURE_RUNTIME["helper"]["dedup_max_keys"], 64)    # the shared fixture is not edited
        facts = {"pi_revision": "r" * 40, "jetson_revision": "r" * 40, "pi_config_sha256": "d" * 64,
                 "jetson_config_sha256": "d" * 64, "pi_policy_sha256": "e" * 64, "jetson_policy_sha256": "e" * 64}
        self.assertEqual(pb.evaluate_board_preflight(facts, {"revision": "r" * 40}, plan, pb.expand_plan(plan), config, True), [])

    def test_template_plan_cannot_run_and_expansion_alternates_pair_order(self):
        template = json.loads((Path(__file__).parent.parent / "configs" / "week3-board-plan.template.json").read_text())
        self.assertTrue(pb.validate_plan(template))
        plan = pb.standin_plan()
        plan["grid_ms"] = [0, 100, 200]
        order = [s["name"] for s in pb.expand_plan(plan, {"B-3"})]
        self.assertEqual(order, ["b3-A0", "b3-A0-control", "b3-A100-control", "b3-A100", "b3-A200", "b3-A200-control"])


def board_like_plan():
    """The OD1 shape: a 100 ms plus or minus 40 ms main regime and a 50 ms steady regime for the sweep stage."""
    plan = pb.standin_plan()
    plan.update(window_s=30, grid_ms=[0, 100])
    plan["foreground"] = {"regime": "variable", "period_ms": 100, "jitter_ms": 40, "seed": 7101}
    plan["policy"]["b4"].update(stale_ms=50)
    plan["policy"]["foreground"].update(deadline_ms=100, publish_interval_ms=10)
    plan["stages"][1]["foreground"] = {"regime": "steady", "period_ms": 50, "jitter_ms": 0}
    plan["stages"].append({"id": "B-4", "kind": "repeat", "of": ["B-2", "B-3"], "reverse": True})
    return plan


class ForegroundRegimeTests(unittest.TestCase):
    def test_offsets_cover_the_whole_window_for_steady_and_variable_regimes(self):
        steady50 = pb.foreground_offsets({"regime": "steady", "period_ms": 50, "jitter_ms": 0, "seed": 0}, 30)
        self.assertEqual((len(steady50), steady50[0], steady50[-1]), (600, 0, 29950))
        steady100 = pb.foreground_offsets({"regime": "steady", "period_ms": 100, "jitter_ms": 0, "seed": 0}, 30)
        self.assertEqual(len(steady100), 300)
        fg = {"regime": "variable", "period_ms": 100, "jitter_ms": 40, "seed": 7101}
        variable = pb.foreground_offsets(fg, 30)
        self.assertEqual(variable, pb.foreground_offsets(fg, 30))                       # one seed, one schedule
        self.assertNotEqual(variable, pb.foreground_offsets({**fg, "seed": 7102}, 30))
        self.assertTrue(all(b - a >= 60 for a, b in zip(variable, variable[1:])))        # period - jitter at least
        self.assertTrue(variable[-1] < 30000 <= variable[-1] + 140)                      # no release is dropped
        self.assertEqual(pb.min_gap_ms(variable), 60)                                    # the seed 7101 board draw

    def test_regime_validation(self):
        plan = pb.standin_plan()
        self.assertEqual(pb.validate_plan(plan, stand_in=True), [])
        bad = lambda **fg: pb.validate_plan({**plan, "foreground": {**plan["foreground"], **fg}}, stand_in=True)
        self.assertTrue(any("steady regime needs jitter_ms 0" in p for p in bad(jitter_ms=5)))
        self.assertTrue(any("variable regime needs" in p for p in bad(regime="variable", jitter_ms=0)))
        self.assertTrue(any("variable regime needs" in p for p in bad(regime="variable", jitter_ms=40, period_ms=40)))
        self.assertTrue(any("regime must be" in p for p in bad(regime="bursty")))
        stage_bad = copy.deepcopy(plan)
        stage_bad["stages"][1]["foreground"] = {"regime": "variable", "jitter_ms": 0}
        self.assertTrue(any("stage B-3 foreground" in p for p in pb.validate_plan(stage_bad, stand_in=True)))

    def test_each_stage_carries_its_regime_and_a_repeat_keeps_it(self):
        plan = board_like_plan()
        specs = pb.expand_plan(plan)
        regimes = {}
        for spec in specs:
            regimes.setdefault(spec["stage"], set()).add((spec["fg"]["regime"], spec["fg"]["period_ms"]))
        self.assertEqual(regimes["B-2"], {("variable", 100)})
        self.assertEqual(regimes["B-3"], {("steady", 50)})
        self.assertEqual(regimes["B-1"], {("variable", 100)})
        repeat = [s for s in specs if s["repeat"] == 2]
        self.assertEqual({(s["fg"]["regime"], s["fg"]["period_ms"]) for s in repeat if s["name"].startswith("b3-")},
                         {("steady", 50)})
        self.assertEqual({(s["fg"]["regime"], s["fg"]["period_ms"]) for s in repeat if s["name"].startswith("b2-")},
                         {("variable", 100)})

    def test_an_arm_gets_the_regime_offsets_and_the_job_count_that_covers_the_window(self):
        plan = board_like_plan()
        by_name = {s["name"]: s for s in pb.expand_plan(plan)}
        sweep = pb.build_arm(by_name["b3-A100"], plan, "b3-A100")
        self.assertEqual((sweep["foreground"]["jobs"], sweep["expect"]["foreground_jobs"]), (600, 600))
        self.assertEqual(sweep["foreground"]["offsets_ms"][:3], [0, 50, 100])
        main = pb.build_arm(by_name["b2-b4"], plan, "b2-b4")
        self.assertEqual(main["foreground"]["offsets_ms"], pb.foreground_offsets(plan["foreground"], 30))
        self.assertEqual(main["foreground"]["jobs"], len(main["foreground"]["offsets_ms"]))
        self.assertEqual((main["foreground"]["regime"], main["foreground"]["jitter_ms"]), ("variable", 40))
        control = pb.build_arm(by_name["b2-b4-control"], plan, "b2-b4-control")
        self.assertEqual(control["foreground"], main["foreground"])                      # a pair shares the schedule

    def test_stale_must_fit_the_minimum_gap_of_the_actual_schedule_of_every_regime(self):
        plan = board_like_plan()
        specs = pb.expand_plan(plan)
        deployment = {"revision": "r" * 40}
        facts = {"pi_revision": "r" * 40, "jetson_revision": "r" * 40, "pi_config_sha256": "d" * 64,
                 "jetson_config_sha256": "d" * 64, "pi_policy_sha256": "e" * 64, "jetson_policy_sha256": "e" * 64}
        check = lambda: [p for p in pb.evaluate_board_preflight(facts, deployment, plan, specs, None, True)
                         if "STALE4" in p]
        plan["policy"]["b4"]["service_estimate_ms"] = 20                                  # keep the idle check quiet
        self.assertEqual(check(), [])                                                    # 50 <= 60 (variable) and 50 (steady)
        plan["policy"]["b4"]["stale_ms"] = 55
        found = check()
        self.assertEqual(len(found), 1)                                                  # only the 50 ms steady regime
        self.assertIn("gap 50", found[0])
        plan["policy"]["b4"]["stale_ms"] = 61
        self.assertEqual(len(check()), 2)

    def test_the_staged_foreground_schedule_records_the_regime(self):
        env = SimpleNamespace(dataset={"observations": [{"id": 1, "sha256": "a"}], "sha256": "d"})
        data = json.loads(acceptance_schedule(env, [0, 70], {"regime": "variable", "period_ms": 100,
                                                             "jitter_ms": 40, "seed": 7101}))
        self.assertEqual((data["regime"], data["jitter_ms"], data["seed"]), ("variable", 40, 7101))
        self.assertEqual([j["offset_ns"] for j in data["jobs"]], [0, 70_000_000])
        self.assertEqual(json.loads(acceptance_schedule(env, [0]))["regime"], "steady")


def sensitivity_plan():
    plan = board_like_plan()
    plan["policy"]["b4"].update(service_estimate_ms=57, foreground_service_estimate_ms=54, margin_ms=5)
    plan["stages"].insert(1, {"id": "B-2S", "kind": "guard-sensitivity", "policy": "B4", "arm": "b2s-b4-onnx",
                              "label": "B4 sensitivity: ONNX-only foreground estimate",
                              "policy_overrides": {"b4": {"foreground_service_estimate_ms": 30}}})
    return plan


class SensitivityArmTests(unittest.TestCase):
    def test_the_sensitivity_pair_is_labelled_and_carries_its_overrides_on_both_arms(self):
        plan = sensitivity_plan()
        self.assertEqual(pb.validate_plan(plan, stand_in=True), [])
        specs = pb.expand_plan(plan, {"B-2S"})
        self.assertEqual([s["name"] for s in specs], ["b2s-b4-onnx", "b2s-b4-onnx-control"])
        self.assertTrue(all(s["label"].startswith("B4 sensitivity") for s in specs))
        self.assertEqual([s["guard"] for s in specs], ["foreground", "foreground"])
        arms = [pb.build_arm(s, plan, s["name"]) for s in specs]
        self.assertTrue(all(a["policy_config"] == {"b4": {"foreground_service_estimate_ms": 30}} for a in arms))
        main = pb.build_arm(next(s for s in pb.expand_plan(plan) if s["name"] == "b2-b4"), plan, "b2-b4")
        self.assertEqual(main["policy_config"], {})                                  # the primary B4 arm keeps the derived value
        self.assertEqual(plan["policy"]["b4"]["foreground_service_estimate_ms"], 54)  # and the base plan is not edited
        self.assertEqual(arms[0]["foreground"], main["foreground"])                  # same schedule as the main B4 arm
        self.assertNotIn("b2s-b4-onnx", [s["name"] for s in pb.expand_plan(plan) if s["repeat"] == 2])

    def test_a_failing_idle_check_is_noted_per_arm_and_never_fails_preflight(self):
        plan = sensitivity_plan()
        specs = pb.expand_plan(plan)
        notes = pb.idle_admission_notes(plan, specs)
        self.assertEqual(len(notes), 2)
        self.assertIn("= 116 ms vs foreground deadline 100 ms does NOT hold", notes[0])
        self.assertIn("[B4 sensitivity: ONNX-only foreground estimate]", notes[1])
        self.assertIn("= 92 ms vs foreground deadline 100 ms holds", notes[1])
        facts = {"pi_revision": "r" * 40, "jetson_revision": "r" * 40, "pi_config_sha256": "d" * 64,
                 "jetson_config_sha256": "d" * 64, "pi_policy_sha256": "e" * 64, "jetson_policy_sha256": "e" * 64}
        self.assertEqual(pb.evaluate_board_preflight(facts, {"revision": "r" * 40}, plan, specs, None, True), [])

    def test_the_readme_labels_the_sensitivity_arms_and_lists_the_notes(self):
        plan = sensitivity_plan()
        specs = pb.expand_plan(plan, {"B-2S"})
        with tempfile.TemporaryDirectory() as tmp:
            session = SimpleNamespace(state={"status": "completed", "arms": {}, "preflight_notes": ["a note"]})
            pb.write_summary(Path(tmp), session, specs, {}, [], "boards", 0)
            text = (Path(tmp) / "README.md").read_text()
        self.assertIn("- b2s-b4-onnx [B4 sensitivity: ONNX-only foreground estimate]", text)
        self.assertIn("Preflight notes (recorded, not failures):\n- a note", text)


class DriverGateTests(unittest.TestCase):
    def run_quiet(self, args):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pb.cmd_boards(args)
        return code, out.getvalue()

    def test_a_board_run_needs_an_approved_plan_but_a_stand_in_does_not(self):
        plan = pb.standin_plan()
        self.assertEqual(pb.validate_plan(plan, stand_in=True), [])
        board = pb.validate_plan(plan, stand_in=False)
        self.assertTrue(any("approved" in p for p in board), board)
        self.assertEqual(pb.validate_plan({**plan, "status": "approved"}, stand_in=False), [])
        self.assertTrue(any("status must be" in p for p in pb.validate_plan({**plan, "status": "final"}, stand_in=True)))

    def test_the_clock_bound_must_stay_within_ten_percent_of_the_timing_margin(self):
        plan = pb.standin_plan()
        plan["clock"].update(timing_margin_ms=20, bound_max_ms=5, margin_fraction=0.1)      # 10 percent of 20 = 2 ms
        good = {"CLOCK_UNCERTAINTY_MS": 2, "continuity_problems": []}
        self.assertEqual(pb.evaluate_clock(good, plan), (True, None))
        ok, reason = pb.evaluate_clock({**good, "CLOCK_UNCERTAINTY_MS": 2.5}, plan)
        self.assertFalse(ok)
        self.assertIn("10%", reason)
        plan["clock"]["timing_margin_ms"] = 100                                            # now the 5 ms cap is binding
        self.assertEqual(pb.evaluate_clock({**good, "CLOCK_UNCERTAINTY_MS": 5}, plan), (True, None))
        self.assertIn("exceeds 5 ms", pb.evaluate_clock({**good, "CLOCK_UNCERTAINTY_MS": 5.5}, plan)[1])

    def test_resume_is_refused_when_the_deployment_or_the_plan_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            args = write_deployment(runs)
            plan_path = runs / "plan.json"
            plan_path.write_text(json.dumps(pb.standin_plan()))
            rundir = runs / "week3-standin-rrrrrrr-20260101T000000Z"
            rundir.mkdir()
            (rundir / "state.json").write_text(json.dumps({
                "status": "paused-budget", "arms": {},
                "deployment": {"path": str(args.deployment), "sha256": pb.sha256_file(args.deployment)},
                "plan": {"path": str(plan_path), "sha256": pb.sha256_file(plan_path)}}))
            resume = SimpleNamespace(runs_dir=runs, deployment=None, plan=None, resume=rundir, budget_min=30,
                                     stages=None, dry_run=True)
            code, out = self.run_quiet(resume)                      # unchanged files: past the digest gate (dry run)
            self.assertEqual(code, pb.EXIT_OK)
            self.assertNotIn("refusing to resume", out)
            plan_path.write_text(json.dumps({**pb.standin_plan(), "window_s": 5}))
            code, out = self.run_quiet(resume)
            self.assertEqual(code, pb.EXIT_PREFLIGHT)
            self.assertIn("the plan file changed", out)
            plan_path.write_text(json.dumps(pb.standin_plan()))
            args.deployment.write_text(args.deployment.read_text().replace('"port": 1', '"port": 2'))
            code, out = self.run_quiet(resume)
            self.assertEqual(code, pb.EXIT_PREFLIGHT)
            self.assertIn("the deployment file changed", out)

    def test_a_failed_preflight_on_resume_keeps_the_resumable_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp)
            args = write_deployment(runs, facts_override={"jetson_policy_sha256": "f" * 64})
            plan_path = runs / "plan.json"
            plan_path.write_text(json.dumps(pb.standin_plan()))
            rundir = runs / "week3-standin-rrrrrrr-20260101T000000Z"
            rundir.mkdir()
            original = {"status": "running", "arms": {"B01": {"status": "done", "attempts": [], "stage": "B-0"}},
                        "deployment": {"path": str(args.deployment), "sha256": pb.sha256_file(args.deployment)},
                        "plan": {"path": str(plan_path), "sha256": pb.sha256_file(plan_path)}}
            (rundir / "state.json").write_text(json.dumps(original))
            resume = SimpleNamespace(runs_dir=runs, deployment=None, plan=None, resume=rundir, budget_min=30,
                                     stages=None, dry_run=False)
            code, out = self.run_quiet(resume)
            self.assertEqual(code, pb.EXIT_PREFLIGHT)
            self.assertEqual(json.loads((rundir / "state.json").read_text()), original)      # the arm records survive
            self.assertEqual(json.loads((rundir / "preflight-failed.json").read_text())["status"], "preflight-failed")

    def test_a_reused_wire_run_id_is_refused_even_across_ledger_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wire-run-ids.txt"
            ledger = pb.Ledger(path)
            ledger.register("a", "w" * 32)
            ledger.register("a-a1", "x" * 32)
            with self.assertRaises(RuntimeError):
                ledger.register("a-again", "w" * 32)
            with self.assertRaises(RuntimeError):
                pb.Ledger(path).register("b", "x" * 32)
            self.assertEqual(len(path.read_text().splitlines()), 2)

    def test_the_plan_file_must_live_under_runs(self):
        with tempfile.TemporaryDirectory() as tmp, tempfile.TemporaryDirectory() as elsewhere:
            runs = Path(tmp)
            args = write_deployment(runs)
            outside = Path(elsewhere) / "plan.json"
            outside.write_text(json.dumps(pb.standin_plan()))
            args.plan, args.dry_run = outside, True
            code, out = self.run_quiet(args)
            self.assertEqual(code, pb.EXIT_PREFLIGHT)
            self.assertIn("must live under runs", out)
            inside = runs / "private" / "plan.json"
            inside.parent.mkdir()
            inside.write_text(json.dumps(pb.standin_plan()))
            args.plan = inside
            self.assertEqual(self.run_quiet(args)[0], pb.EXIT_OK)


class GroupedRootTests(unittest.TestCase):
    """The same tools on a grouped runs root: deployment and plan live in other groups than the session."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "runs"
        make_runs(self.root, grouped=True)
        run_layout.clear_cache()
        self.deploy_dir = self.root / "policies" / "calibration" / "week3-board-deploy-885595b-20261129T033014Z"
        self.deploy_dir.mkdir(parents=True, exist_ok=True)
        self.deployment = self.deploy_dir / "deployment.json"
        self.deployment.write_text(json.dumps({"kind": "stand-in", "revision": "r" * 40, "port": 1, "connect_allowance_ms": 1,
                                               "config": "x", "scale": 1, "dataset": {}}))
        self.plan_dir = self.root / "policies" / "calibration" / "week3-board-plan-20261129T023637Z"
        self.plan = self.plan_dir / "plan.json"
        self.plan.write_text(json.dumps(pb.standin_plan()))

    def args(self, **kw):
        base = dict(runs_dir=self.root, deployment=self.deployment, plan=None, resume=None, budget_min=30, stages=None,
                    dry_run=False)
        return SimpleNamespace(**{**base, **kw})

    def run_quiet(self, args):
        import contextlib, io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = pb.cmd_boards(args)
        return code, out.getvalue()

    def test_regression_passes_the_runs_root_and_collects_the_child_from_its_group(self):
        from unittest import mock
        rundir = self.root / "policies" / "heldout-repeats" / "week3-board-x"
        rundir.mkdir(parents=True)
        seen = {}

        def fake_run(argv, **kwargs):
            seen["argv"] = argv
            child = self.root / "runtime" / "boards" / "week2-direct-x"
            child.mkdir(parents=True)
            (child / "summary.json").write_text("{}")
            return SimpleNamespace(returncode=0, stdout="PASS", stderr="")
        with mock.patch.object(pb.subprocess, "run", fake_run):
            result = pb.run_regression(rundir, self.deployment, {"name": "B01"}, "B01", 6)
        self.assertTrue(result["pass"])
        self.assertEqual(seen["argv"][seen["argv"].index("--runs-dir") + 1], str(self.root))     # not the group folder
        self.assertTrue((rundir / "arms" / "B01" / "week2-direct-x" / "summary.json").exists())
        self.assertFalse((self.root / "runtime" / "boards" / "week2-direct-x").exists())

    def test_a_new_stand_in_session_is_placed_by_the_layout_rule_or_by_group(self):
        self.assertEqual(self.run_quiet(self.args(plan=self.plan, stages="B-1"))[0], pb.EXIT_OK)
        (rundir,) = list((self.root / "policies" / "heldout-repeats").glob("week3-standin-*"))
        state = json.loads((rundir / "state.json").read_text())
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["deployment"]["path"], str(self.deployment.resolve()))          # the grouped path is recorded
        self.assertEqual([p.name for p in self.root.glob("week3-*")], [])                      # nothing at the root
        self.assertEqual(self.run_quiet(self.args(plan=self.plan, stages="B-1", group="policies/calibration"))[0], pb.EXIT_OK)
        self.assertEqual(len(list((self.root / "policies" / "calibration").glob("week3-standin-*"))), 1)

    def state(self, deployment_path, plan_path):
        rundir = self.root / "policies" / "heldout" / "week3-standin-rrrrrrr-20260101T000000Z"
        rundir.mkdir(parents=True)
        (rundir / "state.json").write_text(json.dumps({
            "status": "paused-budget", "arms": {},
            "deployment": {"path": str(deployment_path), "sha256": pb.sha256_file(self.deployment)},
            "plan": {"path": str(plan_path), "sha256": pb.sha256_file(self.plan)}}))
        return rundir

    def test_resume_after_relocation_finds_the_recorded_files_and_still_refuses_a_changed_one(self):
        old_deployment = self.root / "week3-board-deploy-885595b-20261129T033014Z" / "deployment.json"     # the old flat paths
        old_plan = self.root / "week3-board-plan-20261129T023637Z" / "plan.json"
        self.assertFalse(old_deployment.exists())
        rundir = self.state(old_deployment, old_plan)
        resume = self.args(deployment=None, resume=rundir, dry_run=True)
        code, out = self.run_quiet(resume)
        self.assertEqual((code, "refusing" in out), (pb.EXIT_OK, False))
        self.plan.write_text(json.dumps({**pb.standin_plan(), "window_s": 5}))                        # the relocated file changed
        code, out = self.run_quiet(resume)
        self.assertEqual(code, pb.EXIT_PREFLIGHT)
        self.assertIn("the plan file changed", out)

    def test_resume_takes_a_run_id_a_relative_old_path_and_the_old_flat_run_path(self):
        rundir = self.state(r"week3-board-deploy-885595b-20261129T033014Z\deployment.json",
                            r"runs\week3-board-plan-20261129T023637Z\plan.json")
        for given in (Path(rundir.name), self.root / rundir.name, rundir):
            code, out = self.run_quiet(self.args(deployment=None, resume=given, dry_run=True))
            self.assertEqual(code, pb.EXIT_OK, (given, out))

    def test_a_deployment_config_path_recorded_before_the_move_is_mapped(self):
        profile = self.plan_dir / "week3-runtime-profile.json"
        profile.write_text('{"helper": {}}')
        old = r"D:\x\fleetmesh\runs\week3-board-plan-20261129T023637Z\week3-runtime-profile.json"
        deployment = {"config": old}
        self.assertEqual(pb.deployment_config(deployment, self.root), profile)
        digest, _ = pb.local_digests(deployment, {"policy": {}}, self.root)
        self.assertEqual(digest, pb.sha256_file(profile))
        with self.assertRaises(FileNotFoundError):                                # a missing profile is an error, not None
            pb.local_digests({"config": old.replace("week3-runtime-profile", "gone")}, {"policy": {}}, self.root)
        self.assertEqual(pb.local_digests({}, {"policy": {}}, self.root)[0], None)


if __name__ == "__main__":
    unittest.main()
