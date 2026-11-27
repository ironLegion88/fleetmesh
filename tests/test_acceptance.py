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

from fleetmesh import acceptance
from fleetmesh.acceptance_scenarios import BASE_CONFIG, BOARD_REPEATS, CATALOG, CORE_IDS, SCENARIOS, W_ONLY
from fleetmesh.dedup_probe import parse_steps
from fleetmesh.fault_proxy import parse_script
from fleetmesh.faults import parse_plan
from fleetmesh.runtime_config import parse_config
import copy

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
            "handoff_overshoot_p99_ms": 2.0, "service_ms_p50": 47.0}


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
                         [("after_inference_delay", 60), ("before_send_delay", 280)])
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
        for needed in ("F0a", "F0b", "F10a", "F11", "F13", "F14", "F5", "F7a", "F18", "F21"):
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
            code = acceptance.main(["overshoot-probe", "--n", "10", "--interval-ms", "2"])
        data = json.loads(out.getvalue())
        self.assertEqual((code, data["n"]), (0, 10))
        self.assertGreaterEqual(data["p99_ms"], data["p50_ms"])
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


if __name__ == "__main__":
    unittest.main()
