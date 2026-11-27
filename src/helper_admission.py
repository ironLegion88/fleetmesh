"""Helper coordinator state machine (Week 2): pure, single-threaded, injected clock and detector.

Implements the "Helper coordinator" section of the Version 1 runtime details: run gate, dedup ledger,
result cache, bounded FIFO, admission table, worker step, waiter send check and the guard hooks.
The module never reads wall time, never holds a detector call inside a transition, and never produces
the transport-only status. Callers (the gRPC runtime, T3) add the lock, threads and waiter events around it.
All times are integer ns on the helper's own monotonic clock.
"""

from collections import OrderedDict, deque
from dataclasses import dataclass, field
import functools
import os
from pathlib import Path
import threading

from .wire_status import reason_name, status_for

QUEUED, RUNNING, SUCCEEDED, SUCCEEDED_EVICTED, CLOSED = (
    "QUEUED", "RUNNING", "SUCCEEDED", "SUCCEEDED_EVICTED", "CLOSED")
EXECUTED, ATTACHED, REPLAYED = "EXECUTED", "ATTACHED", "REPLAYED"


class RunClosedError(RuntimeError):
    """The run ID is already in the closed-runs registry."""


class RunGate:
    """One active run per helper process. The registry is append-only and fsynced before ready."""

    def __init__(self, run_id, registry_path):
        path = Path(registry_path)
        token = run_id.hex()
        listed = set(path.read_text(encoding="ascii").split()) if path.exists() else set()
        if token in listed:
            raise RunClosedError(f"run {token} is already closed")
        with open(path, "ab") as registry:
            registry.write(token.encode("ascii") + b"\n")
            registry.flush()
            os.fsync(registry.fileno())
        self.run_id, self.open = run_id, True

    def is_active(self, run_id):
        return self.open and run_id == self.run_id

    def close(self):
        self.open = False


class AdmissionGuard:
    """Week 3 hook. reserve and recheck return None to allow, or a refusal reason name.

    A guard with `timed = True` (guards.py) receives the coordinator's in-lock time `t`, the same read used for
    the admission or dispatch decision, as `reserve(key, t)` and `recheck(key, t)`, gets `on_dispatch`, and has
    one `guard` trace event emitted per action with the fields of `detail()`. A guard without it (CommonGuard,
    the Week 2 test guards) keeps the original `reserve(key)` and `recheck(key)` calls and emits nothing.
    Hooks run under the coordinator lock and must never block."""

    name = "none"
    timed = False

    def reserve(self, key):
        return None

    def on_dispatch(self, key, dispatch_ns):
        pass

    def detail(self):
        return {}

    def recheck(self, key):
        return None

    def charge(self, key, dispatch_ns, physical_done_ns):
        pass

    def release(self, key):
        pass


class CommonGuard(AdmissionGuard):
    """Week 2 guard: never refuses and tracks nothing."""

    name = "common"


class BoundedFifo:
    def __init__(self, max_len):
        self.max_len = max_len
        self._items = deque()

    def __len__(self):
        return len(self._items)

    def push(self, item):
        if len(self._items) >= self.max_len:
            raise OverflowError("fifo full")
        self._items.append(item)

    def pop(self):
        return self._items.popleft()


class DedupLedger:
    """Entries and tombstones for the run, bounded by max_keys."""

    def __init__(self, max_keys):
        self.max_keys = max_keys
        self._entries = {}

    def __len__(self):
        return len(self._entries)

    def get(self, key):
        return self._entries.get(key)

    @property
    def full(self):
        return len(self._entries) >= self.max_keys

    def add(self, entry):
        if self.full or entry.key in self._entries:
            raise KeyError("ledger full or key present")
        self._entries[entry.key] = entry


class ResultCache:
    """Retains successful results by publication order within entry and byte caps."""

    def __init__(self, max_entries, max_bytes):
        self.max_entries, self.max_bytes = max_entries, max_bytes
        self._sizes = OrderedDict()
        self.bytes = 0

    def __len__(self):
        return len(self._sizes)

    def __contains__(self, key):
        return key in self._sizes

    def insert(self, key, size):
        """Return (retained, evicted_keys). A result above the byte cap is not retained."""
        if size > self.max_bytes:
            return False, []
        self._sizes[key] = size
        self.bytes += size
        evicted = []
        while len(self._sizes) > self.max_entries or self.bytes > self.max_bytes:
            old, old_size = self._sizes.popitem(last=False)
            self.bytes -= old_size
            evicted.append(old)
        return True, evicted

    def drop(self, key):
        self.bytes -= self._sizes.pop(key)


@dataclass(frozen=True)
class Submission:
    run_id: bytes
    request_id: bytes
    attempt: int
    observation_id: int
    jpeg_sha256: bytes
    model_sha256: bytes
    jpeg: bytes = b""

    @property
    def key(self):
        return (self.run_id, self.request_id)


@dataclass(eq=False)
class Waiter:
    entry: object
    attempt: int
    deadline: int
    created: bool
    live: bool = True
    notice: str = None          # None, "success" or "closed"
    reason: str = None
    result: object = None
    event: threading.Event = field(default_factory=threading.Event, repr=False)


@dataclass(eq=False)
class Entry:
    key: tuple
    observation_id: int
    jpeg_sha256: bytes
    model_sha256: bytes
    expiry: int
    origin: int
    jpeg: bytes
    enqueue_ns: int
    state: str = QUEUED
    close_reason: str = None
    result: object = None
    size: int = 0
    dispatch_ns: int = None
    waiters: list = field(default_factory=list)
    attempts_seen: set = field(default_factory=set)


@dataclass(frozen=True)
class Admission:
    action: str                 # accept, attach, replay, refuse, conflict
    reason: str = None
    waiter: Waiter = None
    disposition: str = None     # replay only; accept and attach resolve through check_send
    origin: int = None
    result: object = None
    send_check_ns: int = None   # replay only: the in-lock time the send check passed
    work_expiry_ns: int = None  # replay only: the entry's original E

    @property
    def ok(self):
        return self.action in ("accept", "attach", "replay")


@dataclass(frozen=True)
class SendOutcome:
    ok: bool
    outcome: str                # sent_ok, expired, refused, cancelled, deadline
    reason: str = None
    disposition: str = None
    origin: int = None
    result: object = None
    send_check_ns: int = None
    waiter_deadline_ns: int = None
    work_expiry_ns: int = None


@dataclass(frozen=True)
class Work:
    key: tuple
    jpeg: bytes
    origin: int
    dispatch_ns: int
    expiry: int
    observation_id: int = None


@dataclass(frozen=True)
class WorkOutcome:
    """What an injected detector returns: a result and its serialized size, or a failure reason."""

    result: object = None
    size: int = 0
    failure: str = None
    timings: dict = None


def _locked(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapper


class Coordinator:
    """Public transitions run under `self.lock` (reentrant). The detector call never does.
    `on_notify(waiter)` is called under the lock each time a waiter's notice is set."""

    def __init__(self, *, clock, workers, max_pending, waiter_limit, dedup_max_keys, cache_max_entries,
                 cache_max_bytes, gate=None, guard=None, detector=None, emit=None, on_notify=None):
        self.lock = threading.RLock()
        self.on_notify = on_notify
        self.clock, self.workers, self.max_pending = clock, workers, max_pending
        self.waiter_limit = waiter_limit
        self.gate = gate
        self.guard = guard or CommonGuard()
        self.detector = detector
        self._emit = emit
        self.ledger = DedupLedger(dedup_max_keys)
        self.cache = ResultCache(cache_max_entries, cache_max_bytes)
        self.queue = BoundedFifo(workers + max_pending)
        self.active = 0
        self.dispatch_count = {}
        self._pipeline = {}

    @property
    def pending(self):
        return len(self.queue)

    def _guard_reserve(self, key, t):
        refusal = self.guard.reserve(key, t) if self.guard.timed else self.guard.reserve(key)
        self._guard_event(key, "reserve" if refusal is None else "refuse", t, refusal)
        return refusal

    def _guard_recheck(self, key, t):
        refusal = self.guard.recheck(key, t) if self.guard.timed else self.guard.recheck(key)
        self._guard_event(key, "recheck" if refusal is None else "recheck_refuse", t, refusal)
        return refusal

    def _guard_release(self, key, t):
        self.guard.release(key)
        self._guard_event(key, "release", t)

    def _guard_event(self, key, action, t, reason=None):
        if self.guard.timed:
            self.emit("guard", request_id=key[1].hex(), guard=self.guard.name, action=action,
                      reason=None if reason is None else reason_name(reason), decision_ns=t, **self.guard.detail())

    def emit(self, event_type, **fields):
        if self._emit:
            self._emit(event_type, **fields)

    @property
    @_locked
    def drained(self):
        """True when nothing is queued or running."""
        return self.pending == 0 and self.active == 0

    @_locked
    def close_gate(self):
        """Close the run gate under the lock: later submissions get RUN_NOT_ACTIVE, queued work drains."""
        if self.gate is not None:
            self.gate.close()

    # Admission ---------------------------------------------------------------------------------

    @_locked
    def submit(self, sub, w, *, t_in, rpc_remaining_ns=None, remaining_validity_ns=None, ingress_active=None,
               jpeg_bytes=None):
        """Admit one submission. `t_in` is the caller's entry clock read and `w` the waiter deadline
        computed from it (w = t_in + min(remaining validity, RPC time remaining)). `t_in` is traced as
        `entry_ns`; admission itself uses a fresh read under the lock. New and attach rows refuse when t >= w."""
        if sub.attempt not in (1, 2):
            raise ValueError("attempt must be 1 or 2")
        self._pipeline = dict(rpc_remaining_ns=rpc_remaining_ns, remaining_validity_ns=remaining_validity_ns,
                              ingress_active=ingress_active, jpeg_bytes=jpeg_bytes, entry_ns=t_in)
        t = self.clock()
        self._housekeep(t)
        key = sub.key
        entry = self.ledger.get(key)
        if self.gate is not None and not self.gate.is_active(sub.run_id):
            return self._refuse(sub, t, w, entry, "RUN_NOT_ACTIVE", "refuse")
        if entry is None:
            return self._admit_new(sub, t, w)
        if (entry.observation_id != sub.observation_id or entry.jpeg_sha256 != sub.jpeg_sha256
                or entry.model_sha256 != sub.model_sha256):
            return self._refuse(sub, t, w, entry, "IDENTITY_CONFLICT", "conflict")
        reuse = sub.attempt in entry.attempts_seen
        entry.attempts_seen.add(sub.attempt)
        state = entry.state
        if state in (QUEUED, RUNNING):
            if t >= entry.expiry or t >= w:
                return self._refuse(sub, t, w, entry, "REQUEST_EXPIRED", "refuse", reuse)
            if len(entry.waiters) >= self.waiter_limit:
                return self._refuse(sub, t, w, entry, "DEDUP_LIMIT", "refuse", reuse)
            waiter = Waiter(entry, sub.attempt, w, created=False)
            entry.waiters.append(waiter)
            self._admission_event("attach", sub, t, w, entry, reuse=reuse)
            return Admission("attach", waiter=waiter)
        if state in (SUCCEEDED, SUCCEEDED_EVICTED) and t >= entry.expiry:
            return self._refuse(sub, t, w, entry, "REQUEST_EXPIRED", "refuse", reuse)
        if state == SUCCEEDED:
            if t >= w:
                return self._refuse(sub, t, w, entry, "REQUEST_EXPIRED", "refuse", reuse)
            self._admission_event("replay", sub, t, w, entry, reuse=reuse)
            return Admission("replay", disposition=REPLAYED, origin=entry.origin, result=entry.result,
                             send_check_ns=t, work_expiry_ns=entry.expiry)
        if state == SUCCEEDED_EVICTED:
            return self._refuse(sub, t, w, entry, "PRIOR_WORK_CLOSED", "refuse", reuse)
        return self._refuse(sub, t, w, entry, entry.close_reason, "refuse", reuse)

    def _admit_new(self, sub, t, w):
        if t >= w:
            return self._refuse(sub, t, w, None, "REQUEST_EXPIRED", "refuse")
        if self.ledger.full:
            return self._refuse(sub, t, w, None, "DEDUP_LIMIT", "refuse")
        if self.pending + self.active >= self.workers + self.max_pending:
            reason = "WORKER_CAPACITY" if self.max_pending == 0 else "QUEUE_LIMIT"
            return self._refuse(sub, t, w, None, reason, "refuse")
        refusal = self._guard_reserve(sub.key, t)
        if refusal is not None:
            return self._refuse(sub, t, w, None, reason_name(refusal), "refuse")
        entry = Entry(sub.key, sub.observation_id, sub.jpeg_sha256, sub.model_sha256, expiry=w,
                      origin=sub.attempt, jpeg=sub.jpeg, enqueue_ns=t, attempts_seen={sub.attempt})
        waiter = Waiter(entry, sub.attempt, w, created=True)
        entry.waiters.append(waiter)
        self.ledger.add(entry)
        self.queue.push(entry)
        self.emit("queue", request_id=sub.request_id.hex(), action="enqueue", pending=self.pending,
                  active=self.active, work_expiry_ns=entry.expiry)
        self._admission_event("accept", sub, t, w, entry)
        return Admission("accept", waiter=waiter)

    def _refuse(self, sub, t, w, entry, reason, action, reuse=False):
        self._admission_event(action, sub, t, w, entry, reason=reason, reuse=reuse)
        return Admission(action, reason=reason)

    def _admission_event(self, action, sub, t, w, entry, reason=None, reuse=False):
        status = "OK" if reason is None else status_for(reason).name
        self.emit("admission", request_id=sub.request_id.hex(), attempt_number=sub.attempt,
                  observation_id=sub.observation_id, action=action, status=status, failure_reason=reason,
                  waiter_deadline_ns=w, work_expiry_ns=None if entry is None else entry.expiry,
                  pending=self.pending, active=self.active, ledger_keys=len(self.ledger),
                  live_waiters=0 if entry is None else len(entry.waiters), attempt_reuse=reuse,
                  **self._pipeline)

    # Worker ------------------------------------------------------------------------------------

    @_locked
    def pop_for_dispatch(self):
        """Worker steps 1 to 4. Returns Work for the first dispatchable head, or None when the queue
        holds nothing dispatchable. Expired and guard-refused heads close without dispatch."""
        while len(self.queue):
            t = self.clock()
            self._housekeep(t)
            entry = self.queue.pop()
            request_id = entry.key[1].hex()
            if t >= entry.expiry:
                self._close(entry, "REQUEST_EXPIRED")
                self._guard_release(entry.key, t)
                self.emit("queue", request_id=request_id, action="expire", reason="REQUEST_EXPIRED",
                          pending=self.pending, active=self.active, work_expiry_ns=entry.expiry)
                continue
            refusal = self._guard_recheck(entry.key, t)
            if refusal is not None:
                refusal = reason_name(refusal)
                self._close(entry, refusal)
                self._guard_release(entry.key, t)
                self.emit("queue", request_id=request_id, action="guard_refuse", reason=refusal,
                          pending=self.pending, active=self.active, work_expiry_ns=entry.expiry)
                continue
            entry.state, entry.dispatch_ns = RUNNING, t
            self.guard.on_dispatch(entry.key, t)
            self._guard_event(entry.key, "dispatch", t)
            self.active += 1
            self.dispatch_count[entry.key] = self.dispatch_count.get(entry.key, 0) + 1
            self.emit("dispatch", request_id=request_id, origin_attempt_number=entry.origin,
                      queue_wait_ns=t - entry.enqueue_ns, pending=self.pending, active=self.active,
                      guard=self.guard.name)
            return Work(entry.key, entry.jpeg, entry.origin, t, entry.expiry, entry.observation_id)
        return None

    @_locked
    def complete(self, key, physical_done_ns, result=None, size=0, failure=None, timings=None,
                 fault_delay_ns=None):
        """Worker steps 6 to 9. `physical_done_ns` was read when the detector and output validation
        returned. Any injected publication delay has already elapsed, so the publication check reads
        the clock here. `failure` is INVALID_IMAGE, WORK_EXECUTION_FAILED or None."""
        entry = self.ledger.get(key)
        if entry is None or entry.state != RUNNING:
            raise ValueError("no running entry for this key")
        if physical_done_ns < entry.dispatch_ns:
            raise ValueError("physical completion precedes dispatch")
        self.active -= 1
        self.guard.charge(key, entry.dispatch_ns, physical_done_ns)
        self._guard_event(key, "charge", physical_done_ns)
        t = self.clock()
        self._housekeep(t)
        publish_check = None
        published = False
        if failure is not None:
            failure = reason_name(failure)
            self._close(entry, failure)
            outcome, reason = "failed", failure
        elif physical_done_ns < entry.expiry:
            publish_check = t
            if t < entry.expiry:
                published = self._publish(entry, result, size)
                outcome, reason = "succeeded", None
            else:
                self._close(entry, "REQUEST_EXPIRED")
                outcome, reason = "expired", "REQUEST_EXPIRED"
        else:
            self._close(entry, "REQUEST_EXPIRED")
            outcome, reason = "expired", "REQUEST_EXPIRED"
        self.emit("work_end", request_id=key[1].hex(), dispatch_ns=entry.dispatch_ns,
                  physical_done_ns=physical_done_ns, service_ns=physical_done_ns - entry.dispatch_ns,
                  outcome=outcome, reason=reason, publish_check_ns=publish_check, cache_published=published,
                  work_expiry_ns=entry.expiry, live_waiters=len(entry.waiters), fault_delay_ns=fault_delay_ns,
                  **(timings or {}))

    def step_worker(self, before_publish=None):
        """Run one dispatchable item end to end using the injected detector. Test and runtime driver."""
        work = self.pop_for_dispatch()
        if work is None:
            return None
        try:
            outcome = self.detector(work)
        except Exception:
            outcome = WorkOutcome(failure="WORK_EXECUTION_FAILED")
        done = self.clock()
        if before_publish is not None:
            before_publish(work)
        self.complete(work.key, done, outcome.result, outcome.size, outcome.failure, outcome.timings)
        return work

    # Waiters -----------------------------------------------------------------------------------

    @_locked
    def check_send(self, waiter, context_active=True):
        """Resolve a notified waiter. Returns None when no notification has arrived yet."""
        if not waiter.live:
            raise ValueError("waiter already finished")
        if waiter.notice is None:
            return None
        t = self.clock()
        self._housekeep(t)
        entry = waiter.entry
        self._finish(waiter)
        if waiter.notice == "closed":
            outcome = "expired" if waiter.reason == "REQUEST_EXPIRED" else "refused"
            return self._send(waiter, t, False, outcome, waiter.reason)
        if t >= entry.expiry:
            return self._send(waiter, t, False, "expired", "REQUEST_EXPIRED")
        if t >= waiter.deadline:
            return self._send(waiter, t, False, "deadline", "REQUEST_EXPIRED")
        if not context_active:
            return self._send(waiter, t, False, "cancelled", "CALL_CANCELLED")
        disposition = EXECUTED if waiter.created else ATTACHED
        return self._send(waiter, t, True, "sent_ok", None, disposition, entry.origin, waiter.result)

    @_locked
    def leave(self, waiter, cause):
        """Remove only this waiter. `cause` is "deadline" (its own deadline passed) or "cancelled"."""
        if cause not in ("deadline", "cancelled"):
            raise ValueError("cause must be deadline or cancelled")
        if not waiter.live:
            raise ValueError("waiter already finished")
        t = self.clock()
        self._finish(waiter)
        reason = "REQUEST_EXPIRED" if cause == "deadline" else "CALL_CANCELLED"
        return self._send(waiter, t, False, cause, reason)

    def _finish(self, waiter):
        waiter.live = False
        waiter.entry.waiters.remove(waiter)

    def _send(self, waiter, t, ok, outcome, reason, disposition=None, origin=None, result=None):
        return SendOutcome(ok, outcome, reason, disposition, origin, result, send_check_ns=t,
                           waiter_deadline_ns=waiter.deadline, work_expiry_ns=waiter.entry.expiry)

    # Internals ---------------------------------------------------------------------------------

    def _notify(self, waiter):
        waiter.event.set()
        if self.on_notify:
            self.on_notify(waiter)

    def _close(self, entry, reason):
        entry.state, entry.close_reason = CLOSED, reason
        entry.result, entry.jpeg = None, None
        for waiter in entry.waiters:
            waiter.notice, waiter.reason = "closed", reason
            self._notify(waiter)

    def _publish(self, entry, result, size):
        entry.state, entry.result, entry.size, entry.jpeg = SUCCEEDED, result, size, None
        for waiter in entry.waiters:
            waiter.notice, waiter.result = "success", result
            self._notify(waiter)
        retained, evicted = self.cache.insert(entry.key, size)
        if not retained:
            self._evict(entry, "evict")
        for key in evicted:
            self._evict(self.ledger.get(key), "evict")
        return retained and entry.key in self.cache

    def _evict(self, entry, action):
        entry.state, entry.result = SUCCEEDED_EVICTED, None
        self.emit("cache", request_id=entry.key[1].hex(), action=action, entries=len(self.cache),
                  bytes=self.cache.bytes)

    def _housekeep(self, t):
        """Retention ends at E: drop cached results at the first operation with t >= E."""
        for key in [key for key in self.cache._sizes if t >= self.ledger.get(key).expiry]:
            self.cache.drop(key)
            self._evict(self.ledger.get(key), "expire")
