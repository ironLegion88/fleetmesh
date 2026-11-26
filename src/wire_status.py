"""Structured gRPC errors: reason to status mapping, packing and client classification."""

from dataclasses import dataclass

from google.rpc import status_pb2
import grpc
from grpc_status import rpc_status

from . import inference_pb2 as wire

DETAILS_KEY = "grpc-status-details-bin"

_CODES = {
    grpc.StatusCode.INVALID_ARGUMENT: ("MALFORMED_REQUEST", "INVALID_IMAGE", "DIGEST_MISMATCH"),
    grpc.StatusCode.FAILED_PRECONDITION: ("MODEL_NOT_ALLOWED", "RUN_NOT_ACTIVE", "PRIOR_WORK_CLOSED"),
    grpc.StatusCode.ALREADY_EXISTS: ("IDENTITY_CONFLICT",),
    grpc.StatusCode.RESOURCE_EXHAUSTED: ("INGRESS_LIMIT", "QUEUE_LIMIT", "WORKER_CAPACITY", "DEDUP_LIMIT",
                                         "FIXED_ALLOWANCE", "FOREGROUND_RISK", "STALE_FOREGROUND_STATE"),
    grpc.StatusCode.DEADLINE_EXCEEDED: ("REQUEST_EXPIRED",),
    grpc.StatusCode.INTERNAL: ("WORK_EXECUTION_FAILED",),
    grpc.StatusCode.CANCELLED: ("CALL_CANCELLED",),
}
STATUS_FOR = {reason: code for code, reasons in _CODES.items() for reason in reasons}

STATUS_SOURCES = ("ok", "application", "application_invalid", "library")
DETAIL_FLAGS = ("code_mismatch", "identity_mismatch", "unknown_reason", "extra_details")


def reason_name(reason):
    """Accept a reason name or enum value and return the name; reject unspecified or unknown."""
    if isinstance(reason, int):
        try:
            reason = wire.FailureReason.Name(reason)
        except ValueError:
            raise ValueError(f"unknown failure reason {reason}") from None
    if reason not in STATUS_FOR:
        raise ValueError(f"unmapped failure reason {reason!r}")
    return reason


def status_for(reason):
    return STATUS_FOR[reason_name(reason)]


def identity_valid(identity):
    """Structural identity check shared by the helper and the detail packer."""
    return (
        len(identity.run_id) == 16 and any(identity.run_id)
        and len(identity.request_id) == 16 and any(identity.request_id)
        and identity.HasField("observation_id")
        and identity.HasField("attempt_number") and identity.attempt_number in (1, 2)
        and len(identity.jpeg_sha256) == len(identity.model_manifest_sha256) == 32
    )


def pack_status(reason, identity=None):
    """Build the google.rpc.Status for an application error (one packed InferenceFailure)."""
    name = reason_name(reason)
    detail = wire.InferenceFailure(reason=wire.FailureReason.Value(name))
    if identity is not None and identity_valid(identity):
        detail.identity.CopyFrom(identity)
    status = status_pb2.Status(code=STATUS_FOR[name].value[0], message=name)
    status.details.add().Pack(detail)
    return status


def abort_with(context, reason, identity=None):
    context.abort_with_status(rpc_status.to_status(pack_status(reason, identity)))


def abort_peer_refused(context):
    """PERMISSION_DENIED with no detail: the enum has no reason for it."""
    context.abort(grpc.StatusCode.PERMISSION_DENIED, "peer is outside the testbed")


@dataclass(frozen=True)
class AttemptOutcome:
    status: str
    status_source: str
    failure_reason: str = None
    detail_flags: tuple = ()

    @classmethod
    def ok(cls):
        return cls("OK", "ok")


def _metadata_details(error):
    for item in error.trailing_metadata() or ():
        key, value = item[0], item[1]
        if key == DETAILS_KEY:
            return value
    return None


def classify_rpc_error(error, identity):
    """Classify a failed attempt. Only the canonical code drives retry decisions."""
    code = error.code()
    raw = _metadata_details(error)
    if raw is None:
        return AttemptOutcome(code.name, "library")
    flags = set()
    reason = None
    status = status_pb2.Status()
    try:
        status.ParseFromString(raw if isinstance(raw, bytes) else raw.encode("latin-1"))
    except Exception:
        return AttemptOutcome(code.name, "application_invalid", None, ("extra_details",))
    failures = []
    for item in status.details:
        candidate = wire.InferenceFailure()
        if item.Unpack(candidate):
            failures.append(candidate)
        else:
            flags.add("extra_details")
    if len(status.details) != 1:
        flags.add("extra_details")
    if failures:
        failure = failures[0]
        if len(failures) > 1:
            flags.add("extra_details")
        number = failure.reason if failure.HasField("reason") else 0
        try:
            reason = wire.FailureReason.Name(number)
        except ValueError:
            reason = None
        if number == 0 or reason is None or reason not in STATUS_FOR:
            flags.add("unknown_reason")
        else:
            if code != STATUS_FOR[reason] or status.code != STATUS_FOR[reason].value[0]:
                flags.add("code_mismatch")
        if failure.HasField("identity") and failure.identity != identity:
            flags.add("identity_mismatch")
        if number == 0:
            reason = None
    else:
        flags.add("unknown_reason")
    if not flags:
        return AttemptOutcome(code.name, "application", reason)
    return AttemptOutcome(code.name, "application_invalid", reason,
                          tuple(flag for flag in DETAIL_FLAGS if flag in flags))
