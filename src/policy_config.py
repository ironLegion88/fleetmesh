"""Week 3 policy configuration: strict JSON loader producing frozen objects.

Durations are integer ms in the file and integer ns in the objects. Every value is a placeholder until the
owner approves a profile; nothing here is frozen. The committed template is all nulls, so it cannot load.
The Week 2 runtime profile (runtime_config.py) is a separate file with its own digest.
"""

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path

from .runtime_config import STATUSES, ConfigError, _convert, _no_duplicates, _reject_constant

# section -> field -> (kind, minimum); kind is "ms" or "count"
SCHEMA = {
    "estimator": {
        "feedback_window": ("count", 1), "feedback_min_samples": ("count", 1),
        "feedback_quantile_permille": ("count", 1), "feedback_stale_ms": ("ms", 1),
    },
    "variants": {"nano_service_estimate_ms": ("ms", 1)},
    "b3": {"window_ms": ("ms", 1), "service_estimate_ms": ("ms", 1), "allowance_ms": ("ms", 0)},
    "b4": {"service_estimate_ms": ("ms", 1), "stale_ms": ("ms", 1), "foreground_service_estimate_ms": ("ms", 1),
           "margin_ms": ("ms", 0)},
    "foreground": {"deadline_ms": ("ms", 1), "publish_interval_ms": ("ms", 1), "in_flight_cap": ("count", 1),
                   "state_port": ("count", 1)},
}
MAXIMUMS = {("estimator", "feedback_quantile_permille"): 1000, ("foreground", "state_port"): 65535}


def _section(name, raw):
    fields = SCHEMA[name]
    if not isinstance(raw, dict):
        raise ConfigError(f"{name} must be an object")
    unknown, missing = sorted(set(raw) - set(fields)), sorted(set(fields) - set(raw))
    if unknown or missing:
        raise ConfigError(f"{name}: unknown keys {unknown}, missing keys {missing}")
    values = {}
    for field, (kind, minimum) in fields.items():
        value = _convert(name, field, kind, minimum, raw[field])
        limit = MAXIMUMS.get((name, field))
        if limit is not None and value > limit:
            raise ConfigError(f"{name}.{field} must be at most {limit}")
        values[field[:-3] + "_ns" if kind == "ms" else field] = value
    return values


@dataclass(frozen=True)
class EstimatorConfig:
    feedback_window: int
    feedback_min_samples: int
    feedback_quantile_permille: int
    feedback_stale_ns: int


@dataclass(frozen=True)
class VariantsConfig:
    nano_service_estimate_ns: int


@dataclass(frozen=True)
class B3Config:
    window_ns: int
    service_estimate_ns: int
    allowance_ns: int


@dataclass(frozen=True)
class B4Config:
    service_estimate_ns: int
    stale_ns: int
    foreground_service_estimate_ns: int
    margin_ns: int


@dataclass(frozen=True)
class ForegroundConfig:
    deadline_ns: int
    publish_interval_ns: int
    in_flight_cap: int
    state_port: int


@dataclass(frozen=True)
class PolicyConfig:
    status: str
    estimator: EstimatorConfig
    variants: VariantsConfig
    b3: B3Config
    b4: B4Config
    foreground: ForegroundConfig
    config_sha256: str


def parse_policy_config(data):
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
    estimator = EstimatorConfig(**_section("estimator", raw["estimator"]))
    variants = VariantsConfig(**_section("variants", raw["variants"]))
    b3 = B3Config(**_section("b3", raw["b3"]))
    b4 = B4Config(**_section("b4", raw["b4"]))
    foreground = ForegroundConfig(**_section("foreground", raw["foreground"]))
    if estimator.feedback_min_samples > estimator.feedback_window:
        raise ConfigError("estimator.feedback_min_samples cannot exceed estimator.feedback_window")
    if b4.stale_ns <= foreground.publish_interval_ns:
        raise ConfigError("b4.stale_ms must exceed foreground.publish_interval_ms")
    return PolicyConfig(raw["status"], estimator, variants, b3, b4, foreground, hashlib.sha256(data).hexdigest())


def load_policy_config(path):
    return parse_policy_config(Path(path).read_bytes())
