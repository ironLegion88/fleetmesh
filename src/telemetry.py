"""Schema-version-1 JSONL trace writer (thread-safe, validated)."""

import json
import re
import threading

SCHEMA_VERSION = 1
NODES = ("pi", "jetson")
COMMON = ("schema_version", "event_type", "run_id", "node", "event_seq", "monotonic_ns")

EVENTS = {
    "run_start": ("revision", "site", "hostname", "boot_id", "process_id", "role", "mode", "config_sha256",
                  "settings_status", "limits", "seed", "dataset_manifest_sha256", "schedule_sha256",
                  "model_manifest_sha256", "weights_sha256", "proto_sha256", "wire_descriptor_sha256",
                  "grpcio_version", "grpcio_tools_version", "protobuf_version", "ort_version",
                  "session_providers", "detector_kind", "transport_path", "link_condition", "channel_ready",
                  "fault_plan_sha256", "wall_unix_ns", "policy", "rule", "guard", "local_model",
                  "policy_config_sha256", "policy_settings_status", "foreground_schedule_sha256"),
    "run_end": ("outcome", "reason", "counters"),
    "offer": ("request_id", "observation_id", "jpeg_sha256", "schedule_index", "release_ns", "deadline_ns",
              "freshness_ns", "cutoff_ns", "handled_ns", "in_flight"),
    "placement": ("request_id", "phase", "decision", "reason", "reserve_ns", "caller_wait_ns",
                  "remote_estimate_ns", "local_pending", "local_active", "estimate_source", "channel_state",
                  "policy", "local_estimate_ns", "estimate_age_ns", "feedback_samples", "eligible", "excluded"),
    "rpc_start": ("request_id", "attempt_number", "wait_for_ready", "timeout_ns", "remaining_validity_ns",
                  "request_proto_bytes"),
    "rpc_end": ("request_id", "attempt_number", "status", "status_source", "failure_reason", "detail_flags",
                "disposition", "origin_attempt_number", "response_proto_bytes", "rpc_ns", "requester_cancelled"),
    "result_validation": ("request_id", "route", "attempt_number", "outcome", "error", "validation_ns",
                          "commit_check_ns", "cutoff_ns", "committed"),
    "queue": ("request_id", "action", "reason", "pending", "active", "work_expiry_ns"),
    "admission": ("request_id", "attempt_number", "observation_id", "action", "status", "failure_reason",
                  "entry_ns", "rpc_remaining_ns", "remaining_validity_ns", "waiter_deadline_ns",
                  "work_expiry_ns", "pending", "active", "ingress_active", "ledger_keys", "live_waiters",
                  "attempt_reuse", "jpeg_bytes"),
    "dispatch": ("request_id", "origin_attempt_number", "queue_wait_ns", "pending", "active", "guard", "model"),
    "work_end": ("request_id", "dispatch_ns", "physical_done_ns", "decode_ns", "preprocess_ns", "onnx_ns",
                 "postprocess_ns", "service_ns", "outcome", "reason", "publish_check_ns", "cache_published",
                 "work_expiry_ns", "live_waiters", "fault_delay_ns", "model"),
    "waiter_end": ("request_id", "attempt_number", "outcome", "disposition", "origin_attempt_number", "status",
                   "failure_reason", "send_check_ns", "waiter_deadline_ns", "work_expiry_ns",
                   "response_proto_bytes"),
    "cache": ("request_id", "action", "entries", "bytes"),
    "app_terminal": ("request_id", "observation_id", "outcome", "reason", "terminal_ns", "cutoff_ns",
                     "latency_ns", "winner_route", "winner_attempt", "winner_model", "retry_used",
                     "fallback_used", "last_remote_status", "last_remote_reason", "winner_model_manifest_sha256", "winner_detections"),
    "fault": ("request_id", "hook", "delay_ns", "action"),
    "guard": ("request_id", "guard", "action", "reason", "decision_ns", "usage_ns", "allowance_ns", "window_ns",
              "estimate_ns", "service_ns", "overrun_ns", "committed_ns", "min_slack_ns", "deficit_ns",
              "binding_release_ns", "binding_deadline_ns", "sample_ns", "sample_age_ns", "fg_backlog",
              "snapshot_seq"),
    "foreground_release": ("schedule_index", "observation_id", "jpeg_sha256", "release_ns", "deadline_ns",
                           "handled_ns", "backlog", "admitted"),
    "foreground_terminal": ("schedule_index", "outcome", "reason", "release_ns", "deadline_ns", "dispatch_ns",
                            "physical_done_ns", "service_ns", "response_ns", "decode_ns", "preprocess_ns",
                            "onnx_ns", "postprocess_ns"),
    "resource_sample": ("source", "values"),
}

COUNT_FIELDS = frozenset((
    "process_id", "schedule_index", "in_flight", "local_pending", "local_active", "attempt_number",
    "origin_attempt_number", "winner_attempt", "observation_id", "pending", "active", "ingress_active",
    "ledger_keys", "live_waiters", "entries", "bytes", "backlog", "fg_backlog", "feedback_samples",
    "snapshot_seq"))
HEX = re.compile(r"[0-9a-f]+")


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _nonnegative(name):
    return name.endswith("_ns") or name.endswith("_bytes") or name in COUNT_FIELDS


def _hex_field(name):
    return name in ("request_id", "run_id") or name.endswith("_sha256")


def _reject_nested_null(name, value):
    if value is None:
        raise ValueError(f"{name}: null is not allowed, omit the field")
    if isinstance(value, dict):
        for key, item in value.items():
            _reject_nested_null(f"{name}.{key}", item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _reject_nested_null(name, item)


def _validate_counts(name, value):
    """limits and counters: an object of nonnegative integers, nested objects allowed."""
    if not isinstance(value, dict):
        raise ValueError(f"{name}: expected an object")
    for key, item in value.items():
        if not isinstance(key, str) or not key:
            raise ValueError(f"{name}: keys must be nonempty strings")
        if isinstance(item, dict):
            _validate_counts(f"{name}.{key}", item)
        elif not _is_int(item) or item < 0:
            raise ValueError(f"{name}.{key}: expected a nonnegative integer, got {item!r}")


def validate_fields(event_type, fields):
    """Return the event's fields with absent (None) values dropped, or raise ValueError."""
    if event_type not in EVENTS:
        raise ValueError(f"unknown event type {event_type!r}")
    allowed = EVENTS[event_type]
    kept = {}
    for name, value in fields.items():
        if name not in allowed:
            raise ValueError(f"{event_type}: unexpected field {name!r}")
        if value is None:
            continue
        if _nonnegative(name) and (not _is_int(value) or value < 0):
            raise ValueError(f"{name}: expected a nonnegative integer, got {value!r}")
        if _hex_field(name) and (not isinstance(value, str) or not HEX.fullmatch(value)):
            raise ValueError(f"{name}: expected lowercase hex, got {value!r}")
        _reject_nested_null(name, value)
        if name in ("limits", "counters", "values"):
            _validate_counts(name, value)
        kept[name] = value
    return kept


class TraceWriter:
    """One writer per process and run. `clock` returns monotonic ns on this node."""

    def __init__(self, node, run_id, stream, clock):
        if node not in NODES:
            raise ValueError("node must be 'pi' or 'jetson'")
        if not isinstance(run_id, str) or not HEX.fullmatch(run_id):
            raise ValueError("run_id must be lowercase hex")
        self.node, self.run_id, self.stream, self.clock = node, run_id, stream, clock
        self._seq = 0
        self._lock = threading.Lock()

    def emit(self, event_type, **fields):
        kept = validate_fields(event_type, fields)
        with self._lock:
            now = self.clock()
            if not _is_int(now) or now < 0:
                raise ValueError("clock must return a nonnegative integer")
            record = {"schema_version": SCHEMA_VERSION, "event_type": event_type, "run_id": self.run_id,
                      "node": self.node, "event_seq": self._seq, "monotonic_ns": now, **kept}
            line = json.dumps(record, separators=(",", ":"), allow_nan=False)
            self.stream.write(line + "\n")
            flush = getattr(self.stream, "flush", None)
            if flush:
                flush()
            self._seq += 1
        return record
