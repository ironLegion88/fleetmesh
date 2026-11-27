"""Week 3 Pi policy engine: reply-timing tracker, route-cost estimator and the B0-B5 placement rules.

Pure logic over plain numbers. All times are integer ns on the Pi monotonic clock. Policies see a read-only
`RouteView` built by the requester at a fresh `t` and return a `Placement`; the retry gate, reserve, fallback,
commit and terminal machinery stay in requester_core. Every setting arrives through policy_config and the
runtime profile; nothing here is frozen. `seq-nano` and `par-nano` are separate fallback variants, not part of
the six-policy comparison.
"""

from bisect import insort
from dataclasses import dataclass, field
import threading

POLICY_NAMES = ("B0", "B1", "B2", "B3", "B4", "B5")
VARIANT_NAMES = ("seq-nano", "par-nano")
ALL_POLICIES = POLICY_NAMES + VARIANT_NAMES
SOURCES = ("recent", "stale", "missing")


def local_completion_estimate(pending, active, workers, service_ns, validation_ns):
    """ceil((pending + active + 1) / workers) service waves plus validation (the local queue state)."""
    return -(-(pending + active + 1) // workers) * service_ns + validation_ns


def nearest_rank(values, permille):
    """sorted(x)[ceil(q * n / 1000) - 1] with q in 1..1000 (1000 is the maximum)."""
    ordered = sorted(values)
    return ordered[-(-permille * len(ordered) // 1000) - 1]


@dataclass(frozen=True)
class RemoteEstimate:
    reply_ns: int
    remote_ns: int
    source: str                 # recent, stale (OK samples exist but too few fresh) or missing
    age_ns: int = None          # t minus the newest OK reply end, absent when missing
    samples: int = 0            # fresh samples used


class ReplyTimingTracker:
    """Recent OK reply timings measured on the Pi: (end_ns, rpc_ns). Thread-safe, tolerant of late arrivals."""

    def __init__(self, window, min_samples, quantile_permille, stale_ns):
        if not (1 <= min_samples <= window and 1 <= quantile_permille <= 1000 and stale_ns >= 1):
            raise ValueError("invalid tracker settings")
        self.window, self.min_samples = window, min_samples
        self.quantile_permille, self.stale_ns = quantile_permille, stale_ns
        self._samples = []              # sorted by end_ns, newest `window` kept
        self._lock = threading.Lock()

    def record(self, end_ns, rpc_ns):
        with self._lock:
            insort(self._samples, (end_ns, rpc_ns))
            del self._samples[:-self.window]

    def snapshot(self, t):
        """(reply_ns or None, source, age_ns or None, fresh sample count) at time t."""
        with self._lock:
            samples = list(self._samples)
        if not samples:
            return None, "missing", None, 0
        age = max(0, t - samples[-1][0])
        fresh = [rpc for end, rpc in samples if t - end < self.stale_ns]   # strict: age == stale is stale
        if len(fresh) < self.min_samples:
            return None, "stale", age, len(fresh)
        return nearest_rank(fresh, self.quantile_permille), "recent", age, len(fresh)


class RouteCostEstimator:
    """Calibrated profiles + the Pi lane state + recent Jetson reply timings, conservative when stale."""

    def __init__(self, tracker, *, local_service_ns, validation_ns, local_workers, remote_attempt_estimate_ns):
        self.tracker, self.local_service_ns, self.validation_ns = tracker, local_service_ns, validation_ns
        self.local_workers, self.remote_attempt_estimate_ns = local_workers, remote_attempt_estimate_ns

    def local_estimate(self, pending, active):
        return local_completion_estimate(pending, active, self.local_workers, self.local_service_ns,
                                         self.validation_ns)

    def remote_estimate(self, t):
        reply, source, age, samples = self.tracker.snapshot(t)
        if reply is None:
            reply = self.remote_attempt_estimate_ns        # conservative calibrated value
        return RemoteEstimate(reply, reply + self.validation_ns, source, age, samples)

    def record_reply(self, end_ns, rpc_ns):
        self.tracker.record(end_ns, rpc_ns)


@dataclass(frozen=True)
class RouteView:
    t: int
    cutoff_ns: int
    lane_pending: int
    lane_active: int
    lane_has_capacity: bool
    local_estimate_ns: int
    reply_estimate_ns: int
    remote_estimate_ns: int
    estimate_source: str
    estimate_age_ns: int
    feedback_samples: int
    reserve_ns: int
    remote_available: bool

    @property
    def caller_wait_ns(self):
        return self.cutoff_ns - self.reserve_ns - self.t

    def local_base(self):
        """None when base-eligible, else the exclusion reason."""
        if self.t >= self.cutoff_ns:
            return "CUTOFF_PASSED"
        return None if self.lane_has_capacity else "LOCAL_QUEUE_LIMIT"

    def remote_base(self):
        if not self.remote_available:
            return "REMOTE_UNAVAILABLE"
        return None if self.caller_wait_ns > 0 else "CALLER_WAIT_EXHAUSTED"

    def local_screen(self):
        return None if self.t + self.local_estimate_ns < self.cutoff_ns else "LOCAL_ESTIMATE_LATE"

    def remote_screen(self):
        # t + reply < C - reserve  <=>  reply < caller wait limit W
        return None if self.t + self.reply_estimate_ns < self.cutoff_ns - self.reserve_ns else "REMOTE_ESTIMATE_LATE"


@dataclass(frozen=True)
class Placement:
    decision: str                       # local, remote, parallel, skip
    reason: str = None
    eligible: tuple = ()
    excluded: dict = field(default_factory=dict)


def fastest(view, routes):
    """The route with the smaller completion estimate; a tie goes to local."""
    if "local" in routes and ("remote" not in routes or view.local_estimate_ns <= view.remote_estimate_ns):
        return "local"
    return "remote"


class Policy:
    name = rule = None
    guard = "common"
    fallback_allowed = parallel = False
    local_model = "tiny"

    @property
    def uses_reserve(self):
        return self.fallback_allowed

    def initial(self, view):
        raise NotImplementedError


class AlwaysLocal(Policy):          # B0
    name, rule, guard = "B0", "local-only", "none"

    def initial(self, view):
        return Placement("local", None, ("local",))


class AlwaysRemote(Policy):         # B1
    name, rule = "B1", "remote-only"

    def initial(self, view):
        return Placement("remote", None, ("remote",))


class _Screened:
    @staticmethod
    def candidates(view, screened):
        eligible, excluded = [], {}
        for route, base, screen in (("local", view.local_base(), view.local_screen),
                                    ("remote", view.remote_base(), view.remote_screen)):
            reason = base or (screen() if screened else None)
            if reason:
                excluded[route] = reason
            else:
                eligible.append(route)
        return eligible, excluded

    @classmethod
    def choose(cls, view, screened):
        eligible, excluded = cls.candidates(view, screened)
        if not eligible:
            return Placement("skip", "NO_FEASIBLE_ROUTE", (), excluded)
        return Placement(fastest(view, eligible), None, tuple(eligible), excluded)


class EstimatedFastest(Policy, _Screened):      # B2: no cutoff screen
    name, rule, fallback_allowed = "B2", "fastest", True

    def initial(self, view):
        return self.choose(view, False)


class SharedPlacement(Policy, _Screened):       # B3 and B4 share one requester rule; only the guard differs
    rule, fallback_allowed = "shared-placement", True

    def __init__(self, name, guard):
        self.name, self.guard = name, guard

    def initial(self, view):
        return self.choose(view, True)


class RemoteFirst(Policy):                      # B5
    name, rule, fallback_allowed = "B5", "remote-first", True

    def initial(self, view):
        excluded = {}
        reason = view.remote_base()
        if reason is None:
            return Placement("remote", None, ("remote",), excluded)
        excluded["remote"] = reason
        reason = view.local_base() or view.local_screen()
        if reason is None:
            return Placement("local", None, ("local",), excluded)
        excluded["local"] = reason
        return Placement("skip", "NO_FEASIBLE_ROUTE", (), excluded)


class SequentialNano(Policy):                   # remote Tiny first, one local Nano fallback (Week 2 mechanics)
    name, rule, fallback_allowed, local_model = "seq-nano", "remote-first-nano-fallback", True, "nano"

    def initial(self, view):
        return Placement("remote", None, ("remote",))


class ParallelNano(Policy):                     # immediate local Nano plus remote Tiny, first valid result wins
    name, rule, parallel, local_model = "par-nano", "parallel", True, "nano"

    def initial(self, view):
        eligible, excluded = [], {}
        for route, reason in (("local", view.local_base()), ("remote", view.remote_base())):
            if reason:
                excluded[route] = reason
            else:
                eligible.append(route)
        if not eligible:
            return Placement("skip", "NO_FEASIBLE_ROUTE", (), excluded)
        return Placement("parallel", None, tuple(eligible), excluded)


def make_policy(name):
    if name == "B0":
        return AlwaysLocal()
    if name == "B1":
        return AlwaysRemote()
    if name == "B2":
        return EstimatedFastest()
    if name == "B3":
        return SharedPlacement("B3", "fixed-allowance")
    if name == "B4":
        return SharedPlacement("B4", "foreground")
    if name == "B5":
        return RemoteFirst()
    if name == "seq-nano":
        return SequentialNano()
    if name == "par-nano":
        return ParallelNano()
    raise ValueError(f"policy must be one of {ALL_POLICIES}")


def make_estimator(estimator_config, requester_config, local_service_ns):
    tracker = ReplyTimingTracker(estimator_config.feedback_window, estimator_config.feedback_min_samples,
                                 estimator_config.feedback_quantile_permille, estimator_config.feedback_stale_ns)
    return RouteCostEstimator(tracker, local_service_ns=local_service_ns,
                              validation_ns=requester_config.validation_estimate_ns,
                              local_workers=requester_config.local_workers,
                              remote_attempt_estimate_ns=requester_config.remote_attempt_estimate_ns)
