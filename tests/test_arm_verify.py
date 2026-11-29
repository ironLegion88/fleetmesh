import json
from pathlib import Path
import tempfile
import unittest

from fleetmesh import arm_verify

DATASET, SCHEDULE, POLICY, RUNTIME, FG_SCHEDULE, FG_DATASET = ("d" * 64, "s" * 64, "p" * 64, "r" * 64, "f" * 64, "c" * 64)
IDS = [159458, 229111, 397351]
END = {"event_type": "run_end", "outcome": "completed"}


def rows(path, items):
    path.write_text("".join(json.dumps(e) + "\n" for e in items))


def read(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def run_start(node, **fields):
    return {"event_type": "run_start", "node": node, "fault_plan_sha256": None, "policy_config_sha256": POLICY,
            "config_sha256": RUNTIME, **fields}


def make_arm(tmp, *, ids=IDS, control=False):
    """A clean attempt directory: manifest, Pi, Jetson and foreground traces (all digests consistent)."""
    d = Path(tmp)
    manifest = {"arm": "a", "policy_config_sha256": POLICY,
                "foreground": {"schedule_sha256": FG_SCHEDULE, "dataset_sha256": FG_DATASET, "offsets_sha256": "o" * 64}}
    if not control:
        manifest["requester"] = {"dataset_sha256": DATASET, "schedule_sha256": SCHEDULE, "sequence_sha256": "q" * 64,
                                 "offered": [{"index": i, "observation_id": x, "jpeg_sha256": f"j{x}"} for i, x in enumerate(IDS)]}
        rows(d / "pi.jsonl", [run_start("pi", dataset_manifest_sha256=DATASET, schedule_sha256=SCHEDULE)]
             + [{"event_type": "offer", "schedule_index": i, "observation_id": x, "jpeg_sha256": f"j{x}"}
                for i, x in enumerate(ids)] + [END])
    (d / "arm-manifest.json").write_text(json.dumps(manifest))
    rows(d / "jetson.jsonl", [run_start("jetson"), END])
    rows(d / "foreground.jsonl", [run_start("foreground", schedule_sha256=FG_SCHEDULE, dataset_manifest_sha256=FG_DATASET,
                                            limits={"fault_injection_allowed": 0}), END])
    return d


EXPECTED = {"policy_config_sha256": POLICY, "runtime_config_sha256": RUNTIME, "requester_schedule_sha256": SCHEDULE}


class VerifyArmTests(unittest.TestCase):
    def test_a_clean_attempt_has_no_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_arm(tmp)
            result = arm_verify.verify_arm(tmp, EXPECTED)
            self.assertEqual(result, {"mismatches": [], "disruptions": [], "findings": []})
            self.assertIsNone(arm_verify.reason(result))

    def test_the_pi_offer_sequence_must_equal_the_planned_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_arm(tmp, ids=[159458, 397351, 229111])
            result = arm_verify.verify_arm(tmp, EXPECTED)
            self.assertTrue(any("offer observation IDs" in m for m in result["mismatches"]))
            self.assertIn("provenance mismatch", arm_verify.reason(result))

    def test_a_short_offer_sequence_is_a_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_arm(tmp, ids=IDS[:2])
            self.assertTrue(arm_verify.verify_arm(tmp, EXPECTED)["mismatches"])

    def test_dataset_and_schedule_digests_must_match_the_manifest_and_the_expected_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = make_arm(tmp)
            pi = read(d / "pi.jsonl")
            pi[0]["dataset_manifest_sha256"] = "x" * 64
            pi[0]["schedule_sha256"] = "y" * 64
            rows(d / "pi.jsonl", pi)
            found = arm_verify.verify_arm(tmp, EXPECTED)["mismatches"]
            self.assertEqual(sum("dataset" in m for m in found), 2)
            self.assertEqual(sum("schedule" in m for m in found), 2)

    def test_expected_digests_are_enforced(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_arm(tmp)
            for key in ("policy_config_sha256", "runtime_config_sha256", "requester_schedule_sha256", "offers_sha256",
                        "foreground_offsets_sha256", "foreground_schedule_sha256", "dataset_sha256"):
                self.assertTrue(arm_verify.verify_arm(tmp, {key: "wrong"})["mismatches"], key)

    def test_fault_injection_must_be_inert_unless_allowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = make_arm(tmp)
            jet = read(d / "jetson.jsonl")
            jet[0]["fault_plan_sha256"] = "z" * 64
            rows(d / "jetson.jsonl", jet)
            self.assertTrue(any("fault plan" in m for m in arm_verify.verify_arm(tmp, EXPECTED)["mismatches"]))
            self.assertEqual(arm_verify.verify_arm(tmp, EXPECTED, fault_allowed=True)["mismatches"], [])
            fg = read(d / "foreground.jsonl")
            fg[0]["limits"]["fault_injection_allowed"] = 1
            rows(d / "foreground.jsonl", fg)
            self.assertTrue(any("foreground" in m and "fault" in m
                                for m in arm_verify.verify_arm(tmp, EXPECTED)["mismatches"]))

    def test_run_end_outcome_disrupts(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = make_arm(tmp)
            jet = read(d / "jetson.jsonl")
            jet[-1] = {"event_type": "run_end", "outcome": "disrupted", "reason": "DRAIN_TIMEOUT"}
            rows(d / "jetson.jsonl", jet)
            result = arm_verify.verify_arm(tmp, EXPECTED)
            self.assertTrue(any("DRAIN_TIMEOUT" in x for x in result["disruptions"]))
            self.assertTrue(arm_verify.reason(result).startswith("disrupted"))

    def test_boot_id_and_power_mode_changes_disrupt(self):
        with tempfile.TemporaryDirectory() as tmp:
            make_arm(tmp)
            before = {"pi_boot_id": "a", "jetson_boot_id": "b", "power_mode": "25W"}
            run = lambda after: arm_verify.verify_arm(tmp, EXPECTED, state_before=before, state_after=after)["disruptions"]
            self.assertEqual(run(dict(before)), [])
            self.assertEqual(len(run({**before, "power_mode": "MAXN"})), 1)
            self.assertTrue(run({**before, "pi_boot_id": "other"}))
            self.assertTrue(run({**before, "jetson_boot_id": "other"}))

    def test_a_control_with_borrowed_activity_disrupts(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = make_arm(tmp, control=True)
            self.assertEqual(arm_verify.verify_arm(tmp, EXPECTED, control=True)["disruptions"], [])
            jet = read(d / "jetson.jsonl")
            rows(d / "jetson.jsonl", jet[:-1] + [{"event_type": "admission", "action": "accept"}, END])
            self.assertTrue(any("borrowed" in x for x in arm_verify.verify_arm(tmp, EXPECTED, control=True)["disruptions"]))

    def test_a_checker_failure_is_a_correctness_finding_with_rule_and_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = make_arm(tmp)
            (d / "check.json").write_text(json.dumps({"pass": False, "violations": [
                {"rule": "join", "message": "request ab12 attempt 2: helper reply with no Pi attempt"}],
                "policy_violations": [{"rule": "fastest", "message": "request cd34: chose local"}],
                "expectations": [{"ok": False, "name": "unobserved_send", "want": 0, "got": 1}]}))
            result = arm_verify.verify_arm(tmp, EXPECTED)
            self.assertEqual([f["rule"] for f in result["findings"]], ["join", "fastest", "expectation"])
            text = arm_verify.reason(result)
            self.assertIn("correctness finding", text)
            self.assertIn("join: request ab12 attempt 2", text)

    def test_exclusion_never_depends_on_performance_metrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = make_arm(tmp)
            (d / "summary.json").write_text(json.dumps({"requester": {"timely_valid_rate": 0.0, "success_latency_ns": {"p99": 9e12}},
                                                        "foreground": {"miss_rate": 1.0}}))
            self.assertIsNone(arm_verify.reason(arm_verify.verify_arm(tmp, EXPECTED)))


if __name__ == "__main__":
    unittest.main()
