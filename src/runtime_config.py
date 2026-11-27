"""Week 2 runtime configuration: strict JSON loader producing frozen objects.

Durations are integer ms in the file and integer ns in the objects (converted once, here).
Every value is a placeholder until the owner approves a profile. The committed template is all nulls.
"""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

NS_PER_MS = 1_000_000
STATUSES = ("test-provisional", "approved")

# section -> field -> (kind, minimum); kind is "ms", "count", "bytes", "pixels" or "providers"
SCHEMA = {
    "requester": {
        "deadline_ms": ("ms", 1), "freshness_ms": ("ms", 1),
        "inflight_cap": ("count", 1), "local_workers": ("count", 1), "local_intra_op_threads": ("count", 1),
        "local_max_pending": ("count", 0),
        "local_service_estimate_ms": ("ms", 1), "validation_estimate_ms": ("ms", 1), "handoff_estimate_ms": ("ms", 1),
        "remote_attempt_estimate_ms": ("ms", 1), "connect_timeout_ms": ("ms", 1),
        "reconnect_backoff_ms": ("ms", 1),
    },
    "helper": {
        "workers": ("count", 1), "intra_op_threads": ("count", 1), "ingress_limit": ("count", 1),
        "waiter_limit": ("count", 1), "dedup_max_keys": ("count", 1), "cache_max_entries": ("count", 1),
        "max_pending": ("count", 0), "ingress_headroom": ("count", 0), "max_detections": ("count", 0),
        "max_rpc_remaining_ms": ("ms", 1),
        "cache_max_bytes": ("bytes", 1), "provider": ("providers", 1),
    },
    "shared": {"max_jpeg_bytes": ("bytes", 1), "max_pixels": ("pixels", 1)},
}


class ConfigError(ValueError):
    pass


def _no_duplicates(pairs):
    keys = [key for key, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ConfigError("duplicate key in configuration")
    return dict(pairs)


def _reject_constant(name):
    raise ConfigError(f"non-finite number {name}")


def _convert(section, field, kind, minimum, value):
    where = f"{section}.{field}"
    if value is None:
        raise ConfigError(f"{where} is null")
    if kind == "providers":
        if (not isinstance(value, list) or not value
                or not all(isinstance(name, str) and name for name in value) or len(set(value)) != len(value)):
            raise ConfigError(f"{where} must be a nonempty list of distinct provider names")
        return tuple(value)
    if not isinstance(value, int) or isinstance(value, bool):
        raise ConfigError(f"{where} must be an integer")
    if value < minimum:
        raise ConfigError(f"{where} must be at least {minimum}")
    return value * NS_PER_MS if kind == "ms" else value


def _section(name, raw):
    fields = SCHEMA[name]
    if not isinstance(raw, dict):
        raise ConfigError(f"{name} must be an object")
    unknown = sorted(set(raw) - set(fields))
    missing = sorted(set(fields) - set(raw))
    if unknown or missing:
        raise ConfigError(f"{name}: unknown keys {unknown}, missing keys {missing}")
    values = {}
    for field, (kind, minimum) in fields.items():
        out = field[:-3] + "_ns" if kind == "ms" else field
        values[out] = _convert(name, field, kind, minimum, raw[field])
    return values


@dataclass(frozen=True)
class RequesterConfig:
    deadline_ns: int
    freshness_ns: int
    inflight_cap: int
    local_workers: int
    local_intra_op_threads: int
    local_max_pending: int
    local_service_estimate_ns: int
    validation_estimate_ns: int
    handoff_estimate_ns: int
    remote_attempt_estimate_ns: int
    connect_timeout_ns: int
    reconnect_backoff_ns: int


@dataclass(frozen=True)
class HelperConfig:
    workers: int
    intra_op_threads: int
    ingress_limit: int
    waiter_limit: int
    dedup_max_keys: int
    cache_max_entries: int
    max_pending: int
    ingress_headroom: int
    max_detections: int
    max_rpc_remaining_ns: int
    cache_max_bytes: int
    provider: tuple


@dataclass(frozen=True)
class SharedConfig:
    max_jpeg_bytes: int
    max_pixels: int


@dataclass(frozen=True)
class RuntimeConfig:
    status: str
    requester: RequesterConfig
    helper: HelperConfig
    shared: SharedConfig
    config_sha256: str


def _check_relations(helper):
    # A key's live waiters each hold an ingress slot, and cached results are ledger keys.
    if helper.waiter_limit > helper.ingress_limit:
        raise ConfigError("helper.waiter_limit cannot exceed helper.ingress_limit")
    if helper.cache_max_entries > helper.dedup_max_keys:
        raise ConfigError("helper.cache_max_entries cannot exceed helper.dedup_max_keys")


def parse_config(data):
    """Parse the exact file bytes."""
    try:
        raw = json.loads(data, object_pairs_hook=_no_duplicates, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ConfigError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError("configuration must be an object")
    expected = {"status", *SCHEMA}
    if set(raw) != expected:
        raise ConfigError(f"top-level keys must be exactly {sorted(expected)}")
    if raw["status"] not in STATUSES:
        raise ConfigError(f"status must be one of {STATUSES}")
    requester = RequesterConfig(**_section("requester", raw["requester"]))
    helper = HelperConfig(**_section("helper", raw["helper"]))
    shared = SharedConfig(**_section("shared", raw["shared"]))
    _check_relations(helper)
    return RuntimeConfig(raw["status"], requester, helper, shared, hashlib.sha256(data).hexdigest())


def load_config(path):
    return parse_config(Path(path).read_bytes())
