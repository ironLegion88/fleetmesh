"""Layer L (in-process): real gRPC over loopback against the fake detector. Boundaries are layer W."""

from io import BytesIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid

import grpc
from PIL import Image

from fleetmesh import inference_pb2 as wire
from fleetmesh import inference_pb2_grpc as binding
from fleetmesh.fake_detector import MANIFEST_DIGEST, FakeDetector
from fleetmesh.faults import FaultInjector, parse_plan
from fleetmesh.guards import FixedAllowanceGuard, ForegroundGuard, ForegroundStateReceiver
from fleetmesh.helper_admission import RunGate
from fleetmesh.rpc import call_attempt, new_identity, open_channel, serve, unary_inference, validate_response
from fleetmesh.runtime_config import HelperConfig, SharedConfig
from fleetmesh.wire_status import classify_rpc_error

RUN = uuid.UUID(bytes=b"\x01" * 16)
PI = "127.0.0.1"
S = 1_000_000_000


def jpeg(n, size=(16, 16)):
    buffer = BytesIO()
    Image.new("RGB", size, (n % 256, (n * 7) % 256, (n * 13) % 256)).save(buffer, "JPEG")
    return buffer.getvalue()


def free_port():
    with socket.socket() as sock:
        sock.bind((PI, 0))
        return sock.getsockname()[1]


def helper_config(**overrides):
    values = dict(workers=1, intra_op_threads=1, ingress_limit=8, waiter_limit=2, dedup_max_keys=64,
                  cache_max_entries=8, max_pending=4, ingress_headroom=2, max_detections=100, max_rpc_remaining_ns=60 * S,
                  cache_max_bytes=100_000, provider=("FakeProvider",))
    values.update(overrides)
    return HelperConfig(**values)


class Rig:
    def __init__(self, test, *, service_ms=0, shared=None, pi_ip=PI, plan=None, guard=None, receiver=None,
                 **overrides):
        self.events, self.lock = [], threading.Lock()
        self.detector = FakeDetector(service_ms=service_ms)
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        self.shared = shared or SharedConfig(max_jpeg_bytes=100_000, max_pixels=10_000)
        self.port = free_port()
        self.gate = RunGate(RUN.bytes, Path(self.tmp.name) / "closed.txt")
        faults = FaultInjector(parse_plan(json.dumps(plan).encode(), allow=True), "helper", self.emit) if plan else None
        self.server = serve(self.detector, PI, self.port, pi_ip, helper_config(**overrides), self.shared, self.gate,
                            self.emit, faults, guard=guard, receiver=receiver)
        self.channel = open_channel(PI, self.port, self.shared.max_jpeg_bytes)
        test.addCleanup(self.close)

    def emit(self, event_type, **fields):
        with self.lock:
            self.events.append((event_type, fields))

    def close(self):
        self.channel.close()
        self.server.stop(0).wait()

    def events_of(self, name, **match):
        with self.lock:
            return [f for e, f in self.events if e == name and all(f.get(k) == v for k, v in match.items())]

    def identity(self, n, attempt=1, data=None, obs=None, digest=MANIFEST_DIGEST, run=RUN):
        data = jpeg(n) if data is None else data
        return new_identity(run, n if obs is None else obs, data, digest, request_id=uuid.UUID(int=n),
                            attempt_number=attempt), data

    def call(self, n, attempt=1, timeout=5 * S, validity=None, **kw):
        identity, data = self.identity(n, attempt, **kw)
        return call_attempt(self.channel, data, identity, timeout_ns=timeout,
                            remaining_validity_ns=timeout if validity is None else validity)


def threaded(fn, *args, **kw):
    box = {}
    thread = threading.Thread(target=lambda: box.update(result=fn(*args, **kw)))
    thread.start()
    return thread, box


class WireTests(unittest.TestCase):
    def assert_app(self, attempt, code, reason):
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source, attempt.outcome.failure_reason),
                         (code, "application", reason))

    def test_executed_then_replayed_with_one_dispatch(self):
        rig = Rig(self)
        first = rig.call(1)
        self.assertEqual(first.outcome.status, "OK")
        identity, _ = rig.identity(1)
        detections = validate_response(first.response, identity, 80, 100)
        self.assertEqual((first.response.disposition, first.response.origin_attempt_number),
                         (wire.EXECUTED, 1))
        second = rig.call(1, attempt=2)
        self.assertEqual((second.response.disposition, second.response.origin_attempt_number,
                          second.response.identity.attempt_number), (wire.REPLAYED, 1, 2))
        self.assertEqual(validate_response(second.response, rig.identity(1, 2)[0], 80), detections)
        self.assertEqual(rig.detector.calls, 1)
        self.assertEqual(len(rig.events_of("dispatch")), 1)
        self.assertEqual(rig.events_of("admission", action="replay")[0]["status"], "OK")

    def test_pre_admission_and_admission_reasons_with_codes_and_zero_dispatch(self):
        rig = Rig(self, shared=SharedConfig(max_jpeg_bytes=100_000, max_pixels=1000))
        bad_digest = rig.identity(1)[0]
        bad_digest.jpeg_sha256 = b"\x05" * 32
        cases = [
            (call_attempt(rig.channel, jpeg(1), bad_digest, timeout_ns=5 * S, remaining_validity_ns=5 * S),
             "INVALID_ARGUMENT", "DIGEST_MISMATCH"),
            (rig.call(2, data=b"not a jpeg"), "INVALID_ARGUMENT", "INVALID_IMAGE"),
            (rig.call(3, data=jpeg(3, (64, 64))), "INVALID_ARGUMENT", "INVALID_IMAGE"),
            (rig.call(4, data=b""), "INVALID_ARGUMENT", "INVALID_IMAGE"),
            (rig.call(5, digest=b"\x07" * 32), "FAILED_PRECONDITION", "MODEL_NOT_ALLOWED"),
            (rig.call(6, run=uuid.UUID(int=99)), "FAILED_PRECONDITION", "RUN_NOT_ACTIVE"),
            (rig.call(7, validity=1), "DEADLINE_EXCEEDED", "REQUEST_EXPIRED"),
        ]
        for attempt, code, reason in cases:
            self.assert_app(attempt, code, reason)
        self.assertEqual(rig.detector.calls, 0)
        self.assertEqual(rig.events_of("dispatch"), [])

    def test_malformed_attempt_number_and_zero_validity(self):
        rig = Rig(self)
        identity, data = rig.identity(1, attempt=3)
        self.assert_app(call_attempt(rig.channel, data, identity, timeout_ns=5 * S, remaining_validity_ns=S),
                        "INVALID_ARGUMENT", "MALFORMED_REQUEST")
        identity, data = rig.identity(2)
        self.assert_app(call_attempt(rig.channel, data, identity, timeout_ns=5 * S, remaining_validity_ns=0),
                        "INVALID_ARGUMENT", "MALFORMED_REQUEST")
        self.assertEqual(rig.detector.calls, 0)

    def test_identity_conflict_and_prior_work_closed(self):
        rig = Rig(self, cache_max_entries=1)
        self.assertEqual(rig.call(1).outcome.status, "OK")
        self.assert_app(rig.call(1, attempt=2, obs=500), "ALREADY_EXISTS", "IDENTITY_CONFLICT")
        self.assertEqual(rig.call(2).outcome.status, "OK")
        self.assert_app(rig.call(1, attempt=2), "FAILED_PRECONDITION", "PRIOR_WORK_CLOSED")
        self.assertEqual(rig.call(2, attempt=2).response.disposition, wire.REPLAYED)

    def test_capacity_reasons(self):
        rig = Rig(self, service_ms=300, max_pending=0)
        thread, box = threaded(rig.call, 1)
        time.sleep(0.1)
        self.assert_app(rig.call(2), "RESOURCE_EXHAUSTED", "WORKER_CAPACITY")
        thread.join()
        self.assertEqual(box["result"].outcome.status, "OK")
        rig = Rig(self, service_ms=300, max_pending=1)
        first, _ = threaded(rig.call, 1)
        time.sleep(0.1)
        second, _ = threaded(rig.call, 2)
        time.sleep(0.1)
        self.assert_app(rig.call(3), "RESOURCE_EXHAUSTED", "QUEUE_LIMIT")
        first.join()
        second.join()

    def test_waiter_limit_is_dedup_limit(self):
        rig = Rig(self, service_ms=300, waiter_limit=2)
        threads = [threaded(rig.call, 1, attempt=1)[0], threaded(rig.call, 1, attempt=2)[0]]
        time.sleep(0.1)
        self.assert_app(rig.call(1, attempt=2), "RESOURCE_EXHAUSTED", "DEDUP_LIMIT")
        for thread in threads:
            thread.join()
        self.assertEqual(rig.detector.calls, 1)

    def test_fail_execution_fault_is_work_execution_failed(self):
        rig = Rig(self, plan={"faults": [{"hook": "fail_execution", "select": {"observation_id": 4}}]})
        self.assert_app(rig.call(4), "INTERNAL", "WORK_EXECUTION_FAILED")
        self.assertEqual(rig.events_of("fault", hook="fail_execution")[0]["request_id"], uuid.UUID(int=4).hex)
        self.assertEqual(rig.call(5).outcome.status, "OK")
        self.assert_app(rig.call(4, attempt=2), "INTERNAL", "WORK_EXECUTION_FAILED")
        self.assertEqual(len(rig.events_of("dispatch")), 2)

    def test_corrupt_body_with_a_valid_header_dispatches_once_and_is_invalid_image(self):
        """Post-dispatch InvalidImage: the header passes before admission, the decode fails in the worker."""
        from fleetmesh.dedup_probe import build as probe_build
        from fleetmesh.detector import InvalidImage

        class Decoding(FakeDetector):
            def infer(self, data, max_pixels):
                if data.endswith(bytes([255, 217])) and bytes([0, 255]) * 16 in data:
                    raise InvalidImage("corrupt scan data")
                return super().infer(data, max_pixels)

        rig = Rig(self)
        rig.server.service.detector = Decoding()
        step = {"label": "c", "request": "c", "attempt": 1, "timeout_ms": 1000, "observation": 1,
                "mutate": "corrupt_body"}
        identity, corrupt, _ = probe_build(step, RUN.hex, jpeg(1), MANIFEST_DIGEST, 100_000)
        attempt = call_attempt(rig.channel, corrupt, identity, timeout_ns=5 * S, remaining_validity_ns=5 * S)
        self.assert_app(attempt, "INVALID_ARGUMENT", "INVALID_IMAGE")
        self.assertEqual(len(rig.events_of("dispatch")), 1)
        self.assertEqual(len(rig.events_of("admission", action="accept")), 1)
        self.assertEqual(rig.events_of("work_end")[0]["outcome"], "failed")
        self.assertEqual(rig.call(2).outcome.status, "OK")      # the helper stays healthy

    def test_oversized_probe_payload_reaches_the_helper_size_check(self):
        """One byte over max_jpeg_bytes passes the channel limit and gets the helper's typed refusal; the old
        padding exceeded the message limit and never reached the helper."""
        from fleetmesh.dedup_probe import build as probe_build
        rig = Rig(self)
        limit = rig.shared.max_jpeg_bytes
        step = {"label": "o", "request": "o", "attempt": 1, "timeout_ms": 1000, "observation": 1,
                "mutate": "oversized"}
        identity, big, _ = probe_build(step, RUN.hex, jpeg(1), MANIFEST_DIGEST, limit)
        self.assertEqual(len(big), limit + 1)
        attempt = call_attempt(rig.channel, big, identity, timeout_ns=5 * S, remaining_validity_ns=5 * S)
        self.assert_app(attempt, "INVALID_ARGUMENT", "INVALID_IMAGE")
        self.assertEqual(len(rig.events_of("dispatch")), 0)
        step["mutate"] = "oversized_library"
        identity, huge, _ = probe_build(step, RUN.hex, jpeg(1), MANIFEST_DIGEST, limit)
        attempt = call_attempt(rig.channel, huge, identity, timeout_ns=5 * S, remaining_validity_ns=5 * S)
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source), ("RESOURCE_EXHAUSTED", "library"))

    def test_a_second_helper_cannot_share_the_port(self):
        """SO_REUSEPORT is off: an orphaned helper makes the next bind fail instead of splitting the traffic."""
        rig = Rig(self)
        with self.assertRaises(Exception):
            other = serve(FakeDetector(), PI, rig.port, PI, helper_config(), rig.shared,
                          RunGate(uuid.UUID(int=77).bytes, Path(rig.tmp.name) / "other.txt"), lambda *a, **k: None)
            other.stop(0).wait()

    def test_expired_while_waiting_returns_request_expired(self):
        rig = Rig(self, service_ms=400)
        attempt = rig.call(1, timeout=5 * S, validity=100_000_000)
        self.assert_app(attempt, "DEADLINE_EXCEEDED", "REQUEST_EXPIRED")
        end = rig.events_of("waiter_end")[0]
        self.assertIn(end["outcome"], ("deadline", "expired"))

    def test_peer_refusal_is_permission_denied_without_detail(self):
        rig = Rig(self, pi_ip="127.0.0.2")
        attempt = rig.call(1)
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source), ("PERMISSION_DENIED", "library"))
        event = rig.events_of("admission", failure_reason="PEER_NOT_ALLOWED")[0]
        self.assertEqual((event["action"], event["status"]), ("refuse", "PERMISSION_DENIED"))
        self.assertEqual(rig.detector.calls, 0)

    def test_library_refusals_beyond_headroom_and_oversize(self):
        rig = Rig(self, service_ms=500, ingress_limit=2, ingress_headroom=1, waiter_limit=2)
        threads = [threaded(rig.call, n)[0] for n in (1, 2)]
        time.sleep(0.15)
        self.assert_app(rig.call(3), "RESOURCE_EXHAUSTED", "INGRESS_LIMIT")
        self.assertEqual(rig.events_of("admission", failure_reason="INGRESS_LIMIT")[0]["ingress_active"], 3)
        hold, _ = threaded(rig.call, 4)
        time.sleep(0.1)
        extra = rig.call(5)
        self.assertEqual(extra.outcome.status, "RESOURCE_EXHAUSTED")
        self.assertIn(extra.outcome.status_source, ("library", "application"))
        for thread in threads + [hold]:
            thread.join()
        # the second concurrent call brings ingress to exactly INGRESS_LIMIT and is still admitted
        self.assertEqual(sorted(e["ingress_active"] for e in rig.events_of("admission", action="accept")), [1, 2])
        big = rig.call(6, data=jpeg(6) + b"\0" * 200_000)
        self.assertEqual((big.outcome.status, big.outcome.status_source), ("RESOURCE_EXHAUSTED", "library"))

    def test_waiter_deadline_is_entry_plus_min_of_validity_and_timeout(self):
        rig = Rig(self)
        rig.call(1, timeout=5 * S, validity=2 * S)
        rig.call(2, timeout=1 * S, validity=4 * S)
        for n, validity_smaller in ((1, True), (2, False)):
            event = rig.events_of("admission", request_id=uuid.UUID(int=n).hex, action="accept")[0]
            window = min(event["rpc_remaining_ns"], event["remaining_validity_ns"])
            self.assertEqual(event["work_expiry_ns"] - event["entry_ns"], window)
            self.assertEqual(event["waiter_deadline_ns"], event["work_expiry_ns"])
            self.assertEqual(window == event["remaining_validity_ns"], validity_smaller)
            self.assertLessEqual(window, (2 if validity_smaller else 1) * S * 1.05)  # server-side deadline rounding
            self.assertGreater(event["jpeg_bytes"], 0)
            self.assertGreaterEqual(event["ingress_active"], 1)

    def test_client_cancel_then_attempt_two_attaches_with_one_dispatch(self):
        rig = Rig(self, service_ms=400)
        identity, data = rig.identity(1)
        stub = binding.InferenceServiceStub(rig.channel)
        pending = stub.Infer.future(wire.InferRequest(identity=identity, jpeg=data, remaining_validity_ns=5 * S),
                                    timeout=5)
        time.sleep(0.1)
        pending.cancel()
        time.sleep(0.05)
        second = rig.call(1, attempt=2)
        self.assertEqual(second.outcome.status, "OK")
        self.assertEqual((second.response.disposition, second.response.origin_attempt_number),
                         (wire.ATTACHED, 1))
        self.assertEqual(rig.detector.calls, 1)
        outcomes = {e["attempt_number"]: e["outcome"] for e in rig.events_of("waiter_end")}
        self.assertEqual(outcomes, {1: "cancelled", 2: "sent_ok"})

    def test_drain_finishes_running_work_then_refuses_with_run_not_active(self):
        rig = Rig(self, service_ms=300)
        thread, box = threaded(rig.call, 1)
        time.sleep(0.1)
        self.assertTrue(rig.server.drain(5))
        thread.join()
        self.assertEqual(box["result"].outcome.status, "OK")
        self.assert_app(rig.call(2), "FAILED_PRECONDITION", "RUN_NOT_ACTIVE")

    # Contract fixes from the P2 review ---------------------------------------------------------

    def ends(self, rig, **match):
        return rig.events_of("waiter_end", **match)

    def wait_for(self, predicate, seconds=3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if predicate():
                return True
            time.sleep(0.02)
        return False

    def test_a_call_without_a_deadline_or_beyond_the_ceiling_is_malformed(self):
        rig = Rig(self)                       # ceiling 60 s
        identity, data = rig.identity(1)
        stub = binding.InferenceServiceStub(rig.channel)
        request = wire.InferRequest(identity=identity, jpeg=data, remaining_validity_ns=5 * S)
        with self.assertRaises(grpc.RpcError) as caught:
            stub.Infer(request)               # no gRPC deadline: grpc reports a huge finite time remaining
        self.assertEqual(classify_rpc_error(caught.exception, identity).failure_reason, "MALFORMED_REQUEST")
        self.assert_app(rig.call(2, timeout=120 * S, validity=5 * S), "INVALID_ARGUMENT", "MALFORMED_REQUEST")
        self.assertEqual(rig.detector.calls, 0)
        self.assertEqual(rig.events_of("dispatch"), [])
        self.assertEqual(rig.call(3, timeout=50 * S, validity=5 * S).outcome.status, "OK")   # inside the ceiling

    def test_every_refusal_path_ends_with_exactly_one_waiter_end(self):
        rig = Rig(self, service_ms=300, ingress_limit=2, ingress_headroom=2, waiter_limit=2)
        stub = binding.InferenceServiceStub(rig.channel)
        identity, data = rig.identity(9)
        with self.assertRaises(grpc.RpcError):
            stub.Infer(wire.InferRequest(identity=identity, jpeg=data, remaining_validity_ns=S))   # no deadline
        self.assert_app(rig.call(1, data=b"not a jpeg"), "INVALID_ARGUMENT", "INVALID_IMAGE")         # pipeline
        self.assertEqual(rig.call(2).outcome.status, "OK")
        self.assert_app(rig.call(2, attempt=2, obs=500), "ALREADY_EXISTS", "IDENTITY_CONFLICT")       # coordinator
        threads = [threaded(rig.call, n)[0] for n in (3, 4)]
        time.sleep(0.1)
        self.assert_app(rig.call(5), "RESOURCE_EXHAUSTED", "INGRESS_LIMIT")                            # ingress
        for thread in threads:
            thread.join()
        self.assertEqual(rig.call(2, attempt=2).response.disposition, wire.REPLAYED)                   # replay
        admissions = rig.events_of("admission")
        ends = rig.events_of("waiter_end")
        self.assertEqual(len(admissions), len(ends))
        refused = {e["failure_reason"] for e in ends if e["outcome"] == "refused"}
        self.assertEqual(refused, {"MALFORMED_REQUEST", "INVALID_IMAGE", "IDENTITY_CONFLICT", "INGRESS_LIMIT"})
        for end in (e for e in ends if e["outcome"] == "refused"):
            self.assertIn("status", end)
            self.assertNotIn("response_proto_bytes", end)

    def test_peer_refusal_also_emits_its_waiter_end(self):
        rig = Rig(self, pi_ip="127.0.0.2")
        rig.call(1)
        end, = rig.events_of("waiter_end")
        self.assertEqual((end["outcome"], end["status"], end["failure_reason"]),
                         ("refused", "PERMISSION_DENIED", "PEER_NOT_ALLOWED"))

    def test_replay_waiter_end_uses_the_admission_time_and_carries_e(self):
        rig = Rig(self)
        rig.call(1)
        rig.call(1, attempt=2)
        replay_admission, = rig.events_of("admission", action="replay")
        end, = rig.events_of("waiter_end", disposition="REPLAYED")
        self.assertEqual(end["work_expiry_ns"], rig.events_of("admission", action="accept")[0]["work_expiry_ns"])
        self.assertGreaterEqual(end["send_check_ns"], replay_admission["entry_ns"])
        self.assertLess(end["send_check_ns"], end["work_expiry_ns"])
        self.assertEqual(end["waiter_deadline_ns"], replay_admission["waiter_deadline_ns"])

    def test_rpc_remaining_window_edges(self):
        from types import SimpleNamespace
        from fleetmesh.rpc import InferenceService
        service = InferenceService(FakeDetector(), PI, helper_config(), SharedConfig(100_000, 10_000), None,
                                   lambda *a, **k: None)
        remaining = lambda value: service._rpc_remaining_ns(SimpleNamespace(time_remaining=lambda: value))
        ceiling = 60 * S
        self.assertEqual(remaining(60.0), ceiling)                  # exactly the ceiling is usable
        self.assertIsNone(remaining(60.001))
        self.assertIsNone(remaining(9.2e18))                        # what grpc reports without a deadline
        self.assertIsNone(remaining(None))
        self.assertIsNone(remaining(float("inf")))
        self.assertEqual(remaining(-1.0), 0)                        # a passed deadline is expired, not absent
        self.assertEqual(remaining(0.0015), 1_500_000)

    def test_replay_waiter_end_does_not_reread_the_clock(self):
        from fleetmesh.helper_admission import Admission
        from fleetmesh.rpc import InferenceService
        events = []
        service = InferenceService(FakeDetector(), PI, helper_config(), SharedConfig(100_000, 10_000), None,
                                   lambda kind, **fields: events.append((kind, fields)), clock=lambda: 99)
        identity, _ = Rig.identity(None, 1)
        admission = Admission("replay", disposition="REPLAYED", origin=1, result=(), send_check_ns=5,
                              work_expiry_ns=9)
        service._send_replay(admission, identity, identity.request_id.hex(), 8)
        (kind, fields), = events
        self.assertEqual((kind, fields["send_check_ns"], fields["work_expiry_ns"], fields["waiter_deadline_ns"]),
                         ("waiter_end", 5, 9, 8))

    def test_pipeline_order_when_two_checks_fail_at_once(self):
        base = jpeg(1)
        rig = Rig(self, shared=SharedConfig(max_jpeg_bytes=len(base) + 100, max_pixels=10_000))
        oversize = base + b"\0" * 101
        tampered = base[:-1] + b"X"           # a payload that no longer matches the identity's digest

        def wrong_digest(n, data):
            identity, _ = rig.identity(n, data=data)
            identity.jpeg_sha256 = b"\x05" * 32
            return identity

        def send(identity, data, validity=5 * S):
            return call_attempt(rig.channel, data, identity, timeout_ns=5 * S, remaining_validity_ns=validity)

        cases = [
            ("malformed before expired", send(rig.identity(1, attempt=3)[0], base, 1), "MALFORMED_REQUEST"),
            ("size before digest", send(wrong_digest(3, oversize), oversize), "INVALID_IMAGE"),
            ("size before model", rig.call(4, data=oversize, digest=b"\x07" * 32), "INVALID_IMAGE"),
            ("digest before header", send(wrong_digest(5, b"not a jpeg"), b"not a jpeg"), "DIGEST_MISMATCH"),
            ("digest before model", send(rig.identity(6, digest=b"\x07" * 32, data=base)[0], tampered),
             "DIGEST_MISMATCH"),
            ("digest before gate", send(rig.identity(7, data=base, run=uuid.UUID(int=99))[0], tampered),
             "DIGEST_MISMATCH"),
            ("header before model", rig.call(8, data=b"not a jpeg", digest=b"\x07" * 32), "INVALID_IMAGE"),
            ("header before gate", rig.call(9, data=b"not a jpeg", run=uuid.UUID(int=99)), "INVALID_IMAGE"),
            ("model before gate", rig.call(10, digest=b"\x07" * 32, run=uuid.UUID(int=99)), "MODEL_NOT_ALLOWED"),
        ]
        for label, attempt, reason in cases:
            self.assertEqual(attempt.outcome.failure_reason, reason, label)
        self.assertEqual(rig.detector.calls, 0)

    def test_pipeline_order_ingress_before_malformed(self):
        rig = Rig(self, service_ms=400, ingress_limit=1, ingress_headroom=2, waiter_limit=1)
        hold, _ = threaded(rig.call, 1)
        time.sleep(0.1)
        identity, data = rig.identity(2, attempt=3)
        attempt = call_attempt(rig.channel, data, identity, timeout_ns=5 * S, remaining_validity_ns=S)
        self.assertEqual(attempt.outcome.failure_reason, "INGRESS_LIMIT")
        hold.join()

    def test_before_send_delay_makes_a_ready_waiter_miss_its_deadline(self):
        plan = {"faults": [{"hook": "before_send_delay", "select": {"observation_id": 1}, "delay_ms": 300}]}
        rig = Rig(self, plan=plan)
        self.assert_app(rig.call(1, validity=150_000_000), "DEADLINE_EXCEEDED", "REQUEST_EXPIRED")
        self.assertNotEqual(self.ends(rig)[0]["outcome"], "sent_ok")
        self.assertEqual(rig.events_of("fault", hook="before_send_delay")[0]["delay_ns"], 300_000_000)
        self.assertEqual(rig.call(2, validity=150_000_000).outcome.status, "OK")     # unselected: no delay

    def test_after_inference_delay_extends_service_and_bars_the_result(self):
        plan = {"faults": [{"hook": "after_inference_delay", "select": {"observation_id": 1}, "delay_ms": 300}]}
        rig = Rig(self, plan=plan)
        self.assert_app(rig.call(1, validity=150_000_000), "DEADLINE_EXCEEDED", "REQUEST_EXPIRED")
        self.assertTrue(self.wait_for(lambda: rig.events_of("work_end")))
        end = rig.events_of("work_end")[0]
        self.assertEqual((end["outcome"], end["cache_published"]), ("expired", False))
        self.assertGreaterEqual(end["service_ns"], 300_000_000)
        self.assertGreaterEqual(end["fault_delay_ns"], 300_000_000)

    def test_before_publish_delay_holds_publication_past_expiry_outside_service(self):
        plan = {"faults": [{"hook": "before_publish_delay", "select": {"observation_id": 1}, "delay_ms": 300}]}
        rig = Rig(self, plan=plan)
        self.assert_app(rig.call(1, validity=150_000_000), "DEADLINE_EXCEEDED", "REQUEST_EXPIRED")
        self.assertTrue(self.wait_for(lambda: rig.events_of("work_end")))
        end = rig.events_of("work_end")[0]
        self.assertEqual((end["outcome"], end["cache_published"]), ("expired", False))
        self.assertLess(end["service_ns"], 150_000_000)
        self.assertGreaterEqual(end["fault_delay_ns"], 300_000_000)
        self.assertLess(end["physical_done_ns"], end["work_expiry_ns"])
        self.assertGreaterEqual(end["publish_check_ns"], end["work_expiry_ns"])

    def test_helper_rechecks_the_detection_count_against_max_detections(self):
        counts = {n: len(FakeDetector().infer(jpeg(n), 10_000)[0]) for n in range(1, 60)}
        many = next(n for n, c in counts.items() if c == 2)
        edge = next(n for n, c in counts.items() if c == 1)
        rig = Rig(self, max_detections=1)
        self.assert_app(rig.call(many), "INTERNAL", "WORK_EXECUTION_FAILED")
        self.assertEqual(len(rig.call(edge).response.detections), 1)               # exactly the maximum passes
        self.assertEqual(rig.events_of("work_end", request_id=uuid.UUID(int=many).hex)[0]["outcome"], "failed")

    def test_cancel_while_waiting_ends_the_waiter_at_once(self):
        rig = Rig(self, service_ms=800)
        identity, data = rig.identity(1)
        stub = binding.InferenceServiceStub(rig.channel)
        pending = stub.Infer.future(wire.InferRequest(identity=identity, jpeg=data, remaining_validity_ns=5 * S),
                                    timeout=5)
        time.sleep(0.15)
        pending.cancel()
        self.assertTrue(self.wait_for(lambda: self.ends(rig, outcome="cancelled"), 0.4))   # work still running
        end = self.ends(rig, outcome="cancelled")[0]
        self.assertEqual((end["failure_reason"], end["status"]), ("CALL_CANCELLED", "CANCELLED"))
        self.assertEqual(rig.events_of("work_end"), [])

    def test_a_cancel_during_the_send_delay_is_not_sent(self):
        plan = {"faults": [{"hook": "before_send_delay", "select": {"observation_id": 1}, "delay_ms": 500}]}
        rig = Rig(self, plan=plan)
        identity, data = rig.identity(1)
        stub = binding.InferenceServiceStub(rig.channel)
        pending = stub.Infer.future(wire.InferRequest(identity=identity, jpeg=data, remaining_validity_ns=5 * S),
                                    timeout=5)
        time.sleep(0.2)
        pending.cancel()
        self.assertTrue(self.wait_for(lambda: self.ends(rig)))
        self.assertEqual(self.ends(rig)[0]["outcome"], "cancelled")

    def test_drain_waits_for_a_handler_still_sending(self):
        plan = {"faults": [{"hook": "before_send_delay", "select": {"observation_id": 1}, "delay_ms": 500}]}
        rig = Rig(self, plan=plan)
        thread, box = threaded(rig.call, 1)
        self.assertTrue(self.wait_for(lambda: rig.events_of("work_end")))       # work done, handler sleeping
        self.assertGreaterEqual(rig.server.service.ingress_active, 1)
        self.assertFalse(rig.server.drain(0.1))
        thread.join()
        self.assertEqual(rig.server.service.ingress_active, 0)
        self.assertTrue(rig.server.drain(2))

    def test_smoke_wrapper_reports_status_and_detections(self):
        rig = Rig(self)
        identity, data = rig.identity(1)
        row = unary_inference(binding.InferenceServiceStub(rig.channel), data, identity, 5 * S, 80)
        self.assertEqual(row["status"], "OK")
        self.assertIn("detections", row)
        row = unary_inference(binding.InferenceServiceStub(rig.channel), data, rig.identity(2, 3)[0], 5 * S, 80)
        self.assertEqual((row["status"], row["failure_reason"]), ("INVALID_ARGUMENT", "MALFORMED_REQUEST"))


CONFIG = {
    "status": "test-provisional",
    "requester": {"deadline_ms": 400, "freshness_ms": 400, "inflight_cap": 4, "local_workers": 1,
                  "local_intra_op_threads": 1, "local_max_pending": 2, "local_service_estimate_ms": 50,
                  "validation_estimate_ms": 5, "handoff_estimate_ms": 3, "remote_attempt_estimate_ms": 60,
                  "connect_timeout_ms": 100, "reconnect_backoff_ms": 10},
    "helper": {"workers": 1, "provider": ["CPUExecutionProvider"], "intra_op_threads": 1, "max_pending": 2,
               "ingress_limit": 8, "ingress_headroom": 2, "waiter_limit": 2, "dedup_max_keys": 64,
               "cache_max_entries": 4, "cache_max_bytes": 100000, "max_detections": 100, "max_rpc_remaining_ms": 60000},
    "shared": {"max_jpeg_bytes": 100000, "max_pixels": 10000},
}


class GuardWireTests(unittest.TestCase):
    def test_fixed_allowance_refusal_maps_to_resource_exhausted_with_detail(self):
        guard = FixedAllowanceGuard(window_ns=S, estimate_ns=40_000_000, allowance_ns=0)
        rig = Rig(self, guard=guard)
        attempt = rig.call(1)
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source, attempt.outcome.failure_reason),
                         ("RESOURCE_EXHAUSTED", "application", "FIXED_ALLOWANCE"))
        self.assertEqual(attempt.outcome.detail_flags, ())
        self.assertEqual((rig.events_of("dispatch"), rig.detector.calls), ([], 0))     # refused work never runs
        (refusal,) = rig.events_of("guard", action="refuse")
        self.assertEqual((refusal["guard"], refusal["reason"], refusal["allowance_ns"], refusal["usage_ns"]),
                         ("fixed-allowance", "FIXED_ALLOWANCE", 0, 0))
        self.assertEqual(rig.events_of("admission", action="refuse")[0]["failure_reason"], "FIXED_ALLOWANCE")

    def test_foreground_guard_without_publisher_refuses_stale(self):
        receiver = ForegroundStateReceiver(0, "boot")             # never started: no snapshot ever arrives
        guard = ForegroundGuard(receiver, estimate_ns=40_000_000, margin_ns=0, stale_ns=80_000_000,
                                foreground_service_ns=30_000_000)
        rig = Rig(self, guard=guard, receiver=receiver)
        attempt = rig.call(1)
        self.assertEqual((attempt.outcome.status, attempt.outcome.status_source, attempt.outcome.failure_reason),
                         ("RESOURCE_EXHAUSTED", "application", "STALE_FOREGROUND_STATE"))
        self.assertEqual((rig.events_of("dispatch"), rig.detector.calls), ([], 0))
        self.assertEqual(rig.events_of("guard", action="refuse")[0]["reason"], "STALE_FOREGROUND_STATE")

    def test_allowed_work_traces_guard_actions_through_dispatch_and_charge(self):
        guard = FixedAllowanceGuard(window_ns=S, estimate_ns=40_000_000, allowance_ns=10 * S)
        rig = Rig(self, guard=guard)
        self.assertEqual(rig.call(1).outcome.status, "OK")
        actions = [f["action"] for f in rig.events_of("guard")]
        self.assertEqual(actions, ["reserve", "recheck", "dispatch", "charge"])
        self.assertEqual(rig.events_of("dispatch")[0]["guard"], "fixed-allowance")
        self.assertGreaterEqual(rig.events_of("guard", action="charge")[0]["service_ns"], 0)


class HelperCliTests(unittest.TestCase):
    def test_fake_helper_process_serves_drains_and_refuses_a_closed_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "config.json").write_text(json.dumps(CONFIG))
            run_hex = RUN.hex
            port = free_port()
            base = [sys.executable, "-m", "fleetmesh", "helper", "--site", "workstation", "--revision", "test",
                    "--config", str(tmp / "config.json"), "--run-id", run_hex, "--closed-runs-file",
                    str(tmp / "closed.txt"), "--bind", PI, "--pi-ip", PI, "--port", str(port), "--detector", "fake",
                    "--allow-fault-injection", "--transport-path", "loopback"]
            stop = tmp / "stop"
            process = subprocess.Popen(base + ["--stop-file", str(stop)], stdout=subprocess.PIPE, text=True,
                                       env={**os.environ, "PYTHONUTF8": "1"})
            try:
                with open_channel(PI, port, 100_000) as channel:
                    grpc.channel_ready_future(channel).result(timeout=30)
                    identity = new_identity(RUN, 1, jpeg(1), MANIFEST_DIGEST)
                    attempt = call_attempt(channel, jpeg(1), identity, timeout_ns=5 * S, remaining_validity_ns=5 * S)
                    self.assertEqual(attempt.outcome.status, "OK")
                stop.write_text("")
                output, _ = process.communicate(timeout=30)
            finally:
                if process.poll() is None:
                    process.kill()
            rows = [json.loads(line) for line in output.splitlines()]
            kinds = [row["event_type"] for row in rows]
            self.assertEqual((kinds[0], kinds[-1]), ("run_start", "run_end"))
            self.assertEqual([row["event_seq"] for row in rows], list(range(len(rows))))
            self.assertEqual(rows[0]["detector_kind"], "fake")
            self.assertEqual(rows[-1]["outcome"], "completed")
            self.assertEqual(rows[-1]["counters"]["dispatches"], 1)
            self.assertIn("proto_sha256", rows[0])
            again = subprocess.run(base, capture_output=True, text=True, timeout=60)
            self.assertNotEqual(again.returncode, 0)
            self.assertIn("already closed", again.stderr)
            refused = subprocess.run(base[:-3] + ["--detector", "fake"], capture_output=True, text=True, timeout=60)
            self.assertNotEqual(refused.returncode, 0)

    def test_a_closed_run_is_refused_before_the_detector_is_built(self):
        """B14: with a missing model root the detector cannot start, so only a gate-first order reports the run."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "config.json").write_text(json.dumps(CONFIG))
            (tmp / "closed.txt").write_text(RUN.hex + chr(10))
            argv = [sys.executable, "-m", "fleetmesh", "--root", str(tmp / "no-such-root"), "helper", "--site",
                    "workstation", "--revision", "test", "--config", str(tmp / "config.json"), "--run-id", RUN.hex,
                    "--closed-runs-file", str(tmp / "closed.txt"), "--bind", PI, "--pi-ip", PI, "--port",
                    str(free_port()), "--detector", "tiny", "--transport-path", "loopback"]
            done = subprocess.run(argv, capture_output=True, text=True, timeout=60,
                                  env={**os.environ, "PYTHONUTF8": "1"})
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("already closed", done.stderr)


if __name__ == "__main__":
    unittest.main()
