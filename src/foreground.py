"""Week 3 Jetson foreground stream: a separate process with its own model session (`python -m fleetmesh.foreground`).

It replays a seeded schedule (profiling schedule format 1) with the Week 1 foreground semantics: one worker, an
in-flight cap counting queued and running jobs, every admitted job run to completion, and a miss when the job
completes at or after its deadline, overflows the cap or fails. It writes schema-v1 `foreground_*` events and
publishes its state to the helper's B4 guard over a loopback UDP channel (guards.ForegroundStateReceiver).

The pure core (`ForegroundCore`, `StatePublisher`, `is_miss`) takes an injected clock; the runtime adds the
threads, detector, socket, trace and CLI. `--script` and `--pause-publish-ms` are test-only and inert without
`--allow-fault-injection`. Every setting comes from the policy configuration and is a placeholder.
"""

import argparse
from collections import Counter, deque
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import platform
import socket
import sys
import threading
from time import monotonic_ns, sleep, time_ns

from .clock_domain import clock_domain
from .guards import MAX_DATAGRAM
from .policy_config import load_policy_config
from .profiling import load_jobs, sleep_until, start_anchor
from .runtime_config import load_config
from .telemetry import TraceWriter

STAGE_FIELDS = ("decode_ns", "preprocess_ns", "onnx_ns", "postprocess_ns")


def is_miss(ok, completed_ns, deadline_ns):
    """The Week 1 rule: a miss when the job did not succeed or completed at or after its deadline."""
    return (not ok) or completed_ns >= deadline_ns


def min_release_gap(jobs):
    offsets = [job["offset_ns"] for job in jobs]
    gaps = [later - earlier for earlier, later in zip(offsets, offsets[1:])]
    return min(gaps) if gaps else None


def check_stale_bound(stale_ns, jobs):
    """B4 staleness must not exceed the schedule's minimum release gap, so at most one release can occur
    unobserved after a sample."""
    gap = min_release_gap(jobs)
    if gap is not None and stale_ns > gap:
        raise ValueError(f"b4.stale_ms exceeds the schedule's minimum release gap ({gap} ns)")


def check_test_hooks(args):
    if (args.script is not None or args.pause_publish_ms is not None or args.detector == "fake"
            or args.fake_device is not None) and not args.allow_fault_injection:
        raise ValueError("--script, --pause-publish-ms and --detector fake require --allow-fault-injection")


@dataclass
class FgJob:
    index: int
    observation_id: int
    jpeg_sha256: str
    release_ns: int
    deadline_ns: int
    dispatch_ns: int = None


class ForegroundCore:
    """Admission, the single worker slot, the miss rule and snapshots. Thread-safe."""

    def __init__(self, *, deadline_ns, cap, service_estimate_ns, clock, emit):
        self.deadline_ns, self.cap, self.service_estimate_ns = deadline_ns, cap, service_estimate_ns
        self.clock, self.emit = clock, emit
        self._lock = threading.Lock()
        self._queued = deque()
        self._running = None
        self.counts = Counter()

    def release(self, index, observation_id, jpeg_sha256, release_ns):
        """One scheduled release. Returns True when admitted. An overflow ends at once as a miss."""
        job = FgJob(index, observation_id, jpeg_sha256, release_ns, release_ns + self.deadline_ns)
        with self._lock:
            handled = self.clock()
            backlog = len(self._queued) + (self._running is not None)
            admitted = backlog < self.cap
            # emitted under the lock so a terminal (which needs the job queued) cannot precede its release
            self.emit("foreground_release", schedule_index=index, observation_id=observation_id,
                      jpeg_sha256=jpeg_sha256, release_ns=release_ns, deadline_ns=job.deadline_ns,
                      handled_ns=handled, backlog=backlog, admitted=admitted)
            if admitted:
                self._queued.append(job)
            self.counts["released"] += 1
        if not admitted:
            self._terminal(job, "missed", "OVERFLOW")
        return admitted

    def start_next(self):
        """The worker takes the next queued job when the slot is free. Returns it, or None."""
        with self._lock:
            if self._running is not None or not self._queued:
                return None
            job = self._queued.popleft()
            job.dispatch_ns = self.clock()
            self._running = job
            return job

    def finish(self, job, physical_done_ns, timings=None, failed=False):
        with self._lock:
            if self._running is not job:
                raise ValueError("job is not running")
            self._running = None
        if failed:
            outcome, reason = "missed", "EXECUTION_FAILED"
        elif is_miss(True, physical_done_ns, job.deadline_ns):
            outcome, reason = "missed", "LATE"
        else:
            outcome, reason = "on_time", None
        self._terminal(job, outcome, reason, physical_done_ns, timings)

    def _terminal(self, job, outcome, reason, physical_done_ns=None, timings=None):
        fields = {name: (timings or {}).get(name) for name in STAGE_FIELDS}
        if physical_done_ns is not None:
            fields.update(dispatch_ns=job.dispatch_ns, physical_done_ns=physical_done_ns,
                          service_ns=physical_done_ns - job.dispatch_ns,
                          response_ns=max(0, physical_done_ns - job.release_ns))
        self.counts[outcome] += 1
        if reason is not None:
            self.counts[reason] += 1
        self.emit("foreground_terminal", schedule_index=job.index, outcome=outcome, reason=reason,
                  release_ns=job.release_ns, deadline_ns=job.deadline_ns, **fields)

    @property
    def unfinished(self):
        with self._lock:
            return len(self._queued) + (self._running is not None)

    def snapshot(self, sample_ns, next_release=None):
        """Unfinished admitted jobs and the next scheduled release strictly after `sample_ns`. A queued job's
        remaining time is the full foreground estimate; a running one's is what is left of it."""
        with self._lock:
            jobs = []
            if self._running is not None:
                running = self._running
                jobs.append({"release_ns": running.release_ns, "deadline_ns": running.deadline_ns, "state": "running",
                             "remaining_ns": max(self.service_estimate_ns - max(0, sample_ns - running.dispatch_ns), 0)})
            jobs += [{"release_ns": job.release_ns, "deadline_ns": job.deadline_ns, "state": "queued",
                      "remaining_ns": self.service_estimate_ns} for job in self._queued]
        return {"sample_ns": sample_ns, "jobs": jobs,
                "next_release_ns": None if next_release is None else next_release[0],
                "next_deadline_ns": None if next_release is None else next_release[1]}


def encode_snapshot(seq, snapshot, boot_id):
    message = {"v": 1, "seq": seq, "sample_ns": snapshot["sample_ns"], "boot_id": boot_id, "jobs": snapshot["jobs"]}
    if snapshot["next_release_ns"] is not None:
        message.update(next_release_ns=snapshot["next_release_ns"], next_deadline_ns=snapshot["next_deadline_ns"])
    data = json.dumps(message, separators=(",", ":")).encode()
    if len(data) > MAX_DATAGRAM:
        raise ValueError("state snapshot exceeds the datagram limit; lower foreground.in_flight_cap")
    return data


def make_next_release(core, releases, deadline_ns):
    """The next release is the first unreleased index, not the first release after the sample time: a snapshot
    taken between a scheduled release and `core.release()` must still count that job as upcoming."""
    def next_release(_sample_ns):
        position = core.counts["released"]
        return None if position >= len(releases) else (releases[position], releases[position] + deadline_ns)
    return next_release


def check_snapshot_fits(cap):
    """The worst-case snapshot (cap jobs plus a next release, large timestamps) must fit the datagram limit."""
    big = 2 ** 62
    job = {"release_ns": big, "deadline_ns": big, "state": "running", "remaining_ns": big}
    snapshot = {"sample_ns": big, "jobs": [job] * cap, "next_release_ns": big, "next_deadline_ns": big}
    encode_snapshot(2 ** 31, snapshot, "0" * 36)       # raises ValueError (lower in_flight_cap) when too large


class StatePublisher:
    """Publishes a snapshot on every change (release, start, completion) and every `interval_ns` otherwise."""

    def __init__(self, *, core, send, clock, interval_ns, boot_id, next_release=lambda sample_ns: None):
        self.core, self.send, self.clock = core, send, clock
        self.interval_ns, self.boot_id, self.next_release = interval_ns, boot_id, next_release
        self.seq = 0
        self.last_ns = None
        self.pause = None                   # (from_ns, to_ns), test-only
        self.failed = None                  # set when a snapshot could not be encoded
        self._lock = threading.Lock()

    def publish(self):
        with self._lock:
            t = self.clock()
            if self.pause is not None and self.pause[0] <= t < self.pause[1]:
                return False
            snapshot = self.core.snapshot(t, self.next_release(t))
            try:
                data = encode_snapshot(self.seq + 1, snapshot, self.boot_id)
            except ValueError as exc:                # an oversize snapshot must not kill a worker thread silently
                self.failed = str(exc)
                return False
            self.seq += 1
            self.last_ns = t
            self.send(data)                          # inside the lock: sends stay in seq order
        return True

    def publish_canned(self, snapshot):
        """Test-only scripted snapshot, sent through the same lock and sequence as live ones."""
        with self._lock:
            self.seq += 1
            self.send(encode_snapshot(self.seq, snapshot, self.boot_id))

    on_change = publish

    def tick(self):
        """Heartbeat: publish when the last publication is older than the interval."""
        if self.last_ns is None or self.clock() - self.last_ns >= self.interval_ns:
            return self.publish()
        return False


def load_script(path, anchor):
    """Canned snapshots (test-only): a JSON list of {at_ms, jobs: [{release_ms, deadline_ms, remaining_ms,
    state}], next_release_ms, next_deadline_ms}, all relative to the shared start anchor. Returns
    [(publish_at_ns, snapshot)]."""
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    out = []
    for entry in entries:
        ns = lambda ms: anchor + int(ms * 1_000_000)
        jobs = [{"release_ns": ns(j["release_ms"]), "deadline_ns": ns(j["deadline_ms"]),
                 "remaining_ns": int(j["remaining_ms"] * 1_000_000), "state": j.get("state", "queued")}
                for j in entry.get("jobs", [])]
        next_ms = entry.get("next_release_ms")
        out.append((ns(entry["at_ms"]), {
            "sample_ns": ns(entry["at_ms"]), "jobs": jobs,
            "next_release_ns": None if next_ms is None else ns(next_ms),
            "next_deadline_ns": None if next_ms is None else ns(entry["next_deadline_ms"])}))
    return sorted(out, key=lambda item: item[0])


def read_resources(files):
    values = {}
    for name, path in files.items():
        try:
            values[name] = int(Path(path).read_text().strip())
        except (OSError, ValueError):
            continue
    return values


def run_foreground(args):
    check_test_hooks(args)
    config = load_config(args.config)
    policy = load_policy_config(args.policy_config)
    shared, fg = config.shared, policy.foreground
    trace = TraceWriter("jetson", args.run_id, sys.stdout, monotonic_ns)
    boot_id = clock_domain()["boot_id"]
    target = (args.state_host, fg.state_port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    stop = threading.Event()
    anchor = None
    jobs, jpegs, dataset_digest, schedule_digest = [], {}, None, None
    if args.script is None:
        if args.dataset is None or args.schedule is None:
            raise ValueError("--dataset and --schedule are required without --script")
        args.max_jpeg_bytes = shared.max_jpeg_bytes
        dataset_digest, schedule_digest, jobs, jpegs = load_jobs(args)
        check_stale_bound(policy.b4.stale_ns, jobs)
    environment = {"onnxruntime_version": "none", "manifest_sha256": None, "weights_sha256": None,
                   "session_providers": ["FakeProvider"]}
    detector = None
    if args.script is None:
        if args.detector == "fake":
            from .fake_detector import FakeDetector
            device = None
            if args.fake_device is not None:
                host, _, port = args.fake_device.rpartition(":")
                device = (host, int(port))
            detector = FakeDetector(service_ms=args.fake_service_ms, jitter_ms=args.fake_jitter_ms, device=device)
        else:
            from .detector import Detector, ModelOptions
            detector = Detector("tiny", args.root, ModelOptions(tuple(args.provider or ("CPUExecutionProvider",)),
                                                                args.intra_op_threads))
            if args.warmup:
                for _ in range(args.warmup):
                    detector.infer(jpegs[jobs[0]["observation_id"]], shared.max_pixels)
        environment = detector.environment()
    check_snapshot_fits(fg.in_flight_cap)
    anchor, _ = start_anchor(args)
    releases = [anchor + job["offset_ns"] for job in jobs]

    core = ForegroundCore(deadline_ns=fg.deadline_ns, cap=fg.in_flight_cap,
                          service_estimate_ns=policy.b4.foreground_service_estimate_ns, clock=monotonic_ns,
                          emit=trace.emit)
    publisher = StatePublisher(core=core, send=lambda data: sock.sendto(data, target), clock=monotonic_ns,
                               interval_ns=fg.publish_interval_ns, boot_id=boot_id,
                               next_release=make_next_release(core, releases, fg.deadline_ns))
    if args.pause_publish_ms is not None:
        low, _, high = args.pause_publish_ms.partition(":")
        publisher.pause = (anchor + int(low) * 1_000_000, anchor + int(high) * 1_000_000)
    limits = {"in_flight_cap": fg.in_flight_cap, "deadline_ns": fg.deadline_ns,
              "publish_interval_ns": fg.publish_interval_ns, "state_port": fg.state_port,
              "max_jpeg_bytes": shared.max_jpeg_bytes, "max_pixels": shared.max_pixels,
              # test hooks and fake model settings, so a paused or scripted arm is identifiable from its trace
              "fault_injection_allowed": int(bool(args.allow_fault_injection)),
              "script_snapshots": 0 if args.script is None else len(json.loads(Path(args.script).read_text())),
              "script_hold_ms": int(args.script_hold_ms),
              "fake_jitter_ms": int(args.fake_jitter_ms), "fake_service_ms": int(args.fake_service_ms),
              "fake_device": int(args.fake_device is not None)}
    if publisher.pause is not None:
        limits.update(pause_from_ns=max(publisher.pause[0], 0), pause_to_ns=max(publisher.pause[1], 0))
    trace.emit("run_start", revision=args.revision, site=args.site, hostname=platform.node(), boot_id=boot_id,
               process_id=os.getpid(), role="foreground", mode="foreground", config_sha256=config.config_sha256,
               settings_status=config.status, limits=limits, dataset_manifest_sha256=dataset_digest,
               schedule_sha256=schedule_digest, foreground_schedule_sha256=schedule_digest,
               model_manifest_sha256=environment["manifest_sha256"], weights_sha256=environment["weights_sha256"],
               ort_version=environment["onnxruntime_version"], session_providers=environment["session_providers"],
               detector_kind="script" if args.script else args.detector, policy_config_sha256=policy.config_sha256,
               policy_settings_status=policy.status, wall_unix_ns=time_ns())
    threads = []

    def spawn(target_fn):
        thread = threading.Thread(target=target_fn, daemon=True)
        thread.start()
        threads.append(thread)

    def heartbeat():
        while not stop.wait(max(fg.publish_interval_ns // 4, 1_000_000) / 1e9):
            try:
                publisher.tick()
            except Exception:
                logging.exception("foreground publish error")

    wake = threading.Semaphore(0)

    def worker():
        while not stop.is_set():
            job = core.start_next()
            if job is None:
                wake.acquire(timeout=0.05)
                continue
            publisher.on_change()
            failed, timings = False, None
            try:
                _, timings = detector.infer(jpegs[job.observation_id], shared.max_pixels)
            except Exception:
                logging.exception("foreground inference failed")
                failed = True
            core.finish(job, monotonic_ns(), timings, failed)
            publisher.on_change()

    def sampler():
        files = json.loads(Path(args.resource_files).read_text(encoding="utf-8"))
        while not stop.wait(args.resource_sample_ms / 1000):
            values = read_resources(files)
            if values:
                trace.emit("resource_sample", source="sysfs", values=values)

    outcome, reason = "completed", None
    if args.script is None:                 # script mode sends only the canned snapshots, no live heartbeat
        spawn(heartbeat)
    if args.resource_sample_ms and args.resource_files:
        spawn(sampler)
    try:
        if args.script is not None:
            for at_ns, snapshot in load_script(args.script, anchor):
                sleep_until(at_ns)
                publisher.publish_canned(snapshot)
            sleep_until(anchor + int(args.script_hold_ms) * 1_000_000)
        else:
            spawn(worker)
            for job, release in zip(jobs, releases):
                sleep_until(release)
                core.release(job["index"], job["observation_id"], job["jpeg_sha256"], release)
                publisher.on_change()
                wake.release()
            deadline = monotonic_ns() + args.drain_timeout_ms * 1_000_000
            while core.unfinished and monotonic_ns() < deadline and publisher.failed is None:
                sleep(0.005)
            if core.unfinished:
                outcome, reason = "disrupted", "DRAIN_TIMEOUT"
        if publisher.failed is not None:
            outcome, reason = "disrupted", "SNAPSHOT_ENCODE_FAILED"
    finally:
        stop.set()
        for thread in threads:
            thread.join(timeout=2)
        sock.close()
    counters = {"released": core.counts["released"], "on_time": core.counts["on_time"],
                "missed": core.counts["missed"], "overflow": core.counts["OVERFLOW"],
                "late": core.counts["LATE"], "execution_failed": core.counts["EXECUTION_FAILED"],
                "snapshots": publisher.seq, "not_completed": core.unfinished}
    trace.emit("run_end", outcome=outcome, reason=reason, counters=counters)
    return int(outcome != "completed")


def build_parser():
    parser = argparse.ArgumentParser(prog="fleetmesh.foreground", description=__doc__.splitlines()[0])
    parser.add_argument("--site", choices=("pi", "jetson", "workstation"), required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--config", type=Path, required=True, help="Week 2 runtime profile (shared limits)")
    parser.add_argument("--policy-config", type=Path, required=True)
    parser.add_argument("--run-id", required=True, help="the arm's helper run ID (32 lowercase hex)")
    parser.add_argument("--root", type=Path, default=Path("artifacts"))
    parser.add_argument("--dataset", type=Path)
    parser.add_argument("--schedule", type=Path)
    parser.add_argument("--detector", choices=("tiny", "fake"), default="tiny")
    parser.add_argument("--provider", action="append", help="ONNX Runtime provider (repeatable)")
    parser.add_argument("--intra-op-threads", type=int, default=1)
    parser.add_argument("--warmup", type=int)
    parser.add_argument("--fake-service-ms", type=int, default=0)
    parser.add_argument("--fake-jitter-ms", type=int, default=0)
    parser.add_argument("--fake-device", help="HOST:PORT of a shared fake device (test-only)")
    parser.add_argument("--state-host", default="127.0.0.1")
    parser.add_argument("--start-at-unix-ns", type=int)
    parser.add_argument("--start-delay-ms", type=int, default=500)
    parser.add_argument("--drain-timeout-ms", type=int, default=10000)
    parser.add_argument("--resource-sample-ms", type=int, help="best-effort sysfs sampling interval")
    parser.add_argument("--resource-files", type=Path, help="JSON object name -> sysfs path (private deployment file)")
    parser.add_argument("--allow-fault-injection", action="store_true")
    parser.add_argument("--script", type=Path, help="canned snapshots instead of running jobs (test-only)")
    parser.add_argument("--script-hold-ms", type=int, default=0, help="keep the script run open until this offset")
    parser.add_argument("--pause-publish-ms", help="FROM:TO offsets from the start anchor with no publication (test-only)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return run_foreground(args)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"FleetMesh foreground: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
