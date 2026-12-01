import unittest

from fleetmesh import evaluation as ev


class DraftManifestTests(unittest.TestCase):
    def test_pending_seed_and_blocks_stay_pending_markers(self):
        manifest = ev.build_manifest({"seed": "pending", "blocks": "pending"})
        self.assertEqual((manifest["status"], manifest["seed"], manifest["blocks"]), ("draft", "pending", "pending"))
        self.assertEqual([a["policy"] for a in manifest["arms"] if a["kind"] == "policy"],
                         ["B0", "B1", "B2", "B3", "B4", "B5"])           # canonical placeholder order, one template block
        self.assertEqual(len(manifest["arms"]), 12)
        self.assertIn("placeholder", manifest["order"])
        self.assertEqual(manifest["digests"]["schedule_sha256"], "pending")


ARMS = ("B0", "B1", "B2", "B3-A100", "B3-A200", "B3-A400", "B4", "B4-onnx", "B5")
FROZEN_ORDER = {1: "B1 B3-A100 B3-A200 B4-onnx B3-A400 B4 B5 B0 B2", 2: "B5 B2 B3-A100 B4 B4-onnx B1 B3-A400 B0 B3-A200",
                3: "B4-onnx B2 B3-A100 B0 B3-A400 B5 B4 B1 B3-A200"}      # the frozen design's run-order.json, freeze doc section 6


def complete_design(**extra):
    design = {"status": "approved", "seed": 20261130, "blocks": 3, "arm_list": list(ARMS)}
    design.update({name: "x" for name in ("runtime_config_sha256", "policy_config_sha256", "dataset_sha256",
                                          "schedule_sha256", "model_manifest_sha256", "link_condition", "held_out_split",
                                          "approved_settings", "foreground_schedule", "repeats_per_policy",
                                          "uncertainty_rule", "disrupted_run_rule", "miss_budget")})
    design.update(extra)
    return design


class ArmListManifestTests(unittest.TestCase):
    def test_the_nine_arm_order_reproduces_the_frozen_run_order(self):
        manifest = ev.build_manifest(complete_design())
        for block, want in FROZEN_ORDER.items():
            rows = [a for a in manifest["arms"] if a["block"] == block]
            self.assertEqual(" ".join(a["pair"].split("-", 1)[1] for a in rows if a["kind"] == "policy"), want)
            first = "control" if block % 2 == 1 else "policy"
            self.assertTrue(all(rows[i]["kind"] == first for i in range(0, 18, 2)))        # control first in blocks 1 and 3
        self.assertEqual(len(manifest["arms"]), 54)

    def test_an_explicit_arm_argument_overrides_the_design(self):
        manifest = ev.build_manifest(complete_design(), arms=("B0", "B1"))
        self.assertEqual(len(manifest["arms"]), 12)

    def test_approved_only_when_nothing_is_pending(self):
        self.assertEqual(ev.build_manifest(complete_design())["status"], "approved")
        self.assertEqual(ev.build_manifest(complete_design(status="draft"))["status"], "draft")
        self.assertEqual(ev.build_manifest(complete_design(dataset_sha256="pending: held-out dataset digest"))["status"], "draft")
        self.assertEqual(ev.build_manifest(complete_design(seed="pending"))["status"], "draft")
        incomplete = complete_design()
        del incomplete["miss_budget"]
        self.assertEqual(ev.build_manifest(incomplete)["status"], "draft")

    def test_the_default_still_uses_the_six_policies(self):
        design = complete_design()
        del design["arm_list"]
        manifest = ev.build_manifest(design)
        self.assertEqual(sorted(a["policy"] for a in manifest["arms"] if a["kind"] == "policy" and a["block"] == 1),
                         ["B0", "B1", "B2", "B3", "B4", "B5"])


if __name__ == "__main__":
    unittest.main()
