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


if __name__ == "__main__":
    unittest.main()
