import unittest

from fleetmesh import policy_scenarios as ps
from fleetmesh.policy_config import load_policy_config

POLICIES = {"B0", "B1", "B2", "B3", "B4", "B5", "seq-nano", "par-nano"}


class CatalogTests(unittest.TestCase):
    def test_catalog_shapes_and_unique_ids(self):
        scenarios = ps.build_scenarios(4)
        ids = [s["id"] for s in scenarios]
        self.assertEqual(len(ids), len(set(ids)))
        for name in ("P0", "P1", "P2a", "P2b", "P3", "P4", "P4s", "P4d", "P5a", "P5b", "VS", "VP1", "VP2", "VP3"):
            self.assertIn(name, ids)
        for s in scenarios:
            self.assertIn(s["policy"], POLICIES, s["id"])
            self.assertIn(s["guard"], ("common", "fixed-allowance", "foreground"))
            offsets = s["requester"]["offsets_ms"]
            self.assertEqual(offsets, sorted(set(offsets)))
            self.assertTrue(s["expect"].get("require") or s["id"] == "P0", s["id"])
            fg = s["foreground"]
            self.assertTrue(fg is None or "script" in fg or fg["jobs"] > 0)
        by = {s["id"]: s for s in scenarios}
        self.assertEqual(by["P3"]["guard"], "fixed-allowance")
        self.assertEqual(by["P4"]["guard"], "foreground")
        # the bursty schedule offers 8 requests per second
        self.assertEqual(len(ps.burst_offsets(3)), 24)
        # the fixture policy profile loads and meets the plan's idle-admission and staleness checks
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "policy.json"
            path.write_text(json.dumps(ps.FIXTURE_POLICY))
            config = load_policy_config(path)
        b4 = config.b4
        self.assertLess(b4.service_estimate_ns + b4.margin_ns + b4.foreground_service_estimate_ns,
                        config.foreground.deadline_ns)
        for period in (ps.LIGHT_FG, ps.HEAVY_FG):
            self.assertLessEqual(b4.stale_ns, period * 1_000_000)
        self.assertEqual(ps.FIXTURE_RUNTIME["requester"]["deadline_ms"], 400)

    def test_sweep_points_get_distinct_configs_and_controls(self):
        points = ps.sweep_points()
        self.assertEqual([p["point"] for p in points], ["A0", "A100", "A200", "A400", "REF"])
        seen = set()
        for point in points:
            treatment, control = ps.sweep_arms(point, 6)
            self.assertIsNotNone(treatment["policy"])
            self.assertIsNone(control["policy"])                          # helper-only: no requester process
            self.assertEqual(treatment["guard"], control["guard"])        # arms differ only by the requester
            self.assertEqual(treatment["policy_config"], control["policy_config"])
            self.assertEqual(treatment["foreground"], control["foreground"])
            seen.add((treatment["guard"], str(treatment["policy_config"])))
        self.assertEqual(len(seen), 5)
        reference = ps.sweep_arms(points[-1], 6)[0]
        self.assertEqual(reference["guard"], "common")
        self.assertEqual(reference["expect"]["guard_pairing_override"], "common")
        self.assertEqual(ps.sweep_arms(points[0], 6)[0]["policy_config"], {"b3": {"allowance_ms": 0}})
        pairs = ps.guard_check_arms(6)
        self.assertEqual([p[0] for p in pairs], ["B4", "B0"])
        for _, treatment, control in pairs:
            self.assertIsNone(control["policy"])


if __name__ == "__main__":
    unittest.main()
