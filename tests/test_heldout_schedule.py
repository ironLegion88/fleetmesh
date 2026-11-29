import hashlib
import json
from types import SimpleNamespace
import unittest

from fleetmesh import policy_boards as pb
from fleetmesh.acceptance import schedule_bytes
from test_policy_boards import board_like_plan

# Digests of the calibration schedules (requester and both foreground regimes) written by the code before the
# held-out work, for the observations below. The calibration behaviour must never change.
CALIBRATION_GOLDEN = {
    "requester": "b5f7df3d2578d88c60c2082e73ab67da95b44f7d7d00db9805053857eb44f66f",
    "foreground-steady": "272b14b9f23a9cfe05c778fae370abb60c31427e03e19ee080542576979d40fc",
    "foreground-variable": "b9bcc5db7f2e8adcd018cea5d0f688d94a4397b7f1f2c06af7d84af677eb4fbf",
}


def observations(ids):
    return [{"id": i, "sha256": hashlib.sha256(str(i).encode()).hexdigest()} for i in ids]


def digest(data):
    return hashlib.sha256(data).hexdigest()


class CalibrationScheduleUnchangedTests(unittest.TestCase):
    def test_calibration_schedule_digests_are_unchanged(self):
        env = SimpleNamespace(dataset={"observations": observations((1, 2, 3, 4, 5, 6)), "sha256": "d" * 64})
        found = {}
        for spec in pb.expand_plan(board_like_plan()):
            if spec["kind"] == "regression":
                continue
            arm = pb.build_arm(spec, board_like_plan(), spec["name"])
            found.setdefault("requester", set()).add(digest(schedule_bytes(env, arm["requester"]["offsets_ms"])))
            fg = arm["foreground"]
            meta = {k: fg[k] for k in ("regime", "period_ms", "jitter_ms", "seed")}
            found.setdefault(f"foreground-{fg['regime']}", set()).add(digest(schedule_bytes(env, fg["offsets_ms"], meta)))
        self.assertEqual({k: sorted(v) for k, v in found.items()}, {k: [v] for k, v in CALIBRATION_GOLDEN.items()})

    def test_the_default_still_uses_images_one_to_three_only(self):
        env = SimpleNamespace(dataset={"observations": observations((1, 2, 3, 9, 10)), "sha256": "d" * 64})
        jobs = json.loads(schedule_bytes(env, [0, 10, 20, 30, 40]))["jobs"]
        self.assertEqual([j["observation_id"] for j in jobs], [1, 2, 3, 1, 2])
        env = SimpleNamespace(dataset={"observations": observations((9, 10)), "sha256": "d" * 64})
        self.assertEqual([j["observation_id"] for j in json.loads(schedule_bytes(env, [0, 10, 20]))["jobs"]], [9, 10, 9])


class ExplicitSequenceTests(unittest.TestCase):
    def test_held_out_images_are_offered_in_the_given_order_with_the_held_out_digest(self):
        env = SimpleNamespace(dataset={"observations": observations((1, 2, 3)), "sha256": "c" * 64})
        held = {"observations": observations((159458, 229111, 397351)), "sha256": "h" * 64}
        data = json.loads(schedule_bytes(env, [0, 10, 250], observation_ids=[397351, 159458, 397351], dataset=held))
        self.assertEqual([j["observation_id"] for j in data["jobs"]], [397351, 159458, 397351])
        self.assertEqual(data["jobs"][0]["jpeg_sha256"], held["observations"][2]["sha256"])
        self.assertEqual(data["dataset_sha256"], "h" * 64)

    def test_an_unlisted_image_or_a_wrong_length_is_refused(self):
        env = SimpleNamespace(dataset={"observations": observations((1, 2, 3)), "sha256": "c" * 64})
        with self.assertRaises(ValueError):
            schedule_bytes(env, [0, 10], observation_ids=[1, 99])
        with self.assertRaises(ValueError):
            schedule_bytes(env, [0, 10], observation_ids=[1])

    def test_without_a_dataset_argument_the_environment_dataset_is_used(self):
        env = SimpleNamespace(dataset={"observations": observations((1, 2, 3, 7)), "sha256": "c" * 64})
        data = json.loads(schedule_bytes(env, [0, 10], observation_ids=[7, 7]))
        self.assertEqual([j["observation_id"] for j in data["jobs"]], [7, 7])


if __name__ == "__main__":
    unittest.main()
