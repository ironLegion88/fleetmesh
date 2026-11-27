"""Pi requester runtime (Week 2): threads, schedule replay and RPC transport around `requester_core`.

The state machine lives in requester_core. This module supplies the run channel, the in-flight thread pool,
the local worker threads, schedule release timing, the Pi fault hooks and the trace.
"""

from concurrent.futures import ThreadPoolExecutor
import logging
import threading
from time import monotonic_ns, sleep
import uuid

import grpc

from .faults import deterministic_request_id
from .profiling import load_jobs, sleep_until, start_anchor
from .policy import make_estimator
from .requester_core import Requester
from .rpc import call_attempt, new_identity, open_channel, request_proto_size, start_attempt, validate_response


class RpcTransport:
    """One run channel. Attempt identities reuse the observation's request ID and JPEG bytes."""

    def __init__(self, channel, run_id, manifest_digest, class_count, max_detections):
        self.channel, self.run_id, self.manifest_digest = channel, run_id, manifest_digest
        self.class_count, self.max_detections = class_count, max_detections
        self._state = "IDLE"
        channel.subscribe(self._on_state, try_to_connect=True)

    def _on_state(self, connectivity):
        self._state = connectivity.name

    def channel_state(self):
        return self._state

    def close(self):
        self.channel.unsubscribe(self._on_state)

    def identity(self, obs, k):
        return new_identity(self.run_id, obs.observation_id, obs.jpeg, self.manifest_digest,
                            request_id=uuid.UUID(bytes=obs.request_id), attempt_number=k)

    def request_size(self, obs, k, remaining_validity_ns):
        return request_proto_size(obs.jpeg, self.identity(obs, k), remaining_validity_ns)

    def attempt(self, obs, k, *, timeout_ns, remaining_validity_ns, wait_for_ready):
        return call_attempt(self.channel, obs.jpeg, self.identity(obs, k), timeout_ns=timeout_ns,
                            remaining_validity_ns=remaining_validity_ns, wait_for_ready=wait_for_ready)

    def start_attempt(self, obs, k, *, timeout_ns, remaining_validity_ns, wait_for_ready):
        """A cancellable attempt for the parallel variant."""
        return start_attempt(self.channel, obs.jpeg, self.identity(obs, k), timeout_ns=timeout_ns,
                             remaining_validity_ns=remaining_validity_ns, wait_for_ready=wait_for_ready)

    def validate(self, response, obs, k):
        return validate_response(response, self.identity(obs, k), self.class_count, self.max_detections)


def policy_estimator(policy, policy_config, settings):
    """The route-cost estimator for a policy: the Nano variants price the local lane at the Nano estimate."""
    nano = policy.local_model == "nano"
    return make_estimator(policy_config.estimator, settings,
                          policy_config.variants.nano_service_estimate_ns if nano
                          else settings.local_service_estimate_ns)


def run_requester(*, config, mode, args, detector, manifest_digest, run_hex, trace, faults, target, port, start,
                  policy=None, policy_config=None, local_detector=None, local_manifest_sha256=None):
    """Replay the schedule and return (outcome, counters). `args` carries dataset, schedule, root and the anchor.
    `start(fields)` receives the run-specific `run_start` fields and must emit the event.
    Week 3: `policy` (policy.py) replaces the fixed `mode`; `detector` carries the remote (Tiny) identity and
    `local_detector` the local lane (Tiny or Nano)."""
    settings, shared, helper = config.requester, config.shared, config.helper
    run_id = uuid.UUID(hex=run_hex)
    args.max_jpeg_bytes = shared.max_jpeg_bytes
    dataset_digest, schedule_digest, jobs, jpegs = load_jobs(args)
    channel = transport = None
    channel_ready = None
    uses_remote = policy.name != "B0" if policy else mode != "local"
    uses_local = policy.name != "B1" if policy else mode != "remote"
    if uses_remote:
        channel = open_channel(target, port, shared.max_jpeg_bytes, settings.reconnect_backoff_ns // 1_000_000)
        try:
            grpc.channel_ready_future(channel).result(timeout=settings.connect_timeout_ns / 1e9)
            channel_ready = True
        except grpc.FutureTimeoutError:
            channel_ready = False
        transport = RpcTransport(channel, run_id, manifest_digest, len(detector.labels), helper.max_detections)

    lane_detector = local_detector or detector

    def execute(obs):
        detections, _ = lane_detector.infer(obs.jpeg, shared.max_pixels)
        return detections

    ready = threading.Semaphore(0)
    stopping = threading.Event()
    extra = {}
    if policy is not None:
        nano = policy.local_model == "nano"
        extra = dict(policy=policy, local_model_name="nano" if nano else None,
                     estimator=policy_estimator(policy, policy_config, settings),
                     remote_manifest_sha256=manifest_digest.hex(), local_manifest_sha256=local_manifest_sha256)
    requester = Requester(
        settings, mode, clock=monotonic_ns, emit=trace.emit, transport=transport,
        validate=None if transport is None else transport.validate, executor=execute,
        sleep=lambda ns: sleep(ns / 1e9), faults=faults, model_name=args.model_name,
        on_local_ready=ready.release, **extra)

    def local_worker():
        while True:
            ready.acquire()
            if stopping.is_set():
                return
            try:
                requester.step_local()
            except Exception:
                logging.exception("local worker error")

    def route(obs):
        try:
            requester.handle(obs)
        except Exception:
            logging.exception("requester route error")
            requester.fail(obs, "LOCAL_EXECUTION_FAILED" if not uses_remote else "REMOTE_FAILED")

    workers = [threading.Thread(target=local_worker, daemon=True, name=f"local-{index}")
               for index in range(settings.local_workers if uses_local else 0)]
    for thread in workers:
        thread.start()
    anchor, _ = start_anchor(args)
    start(dict(channel_ready=channel_ready, dataset_manifest_sha256=dataset_digest, schedule_sha256=schedule_digest))
    outcome = "completed"
    try:
        with ThreadPoolExecutor(max_workers=settings.inflight_cap) as pool:
            for job in jobs:
                release = anchor + job["offset_ns"]
                sleep_until(release)
                obs = requester.new_observation(
                    index=job["index"], observation_id=job["observation_id"],
                    request_id=bytes.fromhex(deterministic_request_id(run_hex, job["index"])),
                    jpeg=jpegs[job["observation_id"]], release_ns=release)
                if requester.offer(obs, job["jpeg_sha256"]):
                    pool.submit(route, obs)
            if not requester.drain(args.drain_timeout_ms / 1000):
                outcome = "disrupted"
    finally:
        stopping.set()
        for _ in workers:
            ready.release()
        if transport is not None:
            transport.close()
        if channel is not None:
            channel.close()
    return outcome, {"offered": len(jobs), **requester.counters}
