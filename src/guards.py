"""Week 3 helper guards: B3 fixed rolling service-time allowance and B4 foreground-informed admission.

Guards plug into the coordinator's hooks (helper_admission.AdmissionGuard). They run under the coordinator
lock, receive its in-lock time `t`, and never block. All times are integer ns on the Jetson monotonic clock;
the foreground process shares that clock, so snapshots are compared with `t` directly. Every setting is a
placeholder loaded from the policy configuration; nothing is frozen.
"""

from collections import Counter, deque
import ipaddress
import json
import socket
import threading

from .helper_admission import AdmissionGuard

MAX_DATAGRAM = 2048
JOB_STATES = ("queued", "running")


class TrackingGuard(AdmissionGuard):
    """Borrowed-work view both guards need: queued keys with their reservation, active keys with their
    dispatch time, and completed charges `(physical_done_ns, service_ns)`."""

    timed = True

    def __init__(self, estimate_ns):
        self.estimate_ns = estimate_ns
        self.queued = {}                # key -> reserved service estimate
        self.active = {}                # key -> dispatch_ns
        self.charges = deque()          # (physical_done_ns, service_ns)
        self._detail = {}

    def detail(self):
        return dict(self._detail)

    def on_dispatch(self, key, dispatch_ns):
        self._detail = {"estimate_ns": self.estimate_ns}
        self.queued.pop(key, None)
        self.active[key] = dispatch_ns

    def charge(self, key, dispatch_ns, physical_done_ns):
        self.active.pop(key, None)
        service = physical_done_ns - dispatch_ns
        self.charges.append((physical_done_ns, service))
        self._detail = {"estimate_ns": self.estimate_ns, "service_ns": service,
                        "overrun_ns": max(0, service - self.estimate_ns)}

    def release(self, key):
        self._detail = {"estimate_ns": self.estimate_ns}
        self.queued.pop(key, None)


class FixedAllowanceGuard(TrackingGuard):
    """B3: reserved service estimates for queued and active work plus actual completed service in the window.

    usage(t) = sum(queued E) + sum(active max(E, t - dispatch)) + sum(service of charges with t - W < done <= t).
    Admission refuses FIXED_ALLOWANCE when usage(t) + E > A (equality is admitted). The dispatch recheck
    refuses when usage(t) > A, the key's own reservation already counted. `t` only grows under the lock, so
    charges at or before t - W are dropped for good."""

    name = "fixed-allowance"

    def __init__(self, *, window_ns, estimate_ns, allowance_ns):
        super().__init__(estimate_ns)
        self.window_ns, self.allowance_ns = window_ns, allowance_ns

    def usage(self, t):
        while self.charges and self.charges[0][0] <= t - self.window_ns:
            self.charges.popleft()
        total = len(self.queued) * self.estimate_ns
        total += sum(max(self.estimate_ns, t - dispatched) for dispatched in self.active.values())
        total += sum(service for done, service in self.charges if t - self.window_ns < done <= t)
        return total

    def _detail_for(self, usage):
        return {"usage_ns": usage, "allowance_ns": self.allowance_ns, "window_ns": self.window_ns,
                "estimate_ns": self.estimate_ns}

    def reserve(self, key, t):
        usage = self.usage(t)
        self._detail = self._detail_for(usage)
        if usage + self.estimate_ns > self.allowance_ns:
            return "FIXED_ALLOWANCE"
        self.queued[key] = self.estimate_ns
        return None

    def recheck(self, key, t):
        usage = self.usage(t)
        self._detail = self._detail_for(usage)
        return "FIXED_ALLOWANCE" if usage > self.allowance_ns else None

    def on_dispatch(self, key, dispatch_ns):
        super().on_dispatch(key, dispatch_ns)
        self._detail.update(allowance_ns=self.allowance_ns, window_ns=self.window_ns)

    def charge(self, key, dispatch_ns, physical_done_ns):
        super().charge(key, dispatch_ns, physical_done_ns)
        self._detail.update(allowance_ns=self.allowance_ns, window_ns=self.window_ns)


class ForegroundGuard(TrackingGuard):
    """B4: admit borrowed work only if the foreground still meets its deadlines on a serial timeline.

    committed(t) at admission = sum(queued E) + sum(active max(E - (t - dispatch), 0)); at dispatch only the
    active part (the candidate is the FIFO head). The cursor starts at t + committed + E + margin, with the
    candidate counted once, then walks the unfinished foreground jobs and the next release in release order:
    cursor = max(cursor, release) + remaining, and each job needs cursor < deadline. A missing snapshot or one
    whose age reaches the staleness threshold refuses STALE_FOREGROUND_STATE. The timeline is serial by
    design, so the guard is conservative where the device runs the two workloads concurrently."""

    name = "foreground"

    def __init__(self, receiver, *, estimate_ns, margin_ns, stale_ns, foreground_service_ns):
        super().__init__(estimate_ns)
        self.receiver, self.margin_ns, self.stale_ns = receiver, margin_ns, stale_ns
        self.foreground_service_ns = foreground_service_ns

    def _committed(self, t, include_queued):
        total = len(self.queued) * self.estimate_ns if include_queued else 0
        return total + sum(max(self.estimate_ns - (t - dispatched), 0) for dispatched in self.active.values())

    def _check(self, t, include_queued):
        snapshot = self.receiver.latest()
        committed = self._committed(t, include_queued)
        self._detail = {"estimate_ns": self.estimate_ns, "committed_ns": committed}
        age = None if snapshot is None else max(0, t - snapshot["sample_ns"])
        if snapshot is not None:
            self._detail.update(sample_ns=snapshot["sample_ns"], sample_age_ns=age,
                                fg_backlog=len(snapshot["jobs"]), snapshot_seq=snapshot["seq"])
        if snapshot is None or age >= self.stale_ns:
            return "STALE_FOREGROUND_STATE"
        jobs = [(job["release_ns"], job["deadline_ns"], job["remaining_ns"]) for job in snapshot["jobs"]]
        if snapshot["next_release_ns"] is not None:
            jobs.append((snapshot["next_release_ns"], snapshot["next_deadline_ns"], self.foreground_service_ns))
        cursor = t + committed + self.estimate_ns + self.margin_ns
        tightest = None
        for release, deadline, remaining in sorted(jobs):
            cursor = max(cursor, release) + remaining
            if cursor >= deadline:
                self._detail.update(binding_release_ns=release, binding_deadline_ns=deadline,
                                    deficit_ns=cursor - deadline)
                return "FOREGROUND_RISK"
            if tightest is None or deadline - cursor < tightest[0]:
                tightest = (deadline - cursor, release, deadline)
        if tightest is not None:
            self._detail.update(min_slack_ns=tightest[0], binding_release_ns=tightest[1],
                                binding_deadline_ns=tightest[2])
        return None

    def reserve(self, key, t):
        refusal = self._check(t, True)
        if refusal is None:
            self.queued[key] = self.estimate_ns
        return refusal

    def recheck(self, key, t):
        return self._check(t, False)


class ForegroundStateReceiver:
    """Latest foreground snapshot, fed by UDP datagrams on loopback (or directly through `accept`).

    A datagram is accepted only from a loopback source, within MAX_DATAGRAM bytes, well formed, carrying this
    host's `boot_id` (so both processes share one monotonic clock) and a `seq` above the last accepted one.
    Only the latest snapshot is kept; every drop is counted by reason."""

    def __init__(self, port, boot_id, host="127.0.0.1"):
        self.host, self.boot_id, self._requested_port = host, boot_id, port
        self.dropped = Counter()
        self._latest = None
        self._last_seq = -1
        self._lock = threading.Lock()
        self._socket = self._thread = None
        self._closing = False

    def latest(self):
        with self._lock:
            return self._latest

    @staticmethod
    def _parse(raw):
        message = json.loads(raw)
        if (not isinstance(message, dict) or message.get("v") != 1 or not _count(message.get("seq"))
                or not _count(message.get("sample_ns")) or not isinstance(message.get("jobs"), list)):
            raise ValueError("bad snapshot")
        jobs = []
        for job in message["jobs"]:
            if (not isinstance(job, dict) or not all(_count(job.get(name)) for name in
                                                     ("release_ns", "deadline_ns", "remaining_ns"))
                    or job.get("state") not in JOB_STATES):
                raise ValueError("bad job")
            jobs.append({name: job[name] for name in ("release_ns", "deadline_ns", "remaining_ns", "state")})
        release, deadline = message.get("next_release_ns"), message.get("next_deadline_ns")
        if (release is None) != (deadline is None) or (release is not None and not (_count(release) and _count(deadline))):
            raise ValueError("bad next release")
        return {"seq": message["seq"], "sample_ns": message["sample_ns"], "jobs": jobs,
                "next_release_ns": release, "next_deadline_ns": deadline, "boot_id": message.get("boot_id")}

    def accept(self, data, source):
        """Process one datagram from `source` (an address string). Returns None when accepted, else the reason."""
        reason = None
        try:
            if not ipaddress.ip_address(source).is_loopback:
                reason = "non_loopback"
        except ValueError:
            reason = "non_loopback"
        if reason is None and len(data) > MAX_DATAGRAM:
            reason = "oversize"
        snapshot = None
        if reason is None:
            try:
                snapshot = self._parse(data)
            except (ValueError, UnicodeDecodeError, RecursionError):
                reason = "malformed"
        if reason is None and snapshot["boot_id"] != self.boot_id:
            reason = "foreign_boot"
        if reason is None:
            with self._lock:
                if snapshot["seq"] <= self._last_seq:
                    reason = "old_seq"
                else:
                    self._last_seq, self._latest = snapshot["seq"], snapshot
        if reason is not None:
            self.dropped[reason] += 1
        return reason

    @property
    def port(self):
        return self._socket.getsockname()[1] if self._socket is not None else self._requested_port

    def start(self):
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.bind((self.host, self._requested_port))
        self._socket.settimeout(0.2)
        self._thread = threading.Thread(target=self._loop, args=(self._socket,), daemon=True,
                                        name="fg-state-receiver")
        self._thread.start()
        return self

    def _loop(self, sock):
        while not self._closing:
            try:
                data, address = sock.recvfrom(MAX_DATAGRAM + 1)
            except TimeoutError:
                continue
            except OSError:
                return
            self.accept(data, address[0])

    def stop(self):
        self._closing = True
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        if self._socket is not None:
            self._socket.close()
            self._socket = None


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0
