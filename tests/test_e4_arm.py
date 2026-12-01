import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from fleetmesh import heldout_plan as hp, policy_boards as pb
from fleetmesh.faults import deterministic_request_id
from fleetmesh.policy_runs import ArmRun

import heldout_fixture as fx


class E4ArmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        design = fx.write_design(root / "design")
        cls.plan = hp.build_plan(design, standin=True)
        cls.specs = {s["name"]: s for s in pb.expand_plan(cls.plan)}
        cls.env = pb.build_env(SimpleNamespace(), {"revision": "r" * 40, "kind": "stand-in"}, cls.plan, root / "run", True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def arm(self, name):
        spec = self.specs[name]
        return ArmRun(self.env, pb.build_arm(spec, self.plan, name), "arms")

    @staticmethod
    def flag(argv, name):
        return argv[argv.index(name) + 1]

    def test_a_proxy_arm_dials_the_proxy_and_stages_its_script(self):
        run = self.arm("e4-una-B1")
        self.assertTrue(run.faulty)
        self.assertEqual(run.client_endpoint(), ("127.0.0.1", run.ports["proxy"]))
        argv = run.requester_argv(1)
        self.assertEqual((self.flag(argv, "--target-ip"), self.flag(argv, "--port")), ("127.0.0.1", str(run.ports["proxy"])))
        self.assertEqual(self.flag(argv, "--transport-path"), "fault-proxy")
        self.assertEqual(self.flag(run.helper_argv(), "--transport-path"), "fault-proxy")
        proxy = run.proxy_argv()
        self.assertEqual(self.flag(proxy, "--upstream-port"), str(run.ports["helper"]))
        self.assertEqual(self.flag(proxy, "--run-id"), run.run_hex)
        run.stage()
        self.assertEqual(json.loads(Path(run.pi.path("proxy-script.json")).read_text()), {"default": {"mode": "refuse"}})
        self.assertEqual(self.flag(argv, "--transport-path"), "fault-proxy")

    def test_an_expiry_arm_gets_a_helper_plan_for_every_offer_from_the_wire_run_id(self):
        run = self.arm("e4-exp-B5")
        self.assertTrue(run.has_helper_plan and not run.proxy_script)
        self.assertIn("--fault-plan", run.helper_argv())
        run.stage()
        faults = json.loads(Path(run.jet.path("helper-plan.json")).read_text())["faults"]
        self.assertEqual(len(faults), 240)
        self.assertEqual(faults[7], {"hook": "after_inference_delay", "delay_ms": 250,
                                     "select": {"request_id": deterministic_request_id(run.run_hex, 7)}})
        self.assertEqual(len({f["select"]["request_id"] for f in faults}), 240)

    def test_the_plan_is_per_attempt_because_the_run_id_is_per_attempt(self):
        first, second = self.arm("e4-exp-B5"), self.arm("e4-exp-B5")
        second.run_hex = "f" * 32
        self.assertNotEqual(first.helper_plan_bytes(), second.helper_plan_bytes())

    def test_overload_and_nominal_arms_use_runtime_overrides_without_fault_flags(self):
        ovl = self.arm("e4-ovl-B1")
        self.assertFalse(ovl.faulty)
        self.assertEqual(ovl.config["helper"]["max_pending"], 0)
        una = self.arm("e4-una-B1")
        self.assertEqual(una.config["requester"]["connect_timeout_ms"], 100)
        nom = self.arm("e4-nom-seq-nano")
        self.assertFalse(nom.faulty or nom.proxy_script)
        self.assertEqual(nom.config["helper"]["max_pending"], self.env.base_config["helper"]["max_pending"])

    def test_an_e3_arm_is_fault_free(self):
        run = self.arm("main-b1-B2")
        self.assertFalse(run.faulty or run.has_helper_plan or run.proxy_script)
        self.assertNotIn("--fault-plan", run.helper_argv())
        self.assertNotEqual(self.flag(run.requester_argv(1), "--transport-path"), "fault-proxy")
        self.assertEqual(run.client_endpoint(), (self.env.target_ip, run.ports["helper"]))


if __name__ == "__main__":
    unittest.main()
