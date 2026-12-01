"""Unary gRPC transport: identity, response validation, the helper runtime around the coordinator,
and the client attempt call."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import ipaddress
import logging
import math
import threading
from time import monotonic_ns, sleep
import uuid

import grpc

from . import inference_pb2 as wire
from . import inference_pb2_grpc as binding
from .detector import InvalidImage, check_header
from .helper_admission import Coordinator, Submission
from .wire_status import AttemptOutcome, abort_peer_refused, abort_with, classify_rpc_error, identity_valid, status_for

DISPOSITIONS = (wire.EXECUTED, wire.ATTACHED, wire.REPLAYED)
DETECTION_FIELDS = ("class_id", "confidence", "xmin", "ymin", "xmax", "ymax")
WORK_TIMINGS = ("decode_ns", "preprocess_ns", "onnx_ns", "postprocess_ns")


def endpoint(address, port):
    ip = ipaddress.IPv4Address(address)
    if ip.is_unspecified or ip.is_multicast or str(ip) == "255.255.255.255":
        raise ValueError("supply an exact unicast IPv4 address")
    if port < 1 or port > 65535:
        raise ValueError("invalid TCP port")
    return f"{ip}:{port}"


def transport_options(max_jpeg_bytes, reconnect_backoff_ms=None):
    message_size = max_jpeg_bytes + 256
    options = [("grpc.enable_retries", 0), ("grpc.max_receive_message_length", message_size),
               ("grpc.max_send_message_length", message_size)]
    if reconnect_backoff_ms is not None:
        options += [(f"grpc.{name}_reconnect_backoff_ms", reconnect_backoff_ms)
                    for name in ("initial", "min", "max")]
    return tuple(options)


def identity_record(identity):
    return {
        "run_id": identity.run_id.hex(), "request_id": identity.request_id.hex(),
        "attempt_number": identity.attempt_number, "observation_id": identity.observation_id,
        "jpeg_sha256": identity.jpeg_sha256.hex(),
        "model_manifest_sha256": identity.model_manifest_sha256.hex(),
    }


def validate_detections(detections, class_count, max_detections=None):
    """Return plain dicts or raise ValueError. All six fields must be present and within bounds."""
    if max_detections is not None and len(detections) > max_detections:
        raise ValueError("too many detections")
    checked = []
    for detection in detections:
        if not all(detection.HasField(field) for field in DETECTION_FIELDS):
            raise ValueError("missing detection field")
        if (detection.class_id >= class_count or not 0 <= detection.confidence <= 1
                or not 0 <= detection.xmin < detection.xmax <= 1
                or not 0 <= detection.ymin < detection.ymax <= 1):
            raise ValueError("invalid detection values")
        checked.append({field: getattr(detection, field) for field in DETECTION_FIELDS})
    return checked


def validate_response(response, identity, class_count, max_detections=None):
    if not response.HasField("identity") or response.identity != identity:
        raise ValueError("response identity mismatch")
    if not response.HasField("disposition") or response.disposition not in DISPOSITIONS:
        raise ValueError("unrecognized work disposition")
    if not response.HasField("origin_attempt_number") or response.origin_attempt_number not in (1, 2):
        raise ValueError("unrecognized origin attempt")
    return validate_detections(response.detections, class_count, max_detections)


class _Call:
    """Per-call cancel state shared with the context callback."""

    def __init__(self):
        self.finished = False
        self.cancelled = False
        self.waiter = None


class InferenceService(binding.InferenceServiceServicer):
    """Helper runtime: entry pipeline, ingress counter, worker threads, waiters.

    `helper` is a HelperConfig, `shared` a SharedConfig, `emit(event_type, **fields)` the trace sink and
    `faults` an optional helper-side FaultInjector. The coordinator holds all state under its lock.
    """

    def __init__(self, detector, pi_ip, helper, shared, gate, emit, faults=None, clock=monotonic_ns, guard=None,
                 receiver=None):
        self.detector, self.helper, self.shared = detector, helper, shared
        self.receiver = receiver            # optional foreground state receiver, stopped at shutdown
        self.pi_ip = str(ipaddress.IPv4Address(pi_ip))
        self.emit, self.faults, self.clock = emit, faults, clock
        self.gate = gate
        self.coord = Coordinator(
            clock=clock, workers=helper.workers, max_pending=helper.max_pending, waiter_limit=helper.waiter_limit,
            dedup_max_keys=helper.dedup_max_keys, cache_max_entries=helper.cache_max_entries,
            cache_max_bytes=helper.cache_max_bytes, gate=gate, guard=guard, emit=emit)
        self.class_count = len(detector.labels)
        self._ingress = 0
        self._ingress_lock = threading.Lock()
        self._tokens = threading.Semaphore(0)
        self._stop = threading.Event()
        self._threads = [threading.Thread(target=self._worker_loop, name=f"helper-worker-{index}", daemon=True)
                         for index in range(helper.workers)]

    # Lifecycle ---------------------------------------------------------------------------------

    def start(self):
        for thread in self._threads:
            thread.start()

    @property
    def ingress_active(self):
        with self._ingress_lock:
            return self._ingress

    def drain(self, timeout_s):
        """Close the gate, then wait for queued work to dispatch or expire, running work to finish and
        every waiter to answer. Returns True when drained within the timeout."""
        self.coord.close_gate()
        limit = self.clock() + int(timeout_s * 1e9)
        while not (self.coord.drained and self.ingress_active == 0):
            if self.clock() >= limit:
                return False
            sleep(0.005)
        return True

    def shutdown(self):
        if self.receiver is not None:
            self.receiver.stop()
        self._stop.set()
        for _ in self._threads:
            self._tokens.release()
        for thread in self._threads:
            if thread.is_alive():
                thread.join(timeout=5)

    def counters(self):
        with self.coord.lock:
            return {"dispatches": sum(self.coord.dispatch_count.values()), "ledger_keys": len(self.coord.ledger),
                    "cache_entries": len(self.coord.cache)}

    # Entry pipeline ----------------------------------------------------------------------------

    def Infer(self, request, context):
        t_in = self.clock()
        identity = request.identity
        valid = request.HasField("identity") and identity_valid(identity)
        request_hex = identity.request_id.hex() or None
        trace = {"request_id": request_hex,
                 "attempt_number": identity.attempt_number if identity.HasField("attempt_number") else None,
                 "observation_id": identity.observation_id if identity.HasField("observation_id") else None,
                 "entry_ns": t_in, "jpeg_bytes": len(request.jpeg),
                 "remaining_validity_ns": (request.remaining_validity_ns
                                           if request.HasField("remaining_validity_ns") else None)}
        counted = False
        call = _Call()
        context.add_callback(lambda: self._on_done(call))
        try:
            if not context.peer().startswith(f"ipv4:{self.pi_ip}:"):
                self.emit("admission", action="refuse", status="PERMISSION_DENIED",
                          failure_reason="PEER_NOT_ALLOWED", **trace)
                self._refused_end(trace, "PEER_NOT_ALLOWED", "PERMISSION_DENIED")
                abort_peer_refused(context)
            with self._ingress_lock:
                self._ingress += 1
                counted = True
                ingress = self._ingress
            trace["ingress_active"] = ingress
            trace["rpc_remaining_ns"] = self._rpc_remaining_ns(context)

            def refuse(reason):
                self.emit("admission", action="refuse", status=status_for(reason).name, failure_reason=reason,
                          **trace)
                self._refused_end(trace, reason, status_for(reason).name)
                abort_with(context, reason, identity if valid else None)

            if ingress > self.helper.ingress_limit:
                refuse("INGRESS_LIMIT")
            if (not valid or not request.HasField("remaining_validity_ns") or request.remaining_validity_ns == 0
                    or trace["rpc_remaining_ns"] is None):
                refuse("MALFORMED_REQUEST")
            w = t_in + min(request.remaining_validity_ns, trace["rpc_remaining_ns"])
            if w <= t_in:
                refuse("REQUEST_EXPIRED")
            if not request.jpeg or len(request.jpeg) > self.shared.max_jpeg_bytes:
                refuse("INVALID_IMAGE")
            if hashlib.sha256(request.jpeg).digest() != identity.jpeg_sha256:
                refuse("DIGEST_MISMATCH")
            try:
                check_header(request.jpeg, self.shared.max_pixels)
            except InvalidImage:
                refuse("INVALID_IMAGE")
            if identity.model_manifest_sha256 != self.detector.manifest_digest:
                refuse("MODEL_NOT_ALLOWED")
            if self.gate is not None and not self.gate.is_active(identity.run_id):
                refuse("RUN_NOT_ACTIVE")
            sub = Submission(identity.run_id, identity.request_id, identity.attempt_number,
                             identity.observation_id, identity.jpeg_sha256, identity.model_manifest_sha256,
                             request.jpeg)
            admission = self.coord.submit(
                sub, w, t_in=t_in, rpc_remaining_ns=trace["rpc_remaining_ns"],
                remaining_validity_ns=request.remaining_validity_ns, ingress_active=ingress,
                jpeg_bytes=len(request.jpeg))
            if not admission.ok:
                self._refused_end(trace, admission.reason, status_for(admission.reason).name)
                abort_with(context, admission.reason, identity)
            if admission.action == "accept":
                self._tokens.release()
            if admission.action == "replay":
                return self._send_replay(admission, identity, request_hex, w)
            return self._wait(admission.waiter, call, context, identity, request_hex)
        finally:
            call.finished = True
            if counted:
                with self._ingress_lock:
                    self._ingress -= 1

    def _rpc_remaining_ns(self, context):
        """Floor of the gRPC time remaining in ns, or None when there is no usable deadline. grpc reports a
        huge finite number for a call without a deadline, so anything above `max_rpc_remaining_ns` (a config
        value, a test-only placeholder until approved) counts as absent. A passed deadline reads as 0."""
        remaining = context.time_remaining()
        if remaining is None or not math.isfinite(remaining) or remaining * 1e9 > self.helper.max_rpc_remaining_ns:
            return None
        return max(0, int(remaining * 1e9))

    def _refused_end(self, trace, reason, status_name):
        """The single `waiter_end` of a handler invocation that refused before waiting."""
        self.emit("waiter_end", request_id=trace["request_id"], attempt_number=trace["attempt_number"],
                  outcome="refused", status=status_name, failure_reason=reason)

    @staticmethod
    def _on_done(call):
        if not call.finished:
            call.cancelled = True
            if call.waiter is not None:
                call.waiter.event.set()

    def _response(self, identity, disposition, origin, detections):
        response = wire.InferResponse(identity=identity, disposition=getattr(wire, disposition),
                                      origin_attempt_number=origin)
        response.detections.extend(detections)
        return response

    def _send_replay(self, admission, identity, request_hex, w):
        response = self._response(identity, "REPLAYED", admission.origin, admission.result)
        self.emit("waiter_end", request_id=request_hex, attempt_number=identity.attempt_number,
                  outcome="sent_ok", disposition="REPLAYED", origin_attempt_number=admission.origin,
                  status="OK", send_check_ns=admission.send_check_ns, waiter_deadline_ns=w,
                  work_expiry_ns=admission.work_expiry_ns, response_proto_bytes=response.ByteSize())
        return response

    def _wait(self, waiter, call, context, identity, request_hex):
        call.waiter = waiter
        if call.cancelled:
            waiter.event.set()
        delayed = False
        while True:
            if call.cancelled:
                outcome = self.coord.leave(waiter, "cancelled")
                break
            if waiter.notice is not None:
                if not delayed:
                    delayed = True
                    delay = (self.faults.delay_ns("before_send_delay", request_id=request_hex,
                                                  observation_id=identity.observation_id) if self.faults else 0)
                    if delay:
                        sleep(delay / 1e9)
                outcome = self.coord.check_send(waiter, context.is_active())
                break
            remaining = waiter.deadline - self.clock()
            if remaining <= 0:
                outcome = self.coord.leave(waiter, "deadline")
                break
            waiter.event.wait(remaining / 1e9)
        fields = dict(request_id=request_hex, attempt_number=identity.attempt_number, outcome=outcome.outcome,
                      send_check_ns=outcome.send_check_ns, waiter_deadline_ns=outcome.waiter_deadline_ns,
                      work_expiry_ns=outcome.work_expiry_ns)
        if outcome.ok:
            response = self._response(identity, outcome.disposition, outcome.origin, outcome.result)
            self.emit("waiter_end", disposition=outcome.disposition, origin_attempt_number=outcome.origin,
                      status="OK", response_proto_bytes=response.ByteSize(), **fields)
            return response
        self.emit("waiter_end", status=status_for(outcome.reason).name, failure_reason=outcome.reason, **fields)
        abort_with(context, outcome.reason, identity)

    # Workers -----------------------------------------------------------------------------------

    def _worker_loop(self):
        while True:
            self._tokens.acquire()
            if self._stop.is_set():
                return
            try:
                work = self.coord.pop_for_dispatch()
                if work is not None:
                    self._run(work)
            except Exception:
                logging.exception("helper worker error")

    def _run(self, work):
        request_hex = work.key[1].hex()
        failure = result = timings = None
        size = 0
        fault_delay = 0
        try:
            if self.faults and self.faults.fail_execution(request_id=request_hex,
                                                           observation_id=work.observation_id):
                raise RuntimeError("injected execution failure")
            detections, timings = self.detector.infer(work.jpeg, self.shared.max_pixels)
            if self.faults:
                fault_delay += self._stretch("after_inference_delay", request_hex, work)
            message = wire.InferResponse()
            message.detections.extend(wire.Detection(**{field: getattr(item, field) for field in DETECTION_FIELDS})
                                      for item in detections)
            validate_detections(message.detections, self.class_count, self.helper.max_detections)
            result, size = tuple(message.detections), message.ByteSize()
        except InvalidImage:
            failure = "INVALID_IMAGE"
        except Exception:
            logging.exception("helper work failed")
            failure = "WORK_EXECUTION_FAILED"
        done = self.clock()
        if self.faults:
            fault_delay += self._stretch("before_publish_delay", request_hex, work)
        kept = {name: value for name, value in (timings or {}).items() if name in WORK_TIMINGS}
        self.coord.complete(work.key, done, result, size, failure, kept, fault_delay or None)

    def _stretch(self, hook, request_hex, work):
        delay = self.faults.delay_ns(hook, request_id=request_hex, observation_id=work.observation_id)
        if delay:
            sleep(delay / 1e9)
        return delay


class HelperServer:
    """A started gRPC server plus its service. `drain` then `stop` implements the run drain."""

    def __init__(self, server, service):
        self.server, self.service = server, service

    def drain(self, timeout_s):
        return self.service.drain(timeout_s)

    def stop(self, grace=None):
        self.service.shutdown()
        return self.server.stop(grace)

    def wait_for_termination(self, timeout=None):
        return self.server.wait_for_termination(timeout)


def serve(detector, address, port, pi_ip, helper, shared, gate, emit, faults=None, guard=None, receiver=None):
    target = endpoint(address, port)
    endpoint(pi_ip, port)
    if address == pi_ip and not ipaddress.IPv4Address(address).is_loopback:
        raise ValueError("the isolated two-board link needs separate static IPv4 addresses")
    handlers = helper.ingress_limit + helper.ingress_headroom
    # SO_REUSEPORT is off so an orphaned helper on the same port makes the new helper's bind fail instead of
    # silently sharing the port.
    server = grpc.server(ThreadPoolExecutor(max_workers=handlers),
                         options=(*transport_options(shared.max_jpeg_bytes), ("grpc.so_reuseport", 0)),
                         maximum_concurrent_rpcs=handlers)
    service = InferenceService(detector, pi_ip, helper, shared, gate, emit, faults, guard=guard, receiver=receiver)
    binding.add_InferenceServiceServicer_to_server(service, server)
    server.add_insecure_port(target)
    service.start()
    server.start()
    return HelperServer(server, service)


def open_channel(address, port, max_jpeg_bytes, reconnect_backoff_ms=None):
    return grpc.insecure_channel(endpoint(address, port),
                                 options=transport_options(max_jpeg_bytes, reconnect_backoff_ms))


@dataclass(frozen=True)
class Attempt:
    """One client attempt: the classified outcome, the response when OK, and wire measurements."""

    outcome: AttemptOutcome
    response: object = None
    start_ns: int = 0
    end_ns: int = 0
    request_proto_bytes: int = 0
    response_proto_bytes: int = None
    disposition: str = None         # name, when the response carries a known one
    origin_attempt: int = None

    @property
    def rpc_ns(self):
        return self.end_ns - self.start_ns


def request_proto_size(jpeg, identity, remaining_validity_ns):
    """Serialized size of the request `call_attempt` will send, for the pre-call `rpc_start` event."""
    return wire.InferRequest(identity=identity, jpeg=jpeg, remaining_validity_ns=remaining_validity_ns).ByteSize()


def _ok_attempt(response, start, end, size):
    disposition = origin = None
    if response.HasField("disposition") and response.disposition in DISPOSITIONS:
        disposition = wire.WorkDisposition.Name(response.disposition)
    if response.HasField("origin_attempt_number"):
        origin = response.origin_attempt_number
    return Attempt(AttemptOutcome.ok(), response, start, end, size, response.ByteSize(), disposition, origin)


def call_attempt(channel_or_stub, jpeg, identity, *, timeout_ns, remaining_validity_ns, wait_for_ready=False,
                 clock=monotonic_ns):
    """Send one attempt and classify the result. The caller validates an OK response and applies retry policy."""
    stub = (binding.InferenceServiceStub(channel_or_stub) if hasattr(channel_or_stub, "unary_unary")
            else channel_or_stub)
    request = wire.InferRequest(identity=identity, jpeg=jpeg, remaining_validity_ns=remaining_validity_ns)
    size = request.ByteSize()
    start = clock()
    try:
        response = stub.Infer(request, timeout=timeout_ns / 1e9, wait_for_ready=wait_for_ready)
    except grpc.RpcError as exc:
        return Attempt(classify_rpc_error(exc, identity), None, start, clock(), size)
    return _ok_attempt(response, start, clock(), size)


class AttemptHandle:
    """A started attempt that the requester may cancel (Week 3 parallel variant). `result()` blocks until the
    call ends and returns the same classified `Attempt` as `call_attempt`. A client cancel classifies as
    CANCELLED from source `library`; `cancel_requested` tells the requester the cancel was its own."""

    def __init__(self, future, identity, size, start, clock):
        self._future, self._identity, self._size, self._start, self._clock = future, identity, size, start, clock
        self.cancel_requested = False

    def cancel(self):
        self.cancel_requested = True
        self._future.cancel()

    def result(self):
        try:
            response = self._future.result()
        except (grpc.RpcError, grpc.FutureCancelledError) as exc:
            error = exc if isinstance(exc, grpc.RpcError) else self._future   # a cancelled future is an RpcError
            return Attempt(classify_rpc_error(error, self._identity), None, self._start, self._clock(), self._size)
        return _ok_attempt(response, self._start, self._clock(), self._size)


def start_attempt(channel_or_stub, jpeg, identity, *, timeout_ns, remaining_validity_ns, wait_for_ready=False,
                  clock=monotonic_ns):
    """Start one attempt and return a cancellable handle. `call_attempt` remains for non-cancelling callers."""
    stub = (binding.InferenceServiceStub(channel_or_stub) if hasattr(channel_or_stub, "unary_unary")
            else channel_or_stub)
    request = wire.InferRequest(identity=identity, jpeg=jpeg, remaining_validity_ns=remaining_validity_ns)
    size = request.ByteSize()
    start = clock()
    future = stub.Infer.future(request, timeout=timeout_ns / 1e9, wait_for_ready=wait_for_ready)
    return AttemptHandle(future, identity, size, start, clock)


def unary_inference(stub, jpeg, identity, timeout_ns, class_count):
    """Week 1 smoke wrapper: one attempt with validity equal to the timeout, as a flat result row."""
    row = {**identity_record(identity), "jpeg_bytes": len(jpeg)}
    attempt = call_attempt(stub, jpeg, identity, timeout_ns=timeout_ns, remaining_validity_ns=timeout_ns)
    row.update(request_proto_bytes=attempt.request_proto_bytes, rpc_ns=attempt.rpc_ns)
    outcome = attempt.outcome
    if outcome.status != "OK":
        row["status"] = outcome.status
        if outcome.failure_reason:
            row["failure_reason"] = outcome.failure_reason
        if outcome.status_source == "application_invalid":
            row["failure_detail_invalid"] = True
        return row
    row["response_proto_bytes"] = attempt.response_proto_bytes
    try:
        detections = validate_response(attempt.response, identity, class_count)
    except ValueError as exc:
        return row | {"status": "INVALID_RESPONSE", "error": str(exc)}
    row["validation_ns"] = monotonic_ns() - attempt.end_ns
    if monotonic_ns() - attempt.start_ns >= timeout_ns:
        return row | {"status": "DEADLINE_EXCEEDED", "failure_reason": "REQUEST_EXPIRED"}
    return row | {"status": "OK", "detections": detections}


def new_identity(run_id, image_id, jpeg, manifest_digest, *, request_id=None, attempt_number=1):
    request_id = request_id or uuid.uuid4()
    return wire.AttemptIdentity(run_id=run_id.bytes, request_id=request_id.bytes, attempt_number=attempt_number,
                                observation_id=image_id, jpeg_sha256=hashlib.sha256(jpeg).digest(),
                                model_manifest_sha256=manifest_digest)
