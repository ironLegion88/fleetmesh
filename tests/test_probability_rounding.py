import unittest

import numpy as np

from fleetmesh.artifacts import MANIFESTS, load_manifest
from fleetmesh.detector import Detection, Detector


class ProbabilityRoundingTests(unittest.TestCase):
    def setUp(self):
        self.detector = Detector.__new__(Detector)
        self.detector.model, _ = load_manifest(MANIFESTS / "yolox-tiny.json")
        self.detector.grid = np.zeros((1, 2), dtype=np.float32)
        self.detector.strides = np.full((1, 1), 8, dtype=np.float32)
        self.epsilon = np.finfo(np.float32).eps

    def output(self, objectness=1, classes=(1, 0, 0)):
        return np.array([[2, 2, 0, 0, objectness, *classes]], dtype=np.float32)

    def detections(self, output):
        return self.detector._detections(output, 1, 32, 32)

    def test_both_manifests_pin_one_float32_epsilon(self):
        for model in ("tiny", "nano"):
            with self.subTest(model=model):
                manifest, _ = load_manifest(MANIFESTS / f"yolox-{model}.json")
                self.assertEqual(manifest["output"]["probability_rounding_tolerance"], self.epsilon)

    def test_inclusive_bounds_clip_before_ranking_and_multiplication(self):
        upper = 1 + self.epsilon
        output = self.output(upper, (1, upper, -self.epsilon))
        original = output.copy()
        expected = Detection(0, 1, 0.375, 0.375, 0.625, 0.625)
        self.assertEqual(self.detections(output), [expected])
        np.testing.assert_array_equal(output, original)

    def test_negative_roundoff_allows_empty_result(self):
        self.assertEqual(self.detections(self.output(-2**-24, (1, -2**-24, 0))), [])
        self.assertEqual(self.detections(self.output(1, (0.1, 0, 0))), [])

    def test_rejects_outside_tolerance(self):
        lower = np.nextafter(-self.epsilon, np.float32(-np.inf))
        upper = np.nextafter(1 + self.epsilon, np.float32(np.inf))
        for score in (lower, upper):
            with self.subTest(score=score):
                with self.assertRaisesRegex(RuntimeError, "outside the pinned probability range"):
                    self.detections(self.output(classes=(1, score, 0)))

    def test_rejects_non_finite_geometry_and_probabilities(self):
        for column, value in ((0, np.nan), (4, np.inf), (6, -np.inf)):
            with self.subTest(column=column, value=value):
                output = self.output()
                output[0, column] = value
                with self.assertRaisesRegex(RuntimeError, "non-finite YOLOX output"):
                    self.detections(output)
