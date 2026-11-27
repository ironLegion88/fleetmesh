import unittest

from google.protobuf import any_pb2
from google.rpc import status_pb2
import grpc

from fleetmesh import inference_pb2 as wire
from fleetmesh.wire_status import (AttemptOutcome, DETAILS_KEY, abort_with, classify_rpc_error, pack_status,
                                   status_for)


def make_identity(attempt=1):
    return wire.AttemptIdentity(run_id=b"\x01" * 16, request_id=b"\x02" * 16, attempt_number=attempt,
                                observation_id=7, jpeg_sha256=b"\x03" * 32, model_manifest_sha256=b"\x04" * 32)


class FakeError(grpc.RpcError):
    def __init__(self, code, details=None):
        self._code, self._details = code, details

    def code(self):
        return self._code

    def trailing_metadata(self):
        return () if self._details is None else ((DETAILS_KEY, self._details),)


class FakeContext:
    def abort_with_status(self, status):
        self.status = status
        raise RuntimeError("aborted")


def error_for(reason, identity=None, code=None):
    status = pack_status(reason, identity)
    if code is not None:
        status.code = code.value[0]
    return FakeError(code or status_for(reason), status.SerializeToString())


class StatusMappingTests(unittest.TestCase):
    def test_every_reason_maps_to_exactly_one_code(self):
        names = [name for name in wire.FailureReason.keys() if name != "FAILURE_REASON_UNSPECIFIED"]
        self.assertEqual(len(names), 17)
        for name in names:
            self.assertIsInstance(status_for(name), grpc.StatusCode, name)
            self.assertEqual(status_for(wire.FailureReason.Value(name)), status_for(name))
        self.assertEqual(status_for("REQUEST_EXPIRED"), grpc.StatusCode.DEADLINE_EXCEEDED)
        self.assertEqual(status_for("QUEUE_LIMIT"), grpc.StatusCode.RESOURCE_EXHAUSTED)
        self.assertNotIn(grpc.StatusCode.UNAVAILABLE, {status_for(name) for name in names})

    def test_unspecified_and_unknown_are_rejected(self):
        for bad in ("FAILURE_REASON_UNSPECIFIED", 0, 99, "NOPE"):
            with self.assertRaises(ValueError):
                status_for(bad)

    def test_pack_unpack_round_trip(self):
        identity = make_identity()
        status = pack_status("DEDUP_LIMIT", identity)
        restored = status_pb2.Status.FromString(status.SerializeToString())
        self.assertEqual(restored.code, grpc.StatusCode.RESOURCE_EXHAUSTED.value[0])
        self.assertEqual(restored.message, "DEDUP_LIMIT")
        self.assertEqual(len(restored.details), 1)
        detail = wire.InferenceFailure()
        self.assertTrue(restored.details[0].Unpack(detail))
        self.assertEqual(detail.reason, wire.DEDUP_LIMIT)
        self.assertEqual(detail.identity, identity)

    def test_identity_included_only_when_valid(self):
        broken = make_identity()
        broken.run_id = b"\x00" * 16
        detail = wire.InferenceFailure()
        pack_status("MALFORMED_REQUEST", broken).details[0].Unpack(detail)
        self.assertFalse(detail.HasField("identity"))
        pack_status("MALFORMED_REQUEST").details[0].Unpack(detail)
        self.assertFalse(detail.HasField("identity"))

    def test_abort_with_uses_context(self):
        context = FakeContext()
        with self.assertRaises(RuntimeError):
            abort_with(context, "REQUEST_EXPIRED", make_identity())


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        self.identity = make_identity(2)

    def classify(self, error):
        return classify_rpc_error(error, self.identity)

    def test_ok(self):
        self.assertEqual(AttemptOutcome.ok(), AttemptOutcome("OK", "ok", None, ()))

    def test_application_with_and_without_identity(self):
        for identity in (None, self.identity):
            outcome = self.classify(error_for("QUEUE_LIMIT", identity))
            self.assertEqual(outcome, AttemptOutcome("RESOURCE_EXHAUSTED", "application", "QUEUE_LIMIT", ()))

    def test_library_without_details_including_permission_denied(self):
        for code in (grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.PERMISSION_DENIED,
                     grpc.StatusCode.DEADLINE_EXCEEDED):
            outcome = self.classify(FakeError(code))
            self.assertEqual(outcome, AttemptOutcome(code.name, "library", None, ()))

    def test_code_mismatch(self):
        outcome = self.classify(error_for("QUEUE_LIMIT", None, code=grpc.StatusCode.UNAVAILABLE))
        self.assertEqual(outcome.status, "UNAVAILABLE")
        self.assertEqual((outcome.status_source, outcome.failure_reason, outcome.detail_flags),
                         ("application_invalid", "QUEUE_LIMIT", ("code_mismatch",)))

    def test_identity_mismatch(self):
        outcome = self.classify(error_for("REQUEST_EXPIRED", make_identity(1)))
        self.assertEqual((outcome.status_source, outcome.detail_flags),
                         ("application_invalid", ("identity_mismatch",)))
        self.assertEqual(outcome.failure_reason, "REQUEST_EXPIRED")

    def test_unknown_reason(self):
        for number in (0, 99):
            detail = wire.InferenceFailure(reason=number)
            status = status_pb2.Status(code=grpc.StatusCode.INTERNAL.value[0])
            status.details.add().Pack(detail)
            outcome = self.classify(FakeError(grpc.StatusCode.INTERNAL, status.SerializeToString()))
            self.assertEqual((outcome.status_source, outcome.detail_flags),
                             ("application_invalid", ("unknown_reason",)), number)

    def test_missing_reason_field(self):
        status = status_pb2.Status(code=grpc.StatusCode.INTERNAL.value[0])
        status.details.add().Pack(wire.InferenceFailure())
        outcome = self.classify(FakeError(grpc.StatusCode.INTERNAL, status.SerializeToString()))
        self.assertEqual(outcome.detail_flags, ("unknown_reason",))

    def test_extra_details_variants(self):
        base = pack_status("WORK_EXECUTION_FAILED")
        more = status_pb2.Status.FromString(base.SerializeToString())
        more.details.add().Pack(wire.InferenceFailure(reason=wire.QUEUE_LIMIT))
        outcome = self.classify(FakeError(grpc.StatusCode.INTERNAL, more.SerializeToString()))
        self.assertEqual((outcome.status_source, outcome.detail_flags, outcome.failure_reason),
                         ("application_invalid", ("extra_details",), "WORK_EXECUTION_FAILED"))
        other = status_pb2.Status(code=grpc.StatusCode.INTERNAL.value[0])
        other.details.add().Pack(wire.InferResponse())
        outcome = self.classify(FakeError(grpc.StatusCode.INTERNAL, other.SerializeToString()))
        self.assertIn("extra_details", outcome.detail_flags)
        garbage = status_pb2.Status(code=1)
        garbage.details.append(any_pb2.Any(type_url="x", value=b"\xff\xff"))
        outcome = self.classify(FakeError(grpc.StatusCode.INTERNAL, garbage.SerializeToString()))
        self.assertEqual(outcome.status_source, "application_invalid")
        outcome = self.classify(FakeError(grpc.StatusCode.INTERNAL, b"\xff\xff\xff"))
        self.assertEqual((outcome.status_source, outcome.detail_flags), ("application_invalid", ("extra_details",)))


if __name__ == "__main__":
    unittest.main()
