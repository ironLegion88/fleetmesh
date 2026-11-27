"""Pi requester state machine (Week 2): offers, local lane, reserve, retry gate, fallback and commit.

Pure logic over an injected clock, transport, validator, local executor and sleep. All times are integer
ns on the Pi monotonic clock; the module never reads wall time. The threaded runtime (requester.py) drives
`offer`, `handle` and `step_local`; tests drive them directly with a fake clock.

Reserve rule (review decision A8): in `remote-fallback` mode, while a fallback is feasible,
reserve_dispatch(t) = local_reserve(t) + HANDOFF_ESTIMATE, otherwise 0; W = C - reserve_dispatch.
The fallback recheck is the unchanged `t + local_reserve(t) < C` and the retry gate uses the same W.
"""

from collections import deque
from dataclasses import asdict, dataclass, is_dataclass
import threading

MODES = ("local", "remote", "remote-fallback")
TERMINAL_REASONS = (
    "SUCCESS", "REQUESTER_OVERFLOW", "LOCAL_QUEUE_LIMIT", "CUTOFF_PASSED", "LOCAL_EXPIRED",
    "LOCAL_EXECUTION_FAILED", "CALLER_WAIT_EXHAUSTED", "REMOTE_FAILED", "FALLBACK_INFEASIBLE",
    "INVALID_RESULT", "LATE_DEADLINE", "LATE_FRESHNESS")


class RoutePolicy:
    """Week 2: the route is fixed per run. Week 3 replaces `initial` with the estimator."""

    def __init__(self, mode):
        if mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")
        self.mode = mode

    def initial(self, obs=None):
        return "local" if self.mode == "local" else "remote"

    @property
    def fallback_allowed(self):
        return self.mode == "remote-fallback"


def plain_detections(detections):
    """Detections as JSON-ready dicts (remote ones are already dicts, local ones dataclasses); None if opaque."""
    plain = [d if isinstance(d, dict) else asdict(d) if is_dataclass(d) and not isinstance(d, type) else None
             for d in detections]
    return None if None in plain else plain


@dataclass(frozen=True)
class Candidate:
    route: str                  # "remote" or "local"
    attempt: int                # remote attempt number, 1 for local
    model: str
    detections: tuple = ()
    error: str = None           # a failed validation, None when valid


@dataclass(frozen=True)
class CommitResult:
    outcome: str                # committed, late, invalid, trace_only
    reason: str = None
    commit_check_ns: int = None
    final: bool = False         # this call set the observation's terminal state

    @property
    def committed(self):
        return self.outcome == "committed"


class Observation:
    """R, D, F, C and the single commit. All state changes happen under `lock`."""

    def __init__(self, *, index, observation_id, request_id, jpeg, release_ns, deadline_ns, freshness_ns, clock):
        self.index, self.observation_id, self.request_id, self.jpeg = index, observation_id, request_id, jpeg
        self.release_ns = release_ns
        self.deadline = release_ns + deadline_ns            # D
        self.freshness = release_ns + freshness_ns          # F
        self.cutoff_ns = min(self.deadline, self.freshness)  # C
        self.clock = clock
        self.lock = threading.Lock()
        self.handled_ns = None
        self.terminal = None        # (outcome, reason, terminal_ns) once set
        self.winner = None
        self.enqueue_ns = None
        self.retry_used = self.fallback_used = False
        self.last_remote_status = self.last_remote_reason = None

    @property
    def request_hex(self):
        return self.request_id.hex()

    @property
    def done(self):
        return self.terminal is not None

    def commit(self, candidate):
        """Validate, read t_c, commit iff nothing is final and t_c < C. Otherwise late, or trace-only."""
        with self.lock:
            if self.terminal is not None:
                return CommitResult("trace_only")
            if candidate.error is not None:
                return CommitResult("invalid", candidate.error)
            t_c = self.clock()
            if t_c < self.cutoff_ns:
                self.winner = candidate
                self.terminal = ("success", "SUCCESS", t_c)
                return CommitResult("committed", None, t_c, True)
            reason = "LATE_DEADLINE" if t_c >= self.deadline else "LATE_FRESHNESS"
            self.terminal = ("late", reason, t_c)
            return CommitResult("late", reason, t_c, True)

    def terminate(self, outcome, reason):
        """Set a non-commit terminal state. Returns True only for the first terminal state."""
        with self.lock:
            if self.terminal is not None:
                return False
            self.terminal = (outcome, reason, self.clock())
            return True


class LocalLane:
    """Bounded FIFO with `workers` slots. A running item holds its slot until `done`."""

    def __init__(self, workers, max_pending):
        self.workers, self.max_pending = workers, max_pending
        self._queue = deque()
        self.active = 0
        self._lock = threading.Lock()

    def counts(self):
        with self._lock:
            return len(self._queue), self.active

    @property
    def has_capacity(self):
        with self._lock:
            return len(self._queue) + self.active < self.workers + self.max_pending

    def offer(self, item):
        with self._lock:
            if len(self._queue) + self.active >= self.workers + self.max_pending:
                return False
            self._queue.append(item)
            return True

    def pop(self):
        with self._lock:
            if not self._queue:
                return None
            self.active += 1
            return self._queue.popleft()

    def done(self):
        with self._lock:
            self.active -= 1


class Requester:
    """Offer, route, retry, fallback and terminal bookkeeping for one run.

    transport.attempt(obs, k, timeout_ns=, remaining_validity_ns=, wait_for_ready=) returns an object with
    `outcome` (status, status_source, failure_reason, detail_flags), `response`, `start_ns`, `end_ns`,
    `request_proto_bytes`, `response_proto_bytes`, and optionally `disposition` (name) and `origin_attempt`. validate(response, obs, k) returns detections or raises
    ValueError. executor(obs) returns local detections or raises.
    """

    def __init__(self, config, mode, *, clock, emit, transport=None, validate=None, executor=None,
                 sleep=None, faults=None, model_name="tiny", policy=None, on_local_ready=None):
        self.config, self.mode = config, mode
        self.policy = policy or RoutePolicy(mode)
        self.clock, self.emit, self.transport = clock, emit, transport
        self.validate, self.executor, self.sleep = validate, executor, sleep or (lambda ns: None)
        self.faults, self.model_name = faults, model_name
        self.on_local_ready = on_local_ready
        self.lane = LocalLane(config.local_workers, config.local_max_pending)
        self._lock = threading.Condition()
        self._in_flight = 0
        self.counters = {}

    # Decisions ---------------------------------------------------------------------------------

    def local_reserve(self, t):
        pending, active = self.lane.counts()
        waves = -(-(pending + active + 1) // self.config.local_workers)
        return waves * self.config.local_service_estimate_ns + self.config.validation_estimate_ns

    def fallback_feasible(self, t, obs):
        return self.lane.has_capacity and t + self.local_reserve(t) < obs.cutoff_ns

    def reserve_dispatch(self, t, obs):
        if not self.policy.fallback_allowed or not self.fallback_feasible(t, obs):
            return 0
        return self.local_reserve(t) + self.config.handoff_estimate_ns

    def retry_fits(self, t, obs):
        return t + self.config.remote_attempt_estimate_ns < obs.cutoff_ns - self.reserve_dispatch(t, obs)

    # Offer -------------------------------------------------------------------------------------

    def new_observation(self, *, index, observation_id, request_id, jpeg, release_ns):
        return Observation(index=index, observation_id=observation_id, request_id=request_id, jpeg=jpeg,
                           release_ns=release_ns, deadline_ns=self.config.deadline_ns,
                           freshness_ns=self.config.freshness_ns, clock=self.clock)

    def offer(self, obs, jpeg_sha256=None):
        """Emit `offer`. Returns True when admitted for routing, False when overflowed (terminal emitted)."""
        obs.handled_ns = self.clock()
        with self._lock:
            in_flight = self._in_flight
            overflow = in_flight >= self.config.inflight_cap
            self._in_flight += 1        # balanced by this observation's one terminal
        self.emit("offer", request_id=obs.request_hex, observation_id=obs.observation_id,
                  jpeg_sha256=jpeg_sha256, schedule_index=obs.index, release_ns=obs.release_ns,
                  deadline_ns=obs.deadline, freshness_ns=obs.freshness, cutoff_ns=obs.cutoff_ns,
                  handled_ns=obs.handled_ns, in_flight=in_flight)
        if overflow:
            self._finish(obs, "failed", "REQUESTER_OVERFLOW")
            return False
        return True

    @property
    def in_flight(self):
        with self._lock:
            return self._in_flight

    def wait_idle(self, timeout_s=None):
        with self._lock:
            return self._lock.wait_for(lambda: self._in_flight == 0, timeout_s)

    # Routing -----------------------------------------------------------------------------------

    def handle(self, obs):
        """Start the observation's route. Returns when the remote route ended or a local item is queued."""
        if self.policy.initial(obs) == "local":
            self._enqueue_local(obs, "initial", "CUTOFF_PASSED", "LOCAL_QUEUE_LIMIT")
        else:
            self._remote_route(obs)

    def _placement(self, obs, phase, decision, reason=None, reserve=None, wait=None):
        pending, active = self.lane.counts()
        self.emit("placement", request_id=obs.request_hex, phase=phase, decision=decision, reason=reason,
                  reserve_ns=reserve, caller_wait_ns=wait,
                  remote_estimate_ns=None if decision == "local" else self.config.remote_attempt_estimate_ns,
                  local_pending=pending, local_active=active, estimate_source="fixed",
                  channel_state=self.transport.channel_state() if self.transport is not None
                  and hasattr(self.transport, "channel_state") else None)

    def _remote_route(self, obs):
        skipped = invalid = False
        for k in (1, 2):
            phase = "initial" if k == 1 else "retry"
            t_s = self.clock()
            reserve = self.reserve_dispatch(t_s, obs)
            timeout = obs.cutoff_ns - reserve - t_s
            if timeout <= 0:
                self._placement(obs, phase, "skip", "CALLER_WAIT_EXHAUSTED", reserve, timeout)
                skipped = k == 1
                break
            validity = obs.cutoff_ns - t_s
            wait_for_ready = k == 2
            self._placement(obs, phase, "remote", None, reserve, timeout)
            if k == 2:
                obs.retry_used = True
            sizer = getattr(self.transport, "request_size", None)
            self.emit("rpc_start", request_id=obs.request_hex, attempt_number=k, wait_for_ready=wait_for_ready,
                      timeout_ns=timeout, remaining_validity_ns=validity,
                      request_proto_bytes=sizer(obs, k, validity) if sizer else None)
            attempt = self.transport.attempt(obs, k, timeout_ns=timeout, remaining_validity_ns=validity,
                                             wait_for_ready=wait_for_ready)
            outcome = attempt.outcome
            disposition, origin = getattr(attempt, "disposition", None), getattr(attempt, "origin_attempt", None)
            self.emit("rpc_end", request_id=obs.request_hex, attempt_number=k, status=outcome.status,
                      status_source=outcome.status_source, failure_reason=outcome.failure_reason,
                      detail_flags=list(outcome.detail_flags) or None, disposition=disposition,
                      origin_attempt_number=origin, response_proto_bytes=attempt.response_proto_bytes,
                      rpc_ns=attempt.end_ns - attempt.start_ns)
            obs.last_remote_status, obs.last_remote_reason = outcome.status, outcome.failure_reason
            if outcome.status == "OK":
                if self._deliver_remote(obs, k, attempt):
                    return
                invalid = True
                break
            if k == 1 and outcome.status == "UNAVAILABLE" and not obs.done:
                if self.retry_fits(self.clock(), obs):
                    continue
                self._placement(obs, "retry", "skip", "RETRY_NOT_FIT")
            break
        self._after_remote_failure(obs, skipped, invalid)

    def _deliver_remote(self, obs, k, attempt):
        """Validate and commit an OK response. Returns True when the response was valid (final or trace-only)."""
        start = self.clock()
        try:
            detections = tuple(self.validate(attempt.response, obs, k))
            error = None
        except ValueError as exc:
            detections, error = (), str(exc)
        validation_ns = self.clock() - start
        self._commit(obs, Candidate("remote", k, self.model_name, detections, error), validation_ns)
        return error is None

    def _commit(self, obs, candidate, validation_ns):
        delay = (self.faults.delay_ns("before_commit_delay", request_id=obs.request_hex,
                                      schedule_index=obs.index, observation_id=obs.observation_id)
                 if self.faults else 0)
        if delay:
            self.sleep(delay)
        result = obs.commit(candidate)
        outcome = {"committed": "valid", "trace_only": "valid", "late": "late", "invalid": "invalid"}[result.outcome]
        self.emit("result_validation", request_id=obs.request_hex, route=candidate.route,
                  attempt_number=candidate.attempt, outcome=outcome, error=candidate.error,
                  validation_ns=validation_ns, commit_check_ns=result.commit_check_ns,
                  cutoff_ns=obs.cutoff_ns, committed=result.committed)
        if result.final:
            self._emit_terminal(obs)
        return result

    def _after_remote_failure(self, obs, skipped, invalid):
        if obs.done:
            return
        if not self.policy.fallback_allowed:
            reason = "CALLER_WAIT_EXHAUSTED" if skipped else "INVALID_RESULT" if invalid else "REMOTE_FAILED"
            self._finish(obs, "failed", reason)
            return
        t = self.clock()
        if self.fallback_feasible(t, obs):
            obs.fallback_used = True
            self._enqueue_local(obs, "fallback", "FALLBACK_INFEASIBLE", "FALLBACK_INFEASIBLE")
        else:
            self._placement(obs, "fallback", "skip", "FALLBACK_INFEASIBLE", self.local_reserve(t))
            self._finish(obs, "failed", "FALLBACK_INFEASIBLE")

    # Local lane --------------------------------------------------------------------------------

    def _enqueue_local(self, obs, phase, passed_reason, full_reason):
        t = self.clock()
        obs.enqueue_ns = t          # before the offer: a worker may pop the item at once
        pending, active = self.lane.counts()
        refusal = passed_reason if t >= obs.cutoff_ns else None
        if refusal is None and not self.lane.offer(obs):
            refusal = full_reason
        if refusal is not None:
            self.emit("queue", request_id=obs.request_hex, action="refuse", reason=refusal, pending=pending,
                      active=active, work_expiry_ns=obs.cutoff_ns)
            self._finish(obs, "failed", refusal)
            return
        self._placement(obs, phase, "local", None, 0)
        pending, active = self.lane.counts()
        self.emit("queue", request_id=obs.request_hex, action="enqueue", pending=pending, active=active,
                  work_expiry_ns=obs.cutoff_ns)
        if self.on_local_ready:
            self.on_local_ready()

    def step_local(self):
        """Run one queued local item. Returns False when the lane is empty."""
        obs = self.lane.pop()
        if obs is None:
            return False
        try:
            t = self.clock()
            if t >= obs.cutoff_ns:
                pending, active = self.lane.counts()
                self.emit("queue", request_id=obs.request_hex, action="expire", reason="LOCAL_EXPIRED",
                          pending=pending, active=active, work_expiry_ns=obs.cutoff_ns)
                self._finish(obs, "failed", "LOCAL_EXPIRED")
                return True
            pending, active = self.lane.counts()
            self.emit("dispatch", request_id=obs.request_hex, origin_attempt_number=1,
                      queue_wait_ns=t - obs.enqueue_ns, pending=pending, active=active, guard="none")
            delay = 0
            try:
                detections = tuple(self.executor(obs))
                delay = (self.faults.delay_ns("extend_local_service", request_id=obs.request_hex,
                                              schedule_index=obs.index, observation_id=obs.observation_id)
                         if self.faults else 0)
                if delay:
                    self.sleep(delay)
                failure = None
            except Exception:
                failure = "LOCAL_EXECUTION_FAILED"
            done = self.clock()
            self.emit("work_end", request_id=obs.request_hex, dispatch_ns=t, physical_done_ns=done,
                      service_ns=done - t, outcome="failed" if failure else "succeeded", reason=failure,
                      work_expiry_ns=obs.cutoff_ns, fault_delay_ns=delay or None)
            if failure:
                self._finish(obs, "failed", failure)
                return True
        finally:
            self.lane.done()
        self._commit(obs, Candidate("local", 1, self.model_name, detections), 0)
        return True

    # Terminal ----------------------------------------------------------------------------------

    def fail(self, obs, reason):
        """Runtime safety net: end an observation whose route raised unexpectedly."""
        self._finish(obs, "failed", reason)

    def _finish(self, obs, outcome, reason):
        if obs.terminate(outcome, reason):
            self._emit_terminal(obs)

    def _emit_terminal(self, obs):
        outcome, reason, terminal_ns = obs.terminal
        winner = obs.winner
        self.emit("app_terminal", request_id=obs.request_hex, observation_id=obs.observation_id, outcome=outcome,
                  reason=reason, terminal_ns=terminal_ns, cutoff_ns=obs.cutoff_ns,
                  latency_ns=terminal_ns - obs.release_ns,
                  winner_route=None if winner is None else winner.route,
                  winner_attempt=None if winner is None else winner.attempt,
                  winner_model=None if winner is None else winner.model, retry_used=obs.retry_used,
                  fallback_used=obs.fallback_used, last_remote_status=obs.last_remote_status,
                  last_remote_reason=obs.last_remote_reason,
                  winner_detections=None if winner is None else plain_detections(winner.detections))
        with self._lock:
            self.counters[reason] = self.counters.get(reason, 0) + 1
            self._in_flight -= 1
            self._lock.notify_all()

