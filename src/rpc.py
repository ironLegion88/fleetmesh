"""Week 1 unary gRPC transport for the matched Tiny path."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
import hashlib
import ipaddress
import logging
import math
from time import monotonic_ns
import uuid

from google.rpc import status_pb2
import grpc
from grpc_status import rpc_status

from . import inference_pb2 as wire
from . import inference_pb2_grpc as binding
from .detector import InvalidImage


def endpoint(address, port):
    ip = ipaddress.IPv4Address(address)
    if ip.is_unspecified or ip.is_multicast or str(ip) == "255.255.255.255":
        raise ValueError("supply an exact unicast IPv4 address")
    if port < 1 or port > 65535:
        raise ValueError("invalid TCP port")
    return f"{ip}:{port}"


def transport_options(max_jpeg_bytes):
    message_size = max_jpeg_bytes + 256
    return (("grpc.enable_retries", 0), ("grpc.max_receive_message_length", message_size),
            ("grpc.max_send_message_length", message_size))


def valid_identity(identity):
    return (
        len(identity.run_id) == 16 and any(identity.run_id)
        and len(identity.request_id) == 16 and any(identity.request_id)
        and identity.HasField("observation_id")
        and identity.HasField("attempt_number") and identity.attempt_number in (1, 2)
        and len(identity.jpeg_sha256) == len(identity.model_manifest_sha256) == 32
    )


def identity_record(identity):
    return {
        "run_id": identity.run_id.hex(), "request_id": identity.request_id.hex(),
        "attempt_number": identity.attempt_number, "observation_id": identity.observation_id,
        "jpeg_sha256": identity.jpeg_sha256.hex(),
        "model_manifest_sha256": identity.model_manifest_sha256.hex(),
    }


def validate_response(response, identity, class_count):
    if not response.HasField("identity") or response.identity != identity:
        raise ValueError("response identity mismatch")
    if not response.HasField("disposition") or response.disposition != wire.EXECUTED:
        raise ValueError("unexpected Week 1 work disposition")
    if not response.HasField("origin_attempt_number") or response.origin_attempt_number != 1:
        raise ValueError("unrecognized origin attempt")
    fields = ("class_id", "confidence", "xmin", "ymin", "xmax", "ymax")
    detections = []
    for detection in response.detections:
        if not all(detection.HasField(field) for field in fields):
            raise ValueError("missing detection field")
        if (detection.class_id >= class_count or not 0 <= detection.confidence <= 1
                or not 0 <= detection.xmin < detection.xmax <= 1
                or not 0 <= detection.ymin < detection.ymax <= 1):
            raise ValueError("invalid detection values")
        detections.append({field: getattr(detection, field) for field in fields})
    return detections


class InferenceService(binding.InferenceServiceServicer):
    def __init__(self, detector, pi_ip, max_jpeg_bytes, max_pixels, emit):
        self.detector = detector
        self.pi_ip = str(ipaddress.IPv4Address(pi_ip))
        self.max_jpeg_bytes = max_jpeg_bytes
        self.max_pixels = max_pixels
        self.emit = emit

    def Infer(self, request, context):
        entered = monotonic_ns()
        identity = request.identity
        call_remaining = context.time_remaining()
        fields_valid = request.HasField("identity") and valid_identity(identity)
        record = {"event": "helper_attempt", "enter_ns": entered, "jpeg_bytes": len(request.jpeg)}
        if fields_valid:
            record.update(identity_record(identity))

        def abort(code, reason):
            record.update(status=code.name, failure_reason=wire.FailureReason.Name(reason))
            detail = wire.InferenceFailure(reason=reason)
            if fields_valid:
                detail.identity.CopyFrom(identity)
            status = status_pb2.Status(code=code.value[0], message=wire.FailureReason.Name(reason))
            status.details.add().Pack(detail)
            context.abort_with_status(rpc_status.to_status(status))

        try:
            if not context.peer().startswith(f"ipv4:{self.pi_ip}:"):
                record.update(status="PERMISSION_DENIED", failure_reason="PEER_NOT_ALLOWED")
                context.abort(grpc.StatusCode.PERMISSION_DENIED, "peer is outside the testbed")
            if (not fields_valid or identity.attempt_number != 1
                    or not request.HasField("remaining_validity_ns") or request.remaining_validity_ns == 0
                    or call_remaining is None or not math.isfinite(call_remaining)):
                abort(grpc.StatusCode.INVALID_ARGUMENT, wire.MALFORMED_REQUEST)
            expiry = entered + min(request.remaining_validity_ns, int(call_remaining * 1_000_000_000))
            if entered >= expiry:
                abort(grpc.StatusCode.DEADLINE_EXCEEDED, wire.REQUEST_EXPIRED)
            if not request.jpeg or len(request.jpeg) > self.max_jpeg_bytes:
                abort(grpc.StatusCode.INVALID_ARGUMENT, wire.INVALID_IMAGE)
            if hashlib.sha256(request.jpeg).digest() != identity.jpeg_sha256:
                abort(grpc.StatusCode.INVALID_ARGUMENT, wire.DIGEST_MISMATCH)
            if identity.model_manifest_sha256 != self.detector.manifest_digest:
                abort(grpc.StatusCode.FAILED_PRECONDITION, wire.MODEL_NOT_ALLOWED)
            if monotonic_ns() >= expiry:
                abort(grpc.StatusCode.DEADLINE_EXCEEDED, wire.REQUEST_EXPIRED)
            record["dispatch_ns"] = monotonic_ns()
            try:
                try:
                    detections, timings = self.detector.infer(request.jpeg, self.max_pixels)
                finally:
                    record["physical_done_ns"] = monotonic_ns()
                record.update(timings)
                response = wire.InferResponse(identity=identity, disposition=wire.EXECUTED, origin_attempt_number=1)
                response.detections.extend(wire.Detection(**asdict(detection)) for detection in detections)
                validate_response(response, identity, len(self.detector.labels))
                record["response_proto_bytes"] = response.ByteSize()
            except InvalidImage:
                abort(grpc.StatusCode.INVALID_ARGUMENT, wire.INVALID_IMAGE)
            except Exception:
                logging.exception("YOLOX worker failed")
                abort(grpc.StatusCode.INTERNAL, wire.WORK_EXECUTION_FAILED)
            if monotonic_ns() >= expiry:
                abort(grpc.StatusCode.DEADLINE_EXCEEDED, wire.REQUEST_EXPIRED)
            if not context.is_active():
                abort(grpc.StatusCode.CANCELLED, wire.CALL_CANCELLED)
            record.update(status="OK", detection_count=len(detections))
            return response
        finally:
            record["end_ns"] = monotonic_ns()
            self.emit(record)


def serve(detector, address, port, pi_ip, max_jpeg_bytes, max_pixels, workers, emit, *, executor=None):
    target = endpoint(address, port)
    endpoint(pi_ip, port)
    if address == pi_ip and not ipaddress.IPv4Address(address).is_loopback:
        raise ValueError("the isolated two-board link needs separate static IPv4 addresses")
    if executor is None:
        executor = ThreadPoolExecutor(max_workers=workers)
    server = grpc.server(executor,
                         options=transport_options(max_jpeg_bytes), maximum_concurrent_rpcs=workers)
    service = InferenceService(detector, pi_ip, max_jpeg_bytes, max_pixels, emit)
    binding.add_InferenceServiceServicer_to_server(service, server)
    server.add_insecure_port(target)
    server.start()
    return server


def open_channel(address, port, max_jpeg_bytes):
    return grpc.insecure_channel(endpoint(address, port), options=transport_options(max_jpeg_bytes))


def unary_inference(stub, jpeg, identity, timeout_ns, class_count):
    observation = {**identity_record(identity), "jpeg_bytes": len(jpeg)}
    request = wire.InferRequest(identity=identity, jpeg=jpeg, remaining_validity_ns=timeout_ns)
    observation["request_proto_bytes"] = request.ByteSize()
    submitted = monotonic_ns()
    try:
        response = stub.Infer(request, timeout=timeout_ns / 1_000_000_000)
    except grpc.RpcError as exc:
        returned = monotonic_ns()
        detail = wire.InferenceFailure()
        try:
            status = rpc_status.from_call(exc)
            matched = (status is not None and len(status.details) == 1
                       and status.details[0].Unpack(detail) and detail.HasField("reason"))
            if matched:
                observation["failure_reason"] = wire.FailureReason.Name(detail.reason)
        except ValueError:
            observation["failure_detail_invalid"] = True
        return observation | {"status": exc.code().name, "rpc_ns": returned - submitted}
    returned = monotonic_ns()
    observation.update(rpc_ns=returned - submitted, response_proto_bytes=response.ByteSize())
    try:
        detections = validate_response(response, identity, class_count)
    except ValueError as exc:
        return observation | {"status": "INVALID_RESPONSE", "error": str(exc)}
    validated = monotonic_ns()
    observation["validation_ns"] = validated - returned
    if validated - submitted >= timeout_ns:
        return observation | {"status": "DEADLINE_EXCEEDED", "failure_reason": "REQUEST_EXPIRED"}
    return observation | {"status": "OK", "detections": detections}


def new_identity(run_id, image_id, jpeg, manifest_digest, *, request_id=None):
    request_id = request_id or uuid.uuid4()
    return wire.AttemptIdentity(run_id=run_id.bytes, request_id=request_id.bytes, attempt_number=1,
                                observation_id=image_id, jpeg_sha256=hashlib.sha256(jpeg).digest(),
                                model_manifest_sha256=manifest_digest)
