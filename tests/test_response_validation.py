"""F20: every way a response can be bad at the Pi, one negative case each (layer W)."""

import unittest

from fleetmesh import inference_pb2 as wire
from fleetmesh.rpc import DETECTION_FIELDS, validate_response

IDENTITY = wire.AttemptIdentity(run_id=b"\x01" * 16, request_id=b"\x02" * 16, attempt_number=1, observation_id=7,
                                jpeg_sha256=b"\x03" * 32, model_manifest_sha256=b"\x04" * 32)
GOOD = dict(class_id=3, confidence=0.5, xmin=0.1, ymin=0.2, xmax=0.4, ymax=0.6)


def response(**detection):
    message = wire.InferResponse(identity=IDENTITY, disposition=wire.EXECUTED, origin_attempt_number=1)
    message.detections.add(**{**GOOD, **detection})
    return message


class ValidResponseTests(unittest.TestCase):
    def test_valid_response_returns_plain_dicts(self):
        checked = validate_response(response(), IDENTITY, 80, 5)
        self.assertEqual(len(checked), 1)
        self.assertEqual(set(checked[0]), set(DETECTION_FIELDS))
        self.assertEqual(checked[0]["class_id"], 3)
        for disposition in (wire.EXECUTED, wire.ATTACHED, wire.REPLAYED):
            for origin in (1, 2):
                message = response()
                message.disposition, message.origin_attempt_number = disposition, origin
                validate_response(message, IDENTITY, 80, 5)

    def test_boundary_values_are_accepted(self):
        validate_response(response(class_id=79, confidence=0.0, xmin=0.0, ymin=0.0, xmax=1.0, ymax=1.0), IDENTITY, 80)
        validate_response(response(confidence=1.0), IDENTITY, 80)


class BadResponseTests(unittest.TestCase):
    def bad(self, message, identity=IDENTITY, max_detections=None, class_count=80):
        with self.assertRaises(ValueError):
            validate_response(message, identity, class_count, max_detections)

    def test_identity_missing_or_mismatched_in_any_field(self):
        message = wire.InferResponse(disposition=wire.EXECUTED, origin_attempt_number=1)
        self.bad(message)
        for name, value in (("run_id", b"\x09" * 16), ("request_id", b"\x09" * 16), ("attempt_number", 2),
                            ("observation_id", 8), ("jpeg_sha256", b"\x09" * 32),
                            ("model_manifest_sha256", b"\x09" * 32)):
            other = wire.AttemptIdentity.FromString(IDENTITY.SerializeToString())
            setattr(other, name, value)
            self.bad(response(), identity=other)

    def test_disposition_missing_or_unrecognized(self):
        message = response()
        message.ClearField("disposition")
        self.bad(message)
        message.disposition = wire.WORK_DISPOSITION_UNSPECIFIED
        self.bad(message)
        message.disposition = 99
        self.bad(message)

    def test_origin_attempt_missing_or_outside_one_and_two(self):
        message = response()
        message.ClearField("origin_attempt_number")
        self.bad(message)
        for origin in (0, 3, 255):
            message.origin_attempt_number = origin
            self.bad(message)

    def test_every_detection_field_is_required(self):
        for name in DETECTION_FIELDS:
            message = response()
            message.detections[0].ClearField(name)
            self.bad(message)

    def test_detection_ranges(self):
        for bad in (dict(class_id=80), dict(confidence=-0.01), dict(confidence=1.01), dict(xmin=-0.1),
                    dict(xmax=1.01), dict(ymin=-0.1), dict(ymax=1.01), dict(xmin=0.4), dict(xmin=0.5),
                    dict(ymin=0.6), dict(ymin=0.7), dict(confidence=float("nan"))):
            self.bad(response(**bad))

    def test_detection_count_above_the_maximum(self):
        message = response()
        message.detections.add(**GOOD)
        self.assertEqual(len(validate_response(message, IDENTITY, 80, 2)), 2)
        self.bad(message, max_detections=1)
        self.assertEqual(len(validate_response(message, IDENTITY, 80)), 2)


if __name__ == "__main__":
    unittest.main()
