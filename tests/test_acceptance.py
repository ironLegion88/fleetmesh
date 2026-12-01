"""Layer W/L: the acceptance catalog, pure driver logic, and the board driver on a loopback stand-in."""

import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
import unittest
from unittest import mock

from fleetmesh import acceptance, run_layout
from fleetmesh.acceptance_scenarios import BASE_CONFIG, BOARD_REPEATS, CATALOG, CORE_IDS, SCENARIOS, W_ONLY
from fleetmesh.dedup_probe import parse_steps
from fleetmesh.fault_proxy import parse_script
from fleetmesh.faults import parse_plan
from fleetmesh.runtime_config import parse_config
import copy

from layout_fixture import make_runs

RUN = "ab" * 16


class CatalogTests(unittest.TestCase):
    def test_every_matrix_row_is_covered_on_the_workstation_or_named_w_only(self):
        covered = {int(m.group(1)) for sc in SCENARIOS for text in sc["covers"] for m in [re.match(r"F(\d+)", text)] if m}
        covered |= {int(key[1:]) for key in W_ONLY}
        self.assertGreaterEqual(covered, set(range(1, 23)))
        self.assertEqual(set(W_ONLY), {"F17", "F20"})

    def test_board_scenarios_and_repeats(self):
        boards = {sc["board"] for sc in SCENARIOS}
        self.assertEqual(boards, set(BOARD_REPEATS))
        self.assertEqual({b for b, n in BOARD_REPEATS.items() if n == 3}, {"B07", "B10", "B11"})

    def test_every_scenario_is_well_formed(self):
        for sc in SCENARIOS:
            config = copy.deepcopy(BASE_CONFIG)
            config["requester"].update(sc.get("requester", {}))
            config["helper"].update(sc.get("helper", {}))
            parse_config(json.dumps(config).encode())
            if sc.get("proxy"):
                parse_script(sc["proxy"])
            if sc["kind"] == "probe":
                parse_steps({"steps": sc["steps"]})
            elif sc["kind"] == "requester":
                self.assertIn(sc["mode"], ("local", "remote", "remote-fallback"))
            for plan, helper_side in ((sc.get("helper_faults"), True), (sc.get("pi_faults"), False)):
                if plan:
                    parse_plan(json.dumps(acceptance.resolve_plan(plan, RUN, helper_side)).encode(), allow=True)

    def test_scaling_multiplies_durations_only(self):
        sc = CATALOG["F2"]
        scaled = acceptance.scaled(sc, 2)
        self.assertEqual(scaled["steps"][0]["timeout_ms"], 2 * sc["steps"][0]["timeout_ms"])
        self.assertEqual(scaled["helper_faults"][0]["delay_ms"], 2 * sc["helper_faults"][0]["delay_ms"])
        self.assertEqual(scaled["steps"][0]["attempt"], sc["steps"][0]["attempt"])
        self.assertEqual(scaled["expect"], sc["expect"])


def good_facts():
    return {"pi_revision": "r1", "jetson_revision": "r1", "pi_proto_sha256": "aa", "jetson_proto_sha256": "aa",
            "session_providers": ["CUDAExecutionProvider", "CPUExecutionProvider"], "power_mode": "NV Power Mode: 25W",
            "firewall_readback": "ACCEPT tcp dpt:50051", "reconnect_p99_ms": 12.0, "model_manifest_sha256": "mm",
            "handoff_overshoot_p99_ms": 2.0, "service_ms_p50": 47.0, "service_samples": 5, "probe_refusals": 0}


DEPLOYMENT = {"revision": "r1", "port": 50051, "power_mode": "25W", "connect_allowance_ms": 30,
              "manifest_sha256": "mm", "dataset": {"observations": [{"id": n} for n in (1, 2, 3)]}}
PROFILE = {"requester": {"handoff_estimate_ms": 25}}


class PreflightTests(unittest.TestCase):
    def test_good_facts_pass(self):
        self.assertEqual(acceptance.evaluate_preflight(good_facts(), DEPLOYMENT, PROFILE), [])

    def test_absent_session_providers_and_reconnect_p99_fail_instead_of_passing(self):
        facts = {k: v for k, v in good_facts().items() if k not in ("session_providers", "reconnect_p99_ms")}
        self.assertEqual(len(acceptance.evaluate_preflight(facts, DEPLOYMENT, PROFILE)), 2)

    def test_manifest_dataset_overshoot_and_service_are_checked(self):
        bad = good_facts() | {"model_manifest_sha256": "other", "handoff_overshoot_p99_ms": 26.0,
                              "service_ms_p50": None}
        problems = acceptance.evaluate_preflight(bad, {**DEPLOYMENT, "dataset": {"observations": []}}, PROFILE)
        self.assertEqual(len(problems), 4, problems)
        missing = {k: v for k, v in DEPLOYMENT.items() if k != "manifest_sha256"}
        self.assertTrue(any("manifest_sha256" in p for p in
                            acceptance.evaluate_preflight(good_facts(), missing, PROFILE)))
        self.assertEqual(acceptance.evaluate_preflight(good_facts() | {"handoff_overshoot_p99_ms": 25.0},
                                                       DEPLOYMENT, PROFILE), [])

    def test_a_partial_or_refused_service_sample_fails_preflight(self):
        for bad in ({"service_samples": 1}, {"service_samples": None}, {"probe_refusals": 4}):
            problems = acceptance.evaluate_preflight(good_facts() | bad, DEPLOYMENT, PROFILE)
            self.assertTrue(problems, bad)

    def test_each_failure_is_reported(self):
        bad = good_facts() | {"pi_revision": "other", "jetson_proto_sha256": "bb", "power_mode": "MAXN",
                              "session_providers": ["CPUExecutionProvider"], "firewall_readback": "",
                              "reconnect_p99_ms": 99.0}
        problems = acceptance.evaluate_preflight(bad, DEPLOYMENT, PROFILE)
        self.assertEqual(len(problems), 6, problems)
        self.assertTrue(any("return to the owner" in p for p in problems))

    def test_deployment_file_must_live_under_runs(self):
        with tempfile.TemporaryDirectory() as runs, tempfile.TemporaryDirectory() as elsewhere:
            path = Path(elsewhere) / "dep.json"
            path.write_text("{}")
            with self.assertRaises(ValueError):
                acceptance.load_deployment(path, runs)


def make_env(**kw):
    values = dict(name="n", rundir=Path(tempfile.mkdtemp()), make_pi=acceptance.LocalHost, make_jet=acceptance.LocalHost,
                  base_config=BASE_CONFIG, revision="r", detector="fake", dataset={"manifest": "m", "observations": []},
                  pi_root="pi", jet_root="jet", target_ip="10.0.0.2", pi_ip="10.0.0.1", bind="10.0.0.2",
                  ports={"helper": 5001, "proxy": 5002})
    values.update(kw)
    return acceptance.Env(**values)


def argv_value(argv, flag):
    return argv[argv.index(flag) + 1]


class ProxyPlacementTests(unittest.TestCase):
    """The proxy listens on 127.0.0.1 of the client's host: a client dialing the helper address bypasses it."""

    def test_clients_dial_the_proxy_on_loopback_and_the_proxy_forwards_to_the_real_helper(self):
        env = make_env()
        for sid in ("F10a", "F10b", "F10c", "F11", "F21"):
            scn = acceptance.Scenario(CATALOG[sid], env)
            self.assertEqual(argv_value(scn.client_argv(), "--target-ip"), "127.0.0.1", sid)
            self.assertEqual(argv_value(scn.client_argv(), "--port"), "5002", sid)
            proxy = scn.proxy_argv()
            self.assertEqual((argv_value(proxy, "--upstream-host"), argv_value(proxy, "--upstream-port"),
                              argv_value(proxy, "--source")), ("10.0.0.2", "5001", "10.0.0.1"), sid)
            self.assertEqual(scn.transport, "fault-proxy")

    def test_scenarios_without_a_proxy_dial_the_helper_directly(self):
        scn = acceptance.Scenario(CATALOG["F0b"], make_env())
        self.assertEqual((argv_value(scn.client_argv(), "--target-ip"), argv_value(scn.client_argv(), "--port")),
                         ("10.0.0.2", "5001"))

    def test_a_proxy_scenario_whose_client_bypassed_the_proxy_fails_the_check(self):
        env = make_env()
        scn = acceptance.Scenario(CATALOG["F10a"], env)
        scn.sdir.mkdir(parents=True, exist_ok=True)
        (scn.sdir / "proxy.jsonl").write_text(json.dumps({"event_type": "run_start"}) + chr(10))
        self.assertFalse(scn.proxy_used())
        self.assertFalse(scn.check())
        self.assertIn("fault proxy", (scn.sdir / "check.txt").read_text())
        (scn.sdir / "proxy.jsonl").write_text(json.dumps({"event_type": "fault"}) + chr(10))
        self.assertTrue(scn.proxy_used())


class RealDetectorTimingTests(unittest.TestCase):
    def test_service_is_padded_with_the_fault_hook_and_the_helper_is_warmed_up(self):
        env = make_env(detector="tiny", measured_service_ms=47, warmup_calls=3, manifest_sha="aa",
                       dataset={"manifest": "d.json", "observations": []})
        scn = acceptance.Scenario(CATALOG["F7a"], env)            # service_ms 600
        self.assertEqual(scn.pad_ms, 553)
        argv = scn.helper_argv()
        self.assertIn("--allow-fault-injection", argv)
        self.assertEqual((argv_value(argv, "--warmup"), argv_value(argv, "--warmup-dataset")), ("3", "d.json"))
        self.assertNotIn("--fake-service-ms", argv)
        plan = scn.helper_plan()
        self.assertEqual({f["hook"] for f in plan["faults"]}, {"after_inference_delay"})
        self.assertEqual({f["delay_ms"] for f in plan["faults"]}, {553})
        parse_plan(json.dumps(plan).encode(), allow=True)
        self.assertEqual(len(plan["faults"]), 4)                 # one per request of the scenario

    def test_padding_adds_to_an_existing_stretch_and_covers_requester_offers(self):
        env = make_env(detector="tiny", measured_service_ms=100, warmup_calls=3)
        self.assertEqual(acceptance.Scenario(CATALOG["F4"], env).pad_ms, 0)       # service 100 = measured
        self.assertEqual(acceptance.Scenario(CATALOG["F21"], env).pad_ms, 0)
        env.measured_service_ms = 40
        plan = acceptance.Scenario(CATALOG["F21"], env).helper_plan()              # requester, offer 0
        self.assertEqual(sorted((f["hook"], f["delay_ms"]) for f in plan["faults"]),
                         [("after_inference_delay", 60), ("before_send_delay", 350)])
        merged = acceptance.Scenario(CATALOG["F4"], env).helper_plan()             # existing before_send stretch kept
        self.assertEqual(sorted(f["hook"] for f in merged["faults"]), ["after_inference_delay", "before_send_delay"])
        env.measured_service_ms = 10
        self.assertEqual(acceptance.Scenario(CATALOG["F1"], env).pad_ms, 0)       # no service_ms: nothing to pad

    def test_an_existing_after_inference_stretch_is_extended_not_duplicated(self):
        sc = copy.deepcopy(CATALOG["F1"])
        sc["service_ms"] = 100
        env = make_env(detector="tiny", measured_service_ms=40, warmup_calls=3)
        plan = acceptance.Scenario(sc, env).helper_plan()
        delays = sorted(f["delay_ms"] for f in plan["faults"])
        self.assertEqual(delays, [60, 760])                       # r2 padded, r1 stretched 700 + 60
        parse_plan(json.dumps(plan).encode(), allow=True)

    def test_the_fake_detector_is_never_padded(self):
        scn = acceptance.Scenario(CATALOG["F7a"], make_env(measured_service_ms=1))
        self.assertEqual(scn.pad_ms, 0)
        self.assertEqual(argv_value(scn.helper_argv(), "--fake-service-ms"), "600")
        self.assertNotIn("--warmup", scn.helper_argv())

    def test_the_requester_is_warmed_up_on_a_real_detector_only(self):
        env = make_env(detector="tiny", measured_service_ms=10, warmup_calls=3)
        self.assertEqual(argv_value(acceptance.Scenario(CATALOG["F0a"], env).client_argv(), "--warmup"), "3")
        self.assertNotIn("--warmup", acceptance.Scenario(CATALOG["F0a"], make_env()).client_argv())

    def test_the_overpixel_test_input_exceeds_the_profile_pixel_limit_and_ships_to_the_probe(self):
        from fleetmesh.rpc import check_header
        env = make_env()
        with self.assertRaises(ValueError):
            check_header(env.overpixel, env.base_config["shared"]["max_pixels"])
        self.assertLessEqual(len(env.overpixel), env.base_config["shared"]["max_jpeg_bytes"])
        probe = acceptance.Scenario(CATALOG["F19"], env).client_argv()
        self.assertTrue(argv_value(probe, "--extra-image").startswith("4="))


class RemoteProcessTests(unittest.TestCase):
    def test_ssh_kill_signals_the_remote_process_by_pid_file(self):
        host = acceptance.SshHost("u@h", "/w/r/s")
        calls = []
        host._sh = lambda script, data=None, timeout=60: calls.append(script)
        script = host.kill_script("jetson.jsonl")
        self.assertIn("/w/r/s/jetson.jsonl.pid", script)
        self.assertIn("kill -TERM -- -$p", script)
        self.assertIn("kill -KILL $p", script)

        class Proc:
            killed = False

            def poll(self):
                return None

            def kill(self):
                self.killed = True
        proc = Proc()
        host.kill(proc, "jetson.jsonl")
        self.assertEqual(len(calls), 1)
        self.assertTrue(proc.killed)

    def test_a_failed_scenario_kills_remote_processes_on_their_own_host(self):
        killed = []

        class Host(acceptance.LocalHost):
            kind = "ssh"

            def kill(self, proc, out):
                killed.append(out)

        class Proc:
            def poll(self):
                return None
        scn = acceptance.Scenario(CATALOG["F0b"], make_env(make_pi=Host, make_jet=Host))
        scn.procs["helper"], scn.owners["helper"] = Proc(), (scn.jet, "jetson.jsonl")
        scn.terminate_all()
        self.assertEqual(killed, ["jetson.jsonl"])

    def test_run_scenario_terminates_remote_processes_and_fetches_traces_after_a_failure(self):
        killed, fetched = [], []

        class Proc:
            def poll(self):
                return None

        def boom(scn):
            scn.procs["helper"], scn.owners["helper"] = Proc(), (scn.jet, "jetson.jsonl")
            raise RuntimeError("scenario failed")

        with mock.patch.object(acceptance.Scenario, "run_standard", boom),                 mock.patch.object(acceptance.Scenario, "fetch_traces", lambda scn: fetched.append(scn.id)),                 mock.patch.object(acceptance.LocalHost, "kill", lambda host, proc, out: killed.append(out)):
            result = acceptance.run_scenario(CATALOG["F0b"], make_env(dataset={
                "manifest": "m", "sha256": "s", "observations": [{"id": 1, "sha256": "aa"}]}))
        self.assertFalse(result["pass"])
        self.assertEqual(result.get("error"), "RuntimeError: scenario failed")
        self.assertEqual(killed, ["jetson.jsonl"])
        self.assertEqual(fetched, ["F0b"])

    @unittest.skipUnless(shutil.which("sh") and shutil.which("sleep"), "needs a POSIX shell")
    def test_kill_by_pid_file_ends_the_process(self):
        with tempfile.TemporaryDirectory() as work:
            host = acceptance.SshHost("local", work)
            host.base = ["sh", "-c"]            # stub the ssh layer with a local shell
            proc = host.popen(["sleep", "30"], "out.txt", "err.txt")
            for _ in range(50):
                if (Path(work) / "out.txt.pid").exists():
                    break
                time.sleep(0.1)
            self.assertTrue((Path(work) / "out.txt.pid").read_text().strip().isdigit())
            host.kill(proc, "out.txt")
            self.assertIsNotNone(proc.wait(timeout=10))


class CoreSetTests(unittest.TestCase):
    def test_core_is_the_default_and_a_subset_of_the_catalog(self):
        core = acceptance.select_scenarios("core", None)
        self.assertEqual(len(core), len(CORE_IDS))
        self.assertTrue(10 <= len(core) <= 14)
        self.assertEqual(len(acceptance.select_scenarios("full", None)), len(SCENARIOS))
        self.assertEqual([sc["id"] for sc in acceptance.select_scenarios("core", "B01")], ["F0a", "F0b", "F0c"])
        self.assertEqual([sc["id"] for sc in acceptance.select_scenarios("core", "F21")], ["F21"])
        for needed in ("F0a", "F0b", "F10a", "F11", "F13", "F14", "F5", "F7a", "F12a", "F18", "F21"):
            self.assertIn(needed, CORE_IDS)

    def test_unrun_scenarios_are_listed_as_not_run(self):
        env = make_env()
        summary = acceptance.finish(env.rundir, env, "t", [{"id": "F0a", "scenario": "F0a", "covers": [], "spec": [],
                                                            "pass": True, "dir": "x"}], {})
        self.assertIn("F21", summary["not_run"])
        self.assertNotIn("F0a", summary["not_run"])
        self.assertIn("Not run", (env.rundir / "README.md").read_text())


class B01CompareTests(unittest.TestCase):
    def compare(self, local, remote):
        with tempfile.TemporaryDirectory() as tmp:
            rundir, results = Path(tmp), []
            for sid, route, det in (("F0a", "local", local), ("F0b", "remote", remote)):
                rows = [{"event_type": "offer", "request_id": "r", "schedule_index": 0},
                        {"event_type": "app_terminal", "request_id": "r", "winner_route": route,
                         "winner_detections": det}]
                (rundir / sid).mkdir()
                (rundir / sid / "pi.jsonl").write_text(chr(10).join(json.dumps(r) for r in rows))
                results.append({"scenario": sid, "dir": sid})
            return acceptance.compare_b01(rundir, results)

    def test_within_and_outside_the_tolerance(self):
        a = {"class_id": 1, "confidence": 0.5, "xmin": 0.1, "ymin": 0.1, "xmax": 0.5, "ymax": 0.5}
        self.assertEqual(self.compare([a], [dict(a, confidence=0.5009)])["status"], "pass")
        self.assertEqual(self.compare([a], [dict(a, confidence=0.5011)])["status"], "fail")
        self.assertEqual(self.compare([a], [dict(a, class_id=2)])["status"], "fail")
        self.assertEqual(self.compare([a], [])["status"], "fail")

    def test_not_run_when_either_scenario_was_skipped(self):
        self.assertEqual(acceptance.compare_b01(Path("."), [{"scenario": "F0a", "dir": "x"}]), {"status": "not run"})


class OvershootProbeTests(unittest.TestCase):
    def test_probe_reports_percentiles(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = acceptance.main(["overshoot-probe", "--n", "5", "--timeout-ms", "30"])
        data = json.loads(out.getvalue())
        self.assertEqual((code, data["n"], data["other_outcomes"]), (0, 5, 0))
        self.assertGreaterEqual(data["p99_ms"], data["p50_ms"])
        # the sample is the lateness against the Pi deadline of a real library timeout plus the wakeup
        self.assertGreaterEqual(data["p99_ms"], data["rpc_overshoot_p99_ms"] - 0.001)
        self.assertEqual(data["timeout_ms"], 30)
        self.assertEqual(acceptance.percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.99), 10)


class StandInTests(unittest.TestCase):
    def test_board_driver_runs_b01_on_a_loopback_stand_in(self):
        with tempfile.TemporaryDirectory() as runs:
            runs = Path(runs)
            deployment = runs / "standin.json"
            deployment.write_text(json.dumps({"kind": "stand-in", "revision": "abcdef1234", "port": 1,
                                              "connect_allowance_ms": 1, "config": "unused", "scale": 1,
                                              "dataset": {}}))
            with contextlib.redirect_stdout(io.StringIO()):
                code = acceptance.main(["--runs-dir", str(runs), "boards", "--deployment", str(deployment),
                                        "--only", "B01"])
            self.assertEqual(code, 0)
            (rundir,) = [p for p in runs.iterdir() if p.is_dir()]
            summary = json.loads((rundir / "summary.json").read_text())
            self.assertEqual([r["id"] for r in summary["scenarios"]], ["F0a-B01-r1", "F0b-B01-r1", "F0c-B01-r1"])
            self.assertTrue(summary["pass"], summary)
            self.assertEqual(summary["layer"], "loopback stand-in (orchestration only)")
            self.assertTrue((rundir / "commands.txt").read_text().strip())


class GroupedRunsTests(unittest.TestCase):
    """New runs go to their group when the runs folder has a layout marker, and stay flat otherwise."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "runs"
        make_runs(self.root, grouped=True)
        run_layout.clear_cache()

    def test_new_rundir_places_workstation_and_board_runs_in_their_groups(self):
        for prefix, group in (("week2-workstation", "runtime/workstation"), ("week2-direct", "runtime/boards"),
                              ("week2-standin", "runtime/standin")):
            rundir = acceptance.new_rundir(self.root, prefix, "abc1234")
            self.assertEqual(rundir.parent, self.root / group)
            self.assertTrue(rundir.is_dir())
        self.assertEqual(acceptance.new_rundir(self.root, "week2-direct", "abc1235", "runtime/standin").parent,
                         self.root / "runtime" / "standin")
        flat = Path(self._tmp.name) / "flat"
        self.assertEqual(acceptance.new_rundir(flat, "week2-direct", "abc1234").parent, flat)

    def test_boards_resolve_an_old_flat_deployment_path_and_place_the_run_in_its_group(self):
        deploy = self.root / "policies" / "calibration" / "week3-board-deploy-885595b-20261129T033014Z" / "deployment.json"
        deploy.parent.mkdir(parents=True, exist_ok=True)
        deploy.write_text(json.dumps({"kind": "stand-in", "revision": "abcdef1234", "port": 1, "connect_allowance_ms": 1,
                                      "config": "unused", "scale": 1, "dataset": {}}))
        old = self.root / "week3-board-deploy-885595b-20261129T033014Z" / "deployment.json"
        self.assertFalse(old.exists())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
            code = acceptance.main(["--runs-dir", str(self.root), "boards", "--deployment", str(old), "--only", "B01"])
        self.assertEqual(code, 0)
        self.assertIn("runs path relocated", err.getvalue())
        (rundir,) = list((self.root / "runtime" / "standin").glob("week2-standin-abcdef1-*"))
        self.assertTrue((rundir / "summary.json").is_file())
        self.assertEqual([p.name for p in self.root.glob("week2-*")], [])               # nothing new at the root

    def test_the_group_option_overrides_the_prefix_rule_and_a_bad_group_is_refused(self):
        deploy = self.root / "designs" / "dep.json"
        deploy.write_text(json.dumps({"kind": "stand-in", "revision": "abcdef1234", "port": 1, "connect_allowance_ms": 1,
                                      "config": "unused", "scale": 1, "dataset": {}}))
        with contextlib.redirect_stdout(io.StringIO()):
            code = acceptance.main(["--runs-dir", str(self.root), "--group", "runtime/boards", "boards",
                                    "--deployment", str(deploy), "--only", "B01"])
        self.assertEqual(code, 0)
        self.assertEqual(len(list((self.root / "runtime" / "boards").glob("week2-standin-abcdef1-*"))), 1)
        with self.assertRaises(run_layout.LayoutError):
            acceptance.main(["--runs-dir", str(self.root), "--group", "nonsense", "boards", "--deployment", str(deploy),
                             "--only", "B01"])


class ConnectTimeoutTrapTests(unittest.TestCase):
    PROFILE_CONNECT_MS = 5000      # the approved test profile's value

    def test_refusal_scenarios_do_not_wait_for_the_channel_to_become_ready(self):
        """A refusal window shorter than the connect timeout lets attempt 1 succeed when the window ends (F10a)."""
        checked = []
        for sc in SCENARIOS:
            proxy = sc.get("proxy") or {}
            specs = [proxy.get("default", {})] + proxy.get("connections", [])
            if not {"refuse", "refuse_window"} & {spec.get("mode") for spec in specs}:
                continue
            checked.append(sc["id"])
            connect = sc.get("requester", {}).get("connect_timeout_ms", self.PROFILE_CONNECT_MS)
            self.assertLessEqual(connect, 100, sc["id"])
        self.assertIn("F10a", checked)

    def test_the_connect_override_reaches_the_requester_config(self):
        profile = copy.deepcopy(BASE_CONFIG)
        profile["requester"]["connect_timeout_ms"] = self.PROFILE_CONNECT_MS
        scn = acceptance.Scenario(CATALOG["F10a"], make_env(base_config=profile))
        self.assertEqual(json.loads(scn.config_bytes)["requester"]["connect_timeout_ms"], 100)


class LateSendTests(unittest.TestCase):
    def derive(self, measured):
        env = make_env(detector="tiny", measured_service_ms=measured)
        return acceptance.Scenario(CATALOG["F21"], env).sc["late_send"]

    def test_margins_hold_for_the_measured_service(self):
        for measured in (None, 20, 47, 100, 130, 200):
            late = self.derive(measured)
            self.assertGreaterEqual(late["send_after_deadline_ms"], 100, measured)
            self.assertGreaterEqual(late["send_before_w_ms"], 100, measured)
            self.assertEqual(late["service_ms_used"], max(100, measured or 0))
        # the approved package: d = 300, deadline 600; with a 47 ms service padded to 100 the send is d/2 late
        late = self.derive(47)
        self.assertEqual((late["before_send_delay_ms"], late["send_after_deadline_ms"], late["send_before_w_ms"]),
                         (350, 150, 150))

    def test_the_before_send_stretch_is_the_derived_value_not_the_catalog_literal(self):
        env = make_env(detector="tiny", measured_service_ms=130)
        plan = acceptance.Scenario(CATALOG["F21"], env).helper_plan()
        self.assertEqual({f["hook"]: f["delay_ms"] for f in plan["faults"]}["before_send_delay"], 320)

    def test_setup_fails_loudly_when_the_margin_cannot_hold(self):
        for measured in (500, 600):                      # above D - d/2 = 450 the send cannot be that late
            with self.assertRaises(ValueError) as caught:
                self.derive(measured)
            self.assertIn("F21 timing premise", str(caught.exception))
        sc = copy.deepcopy(CATALOG["F21"])
        sc["proxy"] = {"default": {"mode": "delay", "ms": 150}}      # a proxy delay below twice the margin
        with self.assertRaises(ValueError):
            acceptance.Scenario(sc, make_env())
        result = acceptance.run_scenario(sc, make_env())
        self.assertFalse(result["pass"])
        self.assertIn("margin", result["error"])

    def test_the_margin_scales_with_the_scale_factor(self):
        late = acceptance.Scenario(CATALOG["F21"], make_env(scale=2)).sc["late_send"]
        self.assertEqual(late["margin_ms"], 200)
        self.assertGreaterEqual(late["send_after_deadline_ms"], 200)
        self.assertGreaterEqual(late["send_before_w_ms"], 200)


class ProbeSiteTests(unittest.TestCase):
    def test_the_driver_passes_the_site_to_the_probe(self):
        pi_env = make_env(python_pi="/usr/bin/python3")
        self.assertEqual(argv_value(acceptance.Scenario(CATALOG["F19"], pi_env).client_argv(), "--site"), "pi")
        local = make_env()                      # same interpreter as the driver: a workstation run
        self.assertEqual(argv_value(acceptance.Scenario(CATALOG["F19"], local).client_argv(), "--site"), "workstation")

    def test_the_probe_records_the_site_it_was_given(self):
        from fleetmesh import dedup_probe
        with tempfile.TemporaryDirectory() as tmp:
            workspace = acceptance.build_workspace(Path(tmp) / "ws")
            script = Path(tmp) / "steps.json"
            script.write_text(json.dumps({"steps": [{"label": "a", "request": "r", "attempt": 1, "at_ms": 0,
                                                     "timeout_ms": 100, "observation": 1}]}))
            for site in ("pi", "workstation"):
                out = io.StringIO()
                argv = ["--root", workspace["root"], "--dataset", workspace["manifest"], "--script", str(script),
                        "--run-id", RUN, "--revision", "r", "--site", site, "--target-ip", "127.0.0.1", "--port", "1",
                        "--max-jpeg-bytes", "100000", "--allow-fault-injection"]
                with contextlib.redirect_stdout(out), mock.patch.object(dedup_probe, "run_probe"):
                    self.assertEqual(dedup_probe.main(argv), 0)
                start = next(json.loads(line) for line in out.getvalue().splitlines()
                             if json.loads(line)["event_type"] == "run_start")
                self.assertEqual(start["site"], site)
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                dedup_probe.main(argv[:argv.index("--site")] + argv[argv.index("--site") + 2:])


class B01OrderTests(B01CompareTests):
    A = {"class_id": 1, "confidence": 0.9, "xmin": 0.1, "ymin": 0.1, "xmax": 0.4, "ymax": 0.4}
    B = {"class_id": 1, "confidence": 0.8, "xmin": 0.5, "ymin": 0.5, "xmax": 0.9, "ymax": 0.9}
    C = {"class_id": 2, "confidence": 0.7, "xmin": 0.1, "ymin": 0.5, "xmax": 0.3, "ymax": 0.9}

    def test_a_swapped_order_between_cpu_and_cuda_passes(self):
        self.assertEqual(self.compare([self.A, self.B, self.C], [self.C, self.B, self.A])["status"], "pass")
        near = [dict(d, xmin=d["xmin"] + 0.0005) for d in (self.B, self.A)]
        self.assertEqual(self.compare([self.A, self.B], near)["status"], "pass")

    def test_equal_scores_in_either_order_pass(self):
        twin = dict(self.B, confidence=self.A["confidence"])
        self.assertEqual(self.compare([self.A, twin], [twin, self.A])["status"], "pass")

    def test_matching_is_one_to_one(self):
        # two local detections near the same remote one: the second remote detection cannot be reused
        a2 = dict(self.A, xmin=0.1005)
        self.assertEqual(self.compare([self.A, a2], [self.A, self.B])["status"], "fail")
        self.assertEqual(self.compare([self.A, self.A], [self.A, self.B])["status"], "fail")

    def test_an_out_of_tolerance_or_wrong_class_pair_still_fails_after_reordering(self):
        self.assertEqual(self.compare([self.A, self.B], [dict(self.B, xmax=0.9012), self.A])["status"], "fail")
        self.assertEqual(self.compare([self.A, self.C], [dict(self.C, class_id=1), self.A])["status"], "fail")
        result = self.compare([self.A, self.B], [self.B, dict(self.A, confidence=0.9021)])
        self.assertEqual(result["status"], "fail")
        self.assertGreater(result["max_abs_diff"], 1e-3)

    def test_match_detections_reports_the_worst_nearest_difference(self):
        matched, worst = acceptance.match_detections([self.A, self.C], [self.C, dict(self.A, confidence=0.9004)], 1e-3)
        self.assertTrue(matched)
        self.assertAlmostEqual(worst, 0.0004, places=6)
        self.assertFalse(acceptance.match_detections([self.A], [self.C], 1e-3)[0])
        self.assertEqual(acceptance.match_detections([self.A], [self.C], 1e-3)[1], float("inf"))


class PreflightFactsTests(unittest.TestCase):
    """`run_helper_probe` reads what only the live helper can tell: providers, manifest, service."""

    class FakeScenario:
        providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]
        refusals = 0
        captured = {}

        def __init__(self, sc, env, suffix=""):
            type(self).captured["steps"] = sc["steps"]
            self.sdir = env.rundir / "scenarios" / ("PF" + suffix)
            self.sdir.mkdir(parents=True)
            self.jet, self.pi, self.helper_port, self.procs = self, self, 5001, {}

        def stage(self):
            pass

        def start_helper(self):
            pass

        def fetch(self, host, rel):
            rows = [{"event_type": "run_start", "session_providers": type(self).providers,
                     "model_manifest_sha256": "mm"}]
            rows += [{"event_type": "work_end", "service_ns": ns} for ns in (40_000_000, 50_000_000, 90_000_000,
                                                                              50_000_000, 45_000_000)]
            rows += [{"event_type": "admission", "action": "refuse"}] * type(self).refusals
            (self.sdir / rel).write_text(chr(10).join(json.dumps(r) for r in rows))

        def run(self, argv, timeout=60):
            if "reconnect-probe" in argv:
                type(self).captured["reconnect"] = argv
                return 0, '{"n": 20, "p99_ms": 3.5}', ""
            return 0, '{"n": 50, "p99_ms": 21.0}', ""

        def run_client(self):
            pass

        def terminate_all(self):
            pass

        def fetch_traces(self):
            self.fetch(self.jet, "jetson.jsonl")

    def facts(self, providers):
        self.FakeScenario.providers = providers
        env = make_env(manifest_sha="mm")
        with mock.patch.object(acceptance, "Scenario", self.FakeScenario):
            return acceptance.run_helper_probe(env, env.rundir)

    def test_probe_timeout_stays_below_the_cap_and_the_reconnect_probe_uses_the_approved_n(self):
        self.facts(["CUDAExecutionProvider"])
        cap = BASE_CONFIG["helper"]["max_rpc_remaining_ms"]
        steps = self.FakeScenario.captured["steps"]
        self.assertEqual(len(steps), 5)
        self.assertTrue(all(step["timeout_ms"] < cap for step in steps))
        argv = self.FakeScenario.captured["reconnect"]
        self.assertEqual(argv[argv.index("--n") + 1], "100")

    def test_refused_probe_requests_are_counted(self):
        self.FakeScenario.refusals = 4
        try:
            facts = self.facts(["CUDAExecutionProvider"])
        finally:
            self.FakeScenario.refusals = 0
        self.assertEqual(facts["probe_refusals"], 4)
        self.assertTrue(acceptance.evaluate_preflight(good_facts() | facts, DEPLOYMENT, PROFILE))

    def test_session_providers_come_from_the_live_helper_run_start(self):
        for providers in (["CUDAExecutionProvider", "CPUExecutionProvider"], ["CPUExecutionProvider"], ["X"]):
            self.assertEqual(self.facts(providers)["session_providers"], providers)
        self.assertEqual(self.facts(["CPUExecutionProvider"])["model_manifest_sha256"], "mm")

    def test_facts_carry_the_probe_timings_and_the_median_service(self):
        facts = self.facts(["CUDAExecutionProvider"])
        self.assertEqual((facts["reconnect_p99_ms"], facts["handoff_overshoot_p99_ms"]), (3.5, 21.0))
        self.assertEqual((facts["service_ms_p50"], facts["service_ms_max"], facts["service_samples"]), (50.0, 90.0, 5))
        self.assertNotIn("probe_error", facts)
        self.assertEqual(acceptance.evaluate_preflight(
            good_facts() | {"session_providers": facts["session_providers"]}, DEPLOYMENT), [])
        cpu_first = self.facts(["CPUExecutionProvider", "CUDAExecutionProvider"])
        self.assertTrue(acceptance.evaluate_preflight(good_facts() | cpu_first, DEPLOYMENT))


class RequesterWarmupTests(unittest.TestCase):
    """The Pi requester warms its local model before the schedule (F12a's fallback must not be cold)."""

    def run_command(self, warmup, detector="tiny", **overrides):
        import argparse
        from fleetmesh import __main__ as entry
        infers = []

        class Detector:
            labels = ["a"]

            def __init__(self, *a, **k):
                pass

            def infer(self, jpeg, max_pixels):
                infers.append(jpeg)
                return [], None

            def environment(self):
                return {"manifest_sha256": "00" * 32, "weights_sha256": "0" * 64, "onnxruntime_version": "x",
                        "session_providers": ["CPUExecutionProvider"]}

        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "c.json"
            config.write_text(json.dumps(BASE_CONFIG))
            args = argparse.Namespace(
                site="pi", revision="r", config=config, mode="local", dataset=Path("d.json"), schedule=Path("s.json"),
                run_id=RUN, target_ip="127.0.0.1", port=1, detector=detector, fake_service_ms=0, warmup=warmup,
                fault_plan=None, allow_fault_injection=detector == "fake", transport_path="direct",
                start_delay_ms=1, start_at_unix_ns=None, policy=None, policy_config=None, drain_timeout_ms=1,
                root=Path(tmp))
            vars(args).update(overrides)
            patches = [mock.patch.object(entry, "observations", lambda *a: (None, [({"id": 1}, "p")])),
                       mock.patch.object(entry, "load_jpeg", lambda *a: b"jpeg"),
                       mock.patch("fleetmesh.detector.Detector", Detector),
                       mock.patch("fleetmesh.requester.run_requester", lambda **k: ("completed", {}))]
            with contextlib.ExitStack() as stack, contextlib.redirect_stdout(io.StringIO()):
                for patch in patches:
                    stack.enter_context(patch)
                entry.requester_command(args, None)
        return infers

    def test_the_requester_warms_the_local_model_the_requested_number_of_times(self):
        self.assertEqual(len(self.run_command(3)), 3)
        self.assertEqual(self.run_command(None), [])

    def test_the_fake_detector_is_never_warmed(self):
        self.assertEqual(self.run_command(3, detector="fake"), [])

    def test_the_start_delay_and_the_shared_anchor_are_exclusive(self):
        with self.assertRaises(ValueError):
            self.run_command(3, start_at_unix_ns=5)
        with self.assertRaises(ValueError):
            self.run_command(3, start_delay_ms=None)
        self.assertEqual(len(self.run_command(3, start_delay_ms=None, start_at_unix_ns=5)), 3)


class KillStandInTests(unittest.TestCase):
    """Loopback stand-ins of the POSIX-only remote-kill test (the shell and pid-file layer needs `sh`)."""

    def test_a_failed_scenario_ends_a_real_local_process(self):
        import sys
        with tempfile.TemporaryDirectory() as work:
            host = acceptance.LocalHost(work)
            scn = acceptance.Scenario(CATALOG["F0b"], make_env(make_pi=lambda sdir: host, make_jet=lambda sdir: host))
            scn.spawn("helper", host, [sys.executable, "-c", "import time; time.sleep(60)"], "out.txt", "err.txt")
            proc = scn.procs["helper"]
            self.assertIsNone(proc.poll())
            scn.terminate_all()
            self.assertIsNotNone(proc.wait(timeout=10))

    def test_ssh_kill_reads_the_pid_file_then_ends_the_local_client_even_if_ssh_fails(self):
        import subprocess

        class Proc:
            def __init__(self, code=None):
                self.killed, self.code = False, code

            def poll(self):
                return self.code

            def kill(self):
                self.killed = True

        for failure in (None, subprocess.TimeoutExpired("ssh", 30), OSError("no ssh")):
            host = acceptance.SshHost("u@h", "/w/r/s")
            scripts = []

            def sh(script, data=None, timeout=60, failure=failure):
                scripts.append(script)
                if failure:
                    raise failure

            host._sh = sh
            proc, done = Proc(), Proc(0)
            host.kill(proc, "jetson.jsonl")
            self.assertEqual(len(scripts), 1)
            self.assertIn("cat /w/r/s/jetson.jsonl.pid", scripts[0])
            self.assertTrue(proc.killed)
            host.kill(done, "x")
            self.assertFalse(done.killed)

    def test_ssh_popen_records_the_pid_of_the_real_process_before_exec(self):
        host = acceptance.SshHost("u@h", "/w/r/s")
        seen = []
        with mock.patch.object(acceptance.subprocess, "Popen", lambda argv: seen.append(argv)):
            host.popen(["python", "-m", "x"], "jetson.jsonl", "jetson.err")
        script = seen[0][-1]
        self.assertLess(script.index("echo $$ > jetson.jsonl.pid"), script.index("exec python -m x"))


class RevisionStampTests(unittest.TestCase):
    """A board without git proves its revision with the REVISION stamp written at deploy."""

    STAMP = "commit r1" + chr(10) + "archive_sha256 aa11" + chr(10) + "proto_sha256 aa" + chr(10)

    class Host:
        def __init__(self, files, git=None):
            self.files, self.git, self.calls = files, git, []

        def run(self, argv, timeout=60):
            self.calls.append(argv[0])
            if argv[0] == "cat":
                return (0, self.files[argv[1]], "") if argv[1] in self.files else (1, "", "no such file")
            if argv[0] == "git":
                return (0, self.git + chr(10), "") if self.git else (127, "", "git: not found")
            raise AssertionError(argv)

    CFG = {"repo": "/b/ef/repo"}

    def test_a_board_without_git_is_read_from_its_stamp(self):
        host = self.Host({"/b/ef/source/REVISION": self.STAMP})
        revision, stamp = acceptance.read_revision(host, self.CFG)
        self.assertEqual((revision, stamp["archive_sha256"], stamp["proto_sha256"]), ("r1", "aa11", "aa"))
        self.assertNotIn("git", host.calls)

    def test_the_stamp_is_read_before_git_and_git_is_the_fallback(self):
        host = self.Host({"/b/ef/repo/REVISION": self.STAMP}, git="other")
        self.assertEqual(acceptance.read_revision(host, self.CFG)[0], "r1")
        self.assertEqual(acceptance.read_revision(self.Host({}, git="g1"), self.CFG), ("g1", {}))
        self.assertEqual(acceptance.read_revision(self.Host({"/x/REVISION": self.STAMP}), {**self.CFG, "stamp": "/x/REVISION"})[0], "r1")

    def test_neither_stamp_nor_git_fails_clearly(self):
        self.assertEqual(acceptance.read_revision(self.Host({}), self.CFG), (None, {}))
        problems = acceptance.evaluate_preflight(good_facts() | {"pi_revision": None, "pi_stamp": {}}, DEPLOYMENT)
        self.assertTrue(any("no REVISION stamp and no git" in p for p in problems))

    def test_the_stamp_hashes_and_commit_are_compared(self):
        stamp = acceptance.parse_stamp(self.STAMP)
        ok = good_facts() | {"pi_stamp": stamp}
        self.assertEqual(acceptance.evaluate_preflight(ok, DEPLOYMENT | {"archive_sha256": "aa11"}), [])
        self.assertTrue(acceptance.evaluate_preflight(ok, DEPLOYMENT | {"archive_sha256": "bb"}))
        self.assertTrue(acceptance.evaluate_preflight(ok | {"pi_stamp": dict(stamp, proto_sha256="zz")}, DEPLOYMENT))
        self.assertTrue(acceptance.evaluate_preflight(ok | {"pi_revision": "r2"}, DEPLOYMENT))


class RemoteHostDriverTests(unittest.TestCase):
    """The ssh path keeps its trace files on the board: the local scenario directory must still exist."""

    class RemoteLike(acceptance.LocalHost):
        kind = "ssh"

        def __init__(self, workdir):
            self.workdir = Path(tempfile.mkdtemp())      # the board's directory, elsewhere

    def test_stage_creates_the_local_scenario_directory(self):
        env = make_env(make_pi=self.RemoteLike, make_jet=self.RemoteLike,
                       dataset={"manifest": "m", "sha256": "d", "observations": [{"id": n, "sha256": "s"} for n in (1, 2, 3)]})
        scn = acceptance.Scenario(CATALOG["F0b"], env)
        self.assertFalse(scn.sdir.exists())
        scn.stage()
        self.assertTrue((scn.sdir / "config.json").exists())

    def test_fetch_traces_survives_a_hung_or_failing_remote(self):
        class Hung(self.RemoteLike):
            def get(self, rel):
                raise acceptance.subprocess.TimeoutExpired("ssh", 60)
        scn = acceptance.Scenario(CATALOG["F0b"], make_env(make_pi=Hung, make_jet=self.RemoteLike))
        scn.sdir.mkdir(parents=True)
        scn.fetch_traces()           # must not raise

    def test_ssh_calls_never_read_the_drivers_stdin(self):
        host = acceptance.SshHost("u@h", "/w")
        with mock.patch.object(acceptance.subprocess, "run") as run:
            host._sh("true")
            self.assertEqual(run.call_args.kwargs.get("stdin"), acceptance.subprocess.DEVNULL)
            host._sh("cat > f", b"data")
            self.assertNotIn("stdin", run.call_args.kwargs)


if __name__ == "__main__":
    unittest.main()
