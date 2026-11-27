"""Layer W/L: the acceptance catalog, pure driver logic, and the board driver on a loopback stand-in."""

import contextlib
import io
import json
from pathlib import Path
import re
import tempfile
import unittest

from fleetmesh import acceptance
from fleetmesh.acceptance_scenarios import BASE_CONFIG, BOARD_REPEATS, CATALOG, SCENARIOS, W_ONLY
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
            "firewall_readback": "ACCEPT tcp dpt:50051", "reconnect_p99_ms": 12.0}


DEPLOYMENT = {"revision": "r1", "port": 50051, "power_mode": "25W", "connect_allowance_ms": 30}


class PreflightTests(unittest.TestCase):
    def test_good_facts_pass(self):
        self.assertEqual(acceptance.evaluate_preflight(good_facts(), DEPLOYMENT), [])

    def test_each_failure_is_reported(self):
        bad = good_facts() | {"pi_revision": "other", "jetson_proto_sha256": "bb", "power_mode": "MAXN",
                              "session_providers": ["CPUExecutionProvider"], "firewall_readback": "",
                              "reconnect_p99_ms": 99.0}
        problems = acceptance.evaluate_preflight(bad, DEPLOYMENT)
        self.assertEqual(len(problems), 6, problems)
        self.assertTrue(any("return to the owner" in p for p in problems))

    def test_deployment_file_must_live_under_runs(self):
        with tempfile.TemporaryDirectory() as runs, tempfile.TemporaryDirectory() as elsewhere:
            path = Path(elsewhere) / "dep.json"
            path.write_text("{}")
            with self.assertRaises(ValueError):
                acceptance.load_deployment(path, runs)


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
