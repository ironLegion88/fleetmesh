import copy
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from fleetmesh import policy_boards as pb
from fleetmesh.acceptance import build_requester_workspace, offers_sha256
from fleetmesh.policy_runs import ArmRun

HELD = [159458, 229111, 397351, 12345, 777]


def offers_for(plan, ids_pool=HELD):
    offsets = pb.plan_offsets(plan)
    ids = [ids_pool[i % len(ids_pool)] for i in range(len(offsets))]
    return {"block": 1, "observation_ids": ids, "sequence_sha256": offers_sha256(offsets, ids),
            "rule": "offer i of block k uses held_out[((k - 1) x 240 + i) mod 300]"}


def treatment_spec(plan, **extra):
    return {"name": "main-b1-B1", "stage": "H-M1", "kind": "treatment", "policy": "B1", "guard": "common",
            "allowance_ms": None, "offers": offers_for(plan), "condition": "MAIN", "block": 1, **extra}


class BuildArmOffersTests(unittest.TestCase):
    def test_the_offered_sequence_reaches_the_arm_with_provenance(self):
        plan = pb.standin_plan()
        arm = pb.build_arm(treatment_spec(plan), plan, "main-b1-B1")
        self.assertEqual(arm["requester"]["observation_ids"], offers_for(plan)["observation_ids"])
        held = arm["provenance"]["heldout"]
        self.assertEqual((held["condition"], held["block"]), ("MAIN", 1))
        self.assertEqual(held["planned_sequence_sha256"], offers_for(plan)["sequence_sha256"])

    def test_a_control_keeps_provenance_but_offers_nothing(self):
        plan = pb.standin_plan()
        spec = treatment_spec(plan, kind="control", policy=None, name="main-b1-B1-control")
        arm = pb.build_arm(spec, plan, spec["name"])
        self.assertNotIn("observation_ids", arm["requester"])
        self.assertIn("heldout", arm["provenance"])

    def test_a_changed_sequence_is_refused(self):
        plan = pb.standin_plan()
        spec = treatment_spec(plan)
        spec["offers"]["observation_ids"][3] = 999
        with self.assertRaises(ValueError):
            pb.build_arm(spec, plan, "x")
        spec = treatment_spec(plan)
        spec["offers"]["observation_ids"] = spec["offers"]["observation_ids"][:-1]
        with self.assertRaises(ValueError):
            pb.build_arm(spec, plan, "x")

    def test_calibration_specs_have_no_offered_sequence(self):
        plan = pb.standin_plan()
        for spec in pb.expand_plan(plan):
            arm = pb.build_arm(spec, plan, spec["name"]) if spec["kind"] != "regression" else {"requester": {}}
            self.assertNotIn("observation_ids", arm["requester"])
            self.assertNotIn("provenance", arm)


class StagedArmTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.plan = pb.standin_plan()
        self.env = pb.build_env(SimpleNamespace(), {"revision": "r" * 40, "kind": "stand-in"}, self.plan, root / "run", True)
        self.workspace = self.env.dataset
        self.held = build_requester_workspace(self.workspace["root"], HELD)

    def tearDown(self):
        self.tmp.cleanup()

    def arm_run(self, spec):
        arm = pb.build_arm(spec, self.plan, spec["name"])
        self.env.requester_dataset = self.held
        return ArmRun(self.env, arm, "arms")

    def test_the_requester_reads_the_held_out_manifest_and_the_foreground_keeps_the_probe_images(self):
        run = self.arm_run(treatment_spec(self.plan))
        argv = run.requester_argv(1)
        self.assertEqual(argv[argv.index("--dataset") + 1], self.held["manifest"])
        self.assertNotEqual(self.held["manifest"], self.workspace["manifest"])
        fg = run.foreground_argv(1)
        self.assertEqual(fg[fg.index("--dataset") + 1], self.workspace["manifest"])
        run.stage()
        requester = json.loads(Path(run.pi.path("schedule.json")).read_text())
        self.assertEqual(requester["dataset_sha256"], self.held["sha256"])
        self.assertEqual([j["observation_id"] for j in requester["jobs"]], offers_for(self.plan)["observation_ids"])
        foreground = json.loads(Path(run.jet.path("fg-schedule.json")).read_text())
        self.assertEqual(foreground["dataset_sha256"], self.workspace["sha256"])
        self.assertTrue({j["observation_id"] for j in foreground["jobs"]} <= {1, 2, 3})

    def test_the_arm_manifest_records_provenance(self):
        run = self.arm_run(treatment_spec(self.plan))
        run.stage()
        manifest = json.loads((run.sdir / "arm-manifest.json").read_text())
        offered = manifest["requester"]["offered"]
        self.assertEqual(len(offered), len(pb.plan_offsets(self.plan)))
        by_id = {o["id"]: o["sha256"] for o in self.held["observations"]}
        self.assertTrue(all(o["jpeg_sha256"] == by_id[o["observation_id"]] for o in offered))
        self.assertEqual(manifest["requester"]["dataset_sha256"], self.held["sha256"])
        self.assertEqual(manifest["requester"]["sequence_sha256"], offers_for(self.plan)["sequence_sha256"])
        self.assertEqual(manifest["requester"]["schedule_sha256"], run.schedule_sha["requester"])
        self.assertEqual(manifest["heldout"]["block"], 1)
        self.assertIn("rotation", manifest["heldout"])
        self.assertEqual(manifest["foreground"]["jobs"], len(run.fg["offsets_ms"]))

    def test_a_control_arm_stages_no_requester_schedule(self):
        spec = treatment_spec(self.plan, kind="control", policy=None, name="main-b1-B1-control")
        run = self.arm_run(spec)
        run.stage()
        manifest = json.loads((run.sdir / "arm-manifest.json").read_text())
        self.assertNotIn("requester", manifest)
        self.assertIn("foreground", manifest)

    def test_an_arm_without_a_sequence_reads_the_probe_dataset(self):
        spec = {"name": "b1-B1", "stage": "B-1", "kind": "smoke", "policy": "B1", "guard": "common", "allowance_ms": None}
        run = self.arm_run(spec)
        argv = run.requester_argv(1)
        self.assertEqual(argv[argv.index("--dataset") + 1], self.workspace["manifest"])


def preflight(plan, specs, deployment, facts_extra=None):
    facts = {"pi_config_sha256": "c" * 64, "jetson_config_sha256": "c" * 64, "pi_policy_sha256": "e" * 64,
             "jetson_policy_sha256": "e" * 64, **(facts_extra or {})}
    return pb.requester_dataset_problems(facts, deployment, plan, specs, False)


class RequesterDatasetPreflightTests(unittest.TestCase):
    def setUp(self):
        self.plan = pb.standin_plan()
        self.spec = treatment_spec(self.plan)
        digest, annotation = "m" * 64, "a" * 64
        self.plan["requester_dataset"] = {"sha256": digest, "count": 5, "annotation_sha256": annotation}
        self.deployment = {"requester_dataset": {"sha256": digest, "count": 5, "annotation_sha256": annotation,
                                                 "observations": [{"id": i, "sha256": "x"} for i in HELD]}}
        self.facts = {"pi_requester_dataset_sha256": digest, "pi_requester_dataset_count": 5,
                      "pi_requester_dataset_annotation_sha256": annotation}

    def test_a_matching_deployment_has_no_problems(self):
        self.assertEqual(preflight(self.plan, [self.spec], self.deployment, self.facts), [])

    def test_a_digest_mismatch_on_the_pi_is_refused(self):
        self.facts["pi_requester_dataset_sha256"] = "z" * 64
        self.assertTrue(any("manifest digest" in p for p in preflight(self.plan, [self.spec], self.deployment, self.facts)))

    def test_a_wrong_count_or_annotation_is_refused(self):
        self.facts["pi_requester_dataset_count"] = 299
        self.facts["pi_requester_dataset_annotation_sha256"] = "q" * 64
        found = preflight(self.plan, [self.spec], self.deployment, self.facts)
        self.assertTrue(any("entry count" in p for p in found) and any("annotation digest" in p for p in found))

    def test_a_deployment_that_differs_from_the_plan_is_refused(self):
        dep = copy.deepcopy(self.deployment)
        dep["requester_dataset"]["sha256"] = "y" * 64
        self.facts["pi_requester_dataset_sha256"] = "y" * 64
        self.assertTrue(any("differs from the plan" in p for p in preflight(self.plan, [self.spec], dep, self.facts)))

    def test_an_offered_image_missing_from_the_manifest_is_refused(self):
        dep = copy.deepcopy(self.deployment)
        dep["requester_dataset"]["observations"] = dep["requester_dataset"]["observations"][:3]
        dep["requester_dataset"]["count"] = 3
        self.plan["requester_dataset"]["count"] = 3
        self.facts["pi_requester_dataset_count"] = 3
        self.assertTrue(any("not in the held-out manifest" in p for p in preflight(self.plan, [self.spec], dep, self.facts)))

    def test_a_missing_deployment_entry_is_refused(self):
        self.assertTrue(preflight(self.plan, [self.spec], {}, self.facts))

    def test_a_calibration_plan_has_nothing_to_check(self):
        self.assertEqual(preflight(pb.standin_plan(), [], {}, {}), [])


class SshPreflightTests(unittest.TestCase):
    def problems(self, facts, deployment):
        plan = pb.standin_plan()
        deployment = {"revision": "r", "nano_sha256": "n", "power_mode": "25W", "port": 1, "connect_allowance_ms": 1,
                      "manifest_sha256": "m", "pins": {}, "dataset": {"observations": [{"id": 1}, {"id": 2}, {"id": 3}]},
                      **deployment}
        found = pb.evaluate_board_preflight({"pi_config_sha256": "a", "jetson_config_sha256": "a", "pi_policy_sha256": "b",
                                             "jetson_policy_sha256": "b", **facts}, deployment, plan, [], None, False)
        return [p for p in found if "ssh" in p or "hostname" in p]

    def test_an_alias_that_does_not_answer_hostname_fails_the_preflight(self):
        found = self.problems({"pi_hostname": "pi-host", "jetson_hostname": None, "jetson_ssh_target": "fm-jetson"}, {})
        self.assertEqual(len(found), 1)
        self.assertIn("fm-jetson", found[0])
        self.assertEqual(self.problems({"pi_hostname": "a", "jetson_hostname": "b"}, {}), [])

    def test_the_ssh_config_baseline_is_enforced_only_when_recorded(self):
        facts = {"pi_hostname": "a", "jetson_hostname": "b", "ssh_config_sha256": "x" * 64}
        self.assertEqual(self.problems(facts, {}), [])
        self.assertEqual(self.problems(facts, {"ssh_config_sha256": "x" * 64}), [])
        self.assertTrue(self.problems(facts, {"ssh_config_sha256": "y" * 64}))


if __name__ == "__main__":
    unittest.main()
