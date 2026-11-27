"""Gated fault-injection plans and hooks. A plan loads only with allow=True.

Plan file (JSON): {"faults": [{"hook": "...", "select": {"schedule_index": 3} | {"observation_id": 7} |
{"request_id": "<32 hex>"}, "delay_ms": 250}]}. The helper never sees schedule_index, so helper hooks select by
request_id or observation_id only; the requester can use deterministic request IDs (`deterministic_request_id`). `fail_execution` takes no delay. Delays convert from ms to ns once, here.
"""

from dataclasses import dataclass
import hashlib
import json
import re

HELPER_HOOKS = ("after_inference_delay", "before_publish_delay", "before_send_delay", "fail_execution")
PI_HOOKS = ("before_commit_delay", "extend_local_service")
NS_PER_MS = 1_000_000
HEX = re.compile(r"[0-9a-f]{32}")
SELECTORS = ("schedule_index", "observation_id", "request_id")


class FaultPlanError(ValueError):
    pass


@dataclass(frozen=True)
class Fault:
    hook: str
    schedule_index: int = None
    request_id: str = None
    observation_id: int = None
    delay_ns: int = 0

    def matches(self, request_id, schedule_index, observation_id):
        if self.schedule_index is not None:
            return schedule_index == self.schedule_index
        if self.observation_id is not None:
            return observation_id == self.observation_id
        return request_id == self.request_id


def deterministic_request_id(run_id_hex, schedule_index):
    """A 32-hex request ID derived from the run and schedule index (unique per offer even when a
    schedule repeats an observation), so plans can target a helper fault before the run starts."""
    return hashlib.sha256(f"{run_id_hex}:{schedule_index}".encode("ascii")).hexdigest()[:32]


@dataclass(frozen=True)
class FaultPlan:
    faults: tuple
    sha256: str


def parse_plan(data, *, allow=False):
    if allow is not True:
        raise FaultPlanError("fault injection requires allow=True")
    try:
        raw = json.loads(data)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FaultPlanError(f"invalid JSON: {exc}") from exc
    if not isinstance(raw, dict) or set(raw) != {"faults"} or not isinstance(raw["faults"], list):
        raise FaultPlanError("plan must be an object with a faults list")
    faults, seen = [], set()
    for entry in raw["faults"]:
        if not isinstance(entry, dict) or not {"hook", "select"} <= set(entry) <= {"hook", "select", "delay_ms"}:
            raise FaultPlanError("fault entries need hook, select and optional delay_ms")
        hook, select = entry["hook"], entry["select"]
        if hook not in HELPER_HOOKS + PI_HOOKS:
            raise FaultPlanError(f"unknown hook {hook!r}")
        if not isinstance(select, dict) or len(select) != 1 or set(select) - set(SELECTORS):
            raise FaultPlanError("select needs exactly one of schedule_index, observation_id or request_id")
        (kind, value), = select.items()
        if kind == "schedule_index" and hook in HELPER_HOOKS:
            raise FaultPlanError("helper hooks cannot select by schedule_index (the helper never sees it)")
        if kind in ("schedule_index", "observation_id"):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise FaultPlanError(f"{kind} must be a nonnegative integer")
        elif not isinstance(value, str) or not HEX.fullmatch(value):
            raise FaultPlanError("request_id must be 32 lowercase hex characters")
        if hook == "fail_execution":
            if "delay_ms" in entry:
                raise FaultPlanError("fail_execution takes no delay")
            delay_ns = 0
        else:
            delay = entry.get("delay_ms")
            if not isinstance(delay, int) or isinstance(delay, bool) or delay < 0:
                raise FaultPlanError(f"{hook} needs a nonnegative integer delay_ms")
            delay_ns = delay * NS_PER_MS
        if (hook, kind, value) in seen:
            raise FaultPlanError("duplicate hook and selector")
        seen.add((hook, kind, value))
        faults.append(Fault(hook, **{kind: value}, delay_ns=delay_ns))
    return FaultPlan(tuple(faults), hashlib.sha256(data).hexdigest())


class FaultInjector:
    """Queries hooks for one side. `emit(event_type, **fields)` receives `fault` trace events."""

    def __init__(self, plan, side, emit=None):
        if side not in ("helper", "pi"):
            raise ValueError("side must be 'helper' or 'pi'")
        self.hooks = HELPER_HOOKS if side == "helper" else PI_HOOKS
        self.faults = tuple(fault for fault in plan.faults if fault.hook in self.hooks)
        self.emit = emit

    def _find(self, hook, request_id, schedule_index, observation_id=None):
        if hook not in self.hooks:
            raise ValueError(f"hook {hook!r} does not belong to this side")
        for fault in self.faults:
            if fault.hook == hook and fault.matches(request_id, schedule_index, observation_id):
                return fault
        return None

    def delay_ns(self, hook, *, request_id=None, schedule_index=None, observation_id=None):
        fault = self._find(hook, request_id, schedule_index, observation_id)
        if fault is None:
            return 0
        if self.emit:
            self.emit("fault", request_id=request_id, hook=hook, delay_ns=fault.delay_ns)
        return fault.delay_ns

    def fail_execution(self, *, request_id=None, observation_id=None):
        fault = self._find("fail_execution", request_id, None, observation_id)
        if fault is not None and self.emit:
            self.emit("fault", request_id=request_id, hook="fail_execution", action="fail")
        return fault is not None
