"""SIMPLIFIED DEMO REQUESTER. Real boards, not the tested runtime.

The tested runtime is src/ (31 of 31 board scenarios, trace checker). This requester is a
separate, deliberately simplified one written for the stage. It has no deduplication, no bounded FIFO and no retry contract. It
exists only so the final presentation can show LOCAL, REMOTE and FALLBACK
(remote-first, local Tiny model when the remote attempt fails, times out or the
remaining budget is too small) side by side on the two boards.

Reuses the fleetmesh detector, rpc client and pinned manifests. All timestamps
come from this process's monotonic clock (time.monotonic_ns on the requester).
Run on the Pi:
  python requester.py --root ~/fleetmesh/artifacts --jetson-ip 10.0.0.2 \
      --telemetry tcp://LAPTOP:9100 --policy FALLBACK --rate 2 --deadline-ms 400
Workstation / no boards: add --fake (stub detector, fake JPEGs; pair with fake_helper.py).
"""
import argparse
import json
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from time import monotonic_ns

from common import Telemetry

POLICIES = ("LOCAL", "REMOTE", "FALLBACK")
MIN_REMOTE_MS = 15.0     # below this much usable remote budget, skip the remote attempt
MAX_PENDING = 64         # demo-only overload guard (not a FIFO contract)
MS = 1_000_000


class Config:
    def __init__(self, running, rate, policy, deadline_ms):
        self.lock = threading.Lock()
        self.running, self.rate, self.policy, self.deadline_ms = running, rate, policy, deadline_ms

    def apply(self, msg):
        if msg.get("cmd") != "config":
            return
        with self.lock:
            if "running" in msg:
                self.running = bool(msg["running"])
            if msg.get("rate") is not None:
                self.rate = min(max(float(msg["rate"]), 0.1), 50.0)
            if msg.get("policy") in POLICIES:
                self.policy = msg["policy"]
            if msg.get("deadline_ms") is not None:
                self.deadline_ms = min(max(float(msg["deadline_ms"]), 10.0), 10000.0)

    def snapshot(self):
        with self.lock:
            return self.running, self.rate, self.policy, self.deadline_ms


class FakeDetector:
    """Workstation stand-in with the Detector surface the rpc layer needs."""
    manifest_digest = bytes(range(32))
    labels = [str(i) for i in range(80)]

    def __init__(self, service_ms=120.0):
        self.service_ms = service_ms

    def infer(self, jpeg, max_pixels):
        from fleetmesh.detector import Detection
        started = monotonic_ns()
        time.sleep(self.service_ms / 1000)
        done = monotonic_ns()
        return [Detection(0, 0.9, 0.1, 0.1, 0.5, 0.5)] * 3, {"service_ns": done - started, "onnx_done_ns": done}


class Backend:
    def __init__(self, args):
        self.args = args
        if args.fake:
            self.local = FakeDetector(args.fake_local_ms)
            self.digest, self.class_count = FakeDetector.manifest_digest, 80
            self.images = [(i, b"\xff\xd8fake-jpeg-%d" % i) for i in range(1, 9)]
            return
        import hashlib
        from pathlib import Path
        from fleetmesh.artifacts import MANIFESTS, model_paths, observations
        from fleetmesh.detector import Detector, ModelOptions
        root = Path(args.root)
        manifest_path = Path(args.dataset) if args.dataset else MANIFESTS / "coco-val2017-smoke.json"
        _, items = observations(manifest_path, root)
        self.images = []
        for entry, path in items:
            jpeg = path.read_bytes()
            if hashlib.sha256(jpeg).hexdigest() != entry["sha256"]:
                raise ValueError(f"JPEG digest mismatch: {path}")
            self.images.append((entry["id"], jpeg))
        manifest, self.digest, _, label_path = model_paths("tiny", root)
        self.class_count = len(json.loads(label_path.read_bytes()))
        self.local = Detector("tiny", root, ModelOptions(("CPUExecutionProvider",), args.threads))
        jpeg = self.images[0][1]
        for _ in range(args.warmup):
            self.local.infer(jpeg, args.max_pixels)

    def open_remote(self):
        from fleetmesh import inference_pb2_grpc as binding
        import grpc
        from fleetmesh.rpc import endpoint, transport_options
        # Same channel as fleetmesh.rpc.open_channel plus short reconnect backoff, so a restarted
        # helper is noticed (measured: first remote about 5 s after the helper reports ready; gRPC's default
        # backoff grows to minutes after a few refused connects).
        reconnect = (("grpc.initial_reconnect_backoff_ms", 200), ("grpc.min_reconnect_backoff_ms", 200),
                     ("grpc.max_reconnect_backoff_ms", 500))
        self.channel = grpc.insecure_channel(endpoint(self.args.jetson_ip, self.args.port),
                                             options=transport_options(self.args.max_jpeg_bytes) + reconnect)
        self.stub = binding.InferenceServiceStub(self.channel)
        self.run_id = uuid.uuid4()

    def remote(self, image_id, jpeg, timeout_ns):
        from fleetmesh.rpc import new_identity, unary_inference
        identity = new_identity(self.run_id, image_id, jpeg, self.digest)
        return unary_inference(self.stub, jpeg, identity, timeout_ns, self.class_count)


class Requester:
    def __init__(self, backend, emit, local_est_ms):
        self.backend, self.emit = backend, emit
        self.local_est_ms = local_est_ms     # EWMA of observed local latency
        self.est_lock = threading.Lock()

    def _run_local(self, jpeg):
        started = monotonic_ns()
        detections, _ = self.backend.local.infer(jpeg, self.backend.args.max_pixels)
        ms = (monotonic_ns() - started) / MS
        with self.est_lock:
            self.local_est_ms = 0.7 * self.local_est_ms + 0.3 * ms
        return len(detections)

    def handle(self, seq, image_id, jpeg, arrival_ns, policy, deadline_ms):
        deadline_ns = arrival_ns + int(deadline_ms * MS)
        attempt = {"status": "NOT_ATTEMPTED"}
        route, detections, fallback_reason = "failed", 0, None
        with self.est_lock:
            local_est = self.local_est_ms
        if policy in ("REMOTE", "FALLBACK"):
            remaining_ms = (deadline_ns - monotonic_ns()) / MS
            usable_ms = remaining_ms - (local_est if policy == "FALLBACK" else 0.0)
            if usable_ms < MIN_REMOTE_MS:
                attempt = {"status": "SKIPPED_BUDGET", "remaining_ms": round(remaining_ms, 1)}
                fallback_reason = "budget"
            else:
                result = self.backend.remote(image_id, jpeg, int(usable_ms * MS))
                attempt = {"status": result["status"], "rpc_ms": round(result.get("rpc_ns", 0) / MS, 2),
                           "timeout_ms": round(usable_ms, 1)}
                if "failure_reason" in result:
                    attempt["failure_reason"] = result["failure_reason"]
                if result["status"] == "OK":
                    route, detections = "remote", len(result["detections"])
                else:
                    fallback_reason = result["status"].lower()
        if policy == "LOCAL" or (policy == "FALLBACK" and route != "remote"):
            detections = self._run_local(jpeg)
            route = "local" if policy == "LOCAL" else "local_fallback"
        done_ns = monotonic_ns()
        self.emit({
            "kind": "request", "source": "pi", "prototype": "DEMO_FALLBACK_PROTOTYPE",
            "seq": seq, "image_id": image_id, "policy": policy, "route": route,
            "remote_attempt": attempt, "fallback_reason": fallback_reason,
            "latency_ms": round((done_ns - arrival_ns) / MS, 2), "deadline_ms": deadline_ms,
            "deadline_met": route != "failed" and done_ns <= deadline_ns,
            "detections": detections, "t_arrival_ns": arrival_ns, "t_done_ns": done_ns,
            "clock": "requester_monotonic_ns",
        })


def main(argv=None):
    p = argparse.ArgumentParser(description="SIMPLIFIED DEMO REQUESTER (real boards, not the tested runtime)")
    p.add_argument("--root", default="artifacts")
    p.add_argument("--jetson-ip", default="127.0.0.1")
    p.add_argument("--port", type=int, default=50051)
    p.add_argument("--dataset", help="pinned COCO manifest to cycle through (default: the 2-image smoke manifest)")
    p.add_argument("--policy", choices=POLICIES, default="FALLBACK")
    p.add_argument("--rate", type=float, default=2.0, help="requests per second")
    p.add_argument("--deadline-ms", type=float, default=400.0)
    p.add_argument("--concurrency", type=int, default=2)
    p.add_argument("--threads", type=int, default=4, help="local ORT intra-op threads")
    p.add_argument("--warmup", type=int, default=3)
    p.add_argument("--max-jpeg-bytes", type=int, default=2_000_000)
    p.add_argument("--max-pixels", type=int, default=2_000_000)
    p.add_argument("--local-est-ms", type=float, default=110.0, help="initial local latency estimate")
    p.add_argument("--telemetry", help="tcp://host:port or http://host:port/ingest")
    p.add_argument("--events-file", help="also append events as JSONL here")
    p.add_argument("--autostart", action="store_true", help="start streaming without a dashboard command")
    p.add_argument("--duration-s", type=float)
    p.add_argument("--fake", action="store_true", help="stub detector and fake JPEGs (workstation)")
    p.add_argument("--fake-local-ms", type=float, default=250.0)
    args = p.parse_args(argv)

    config = Config(args.autostart or not args.telemetry, args.rate, args.policy, args.deadline_ms)
    telemetry = Telemetry(args.telemetry, on_control=config.apply,
                          hello={"kind": "hello", "source": "pi", "role": "requester",
                                 "prototype": "DEMO_FALLBACK_PROTOTYPE"})
    file_lock = threading.Lock()
    out = open(args.events_file, "a", encoding="utf-8") if args.events_file else None

    def emit(event):
        telemetry.send(event)
        if out:
            with file_lock:
                out.write(json.dumps(event) + "\n")
                out.flush()
        if not args.telemetry and not out:
            print(json.dumps(event), flush=True)

    backend = Backend(args)
    backend.open_remote()
    requester = Requester(backend, emit, args.local_est_ms)
    pool = ThreadPoolExecutor(max_workers=args.concurrency)
    pending = [0]
    plock = threading.Lock()

    def job(*a):
        try:
            requester.handle(*a)
        except Exception as exc:  # keep the demo stream alive
            emit({"kind": "log", "source": "pi", "level": "error", "message": f"request {a[0]} failed: {exc!r}"})
            # count the exception as a missed request, so it cannot vanish from the dashboard hit rate
            done = monotonic_ns()
            emit({"kind": "request", "source": "pi", "prototype": "DEMO_FALLBACK_PROTOTYPE", "seq": a[0],
                  "image_id": a[1], "policy": a[4], "route": "failed", "remote_attempt": {"status": "EXCEPTION"},
                  "fallback_reason": "exception", "latency_ms": round((done - a[3]) / MS, 2), "deadline_ms": a[5],
                  "deadline_met": False, "detections": 0, "t_arrival_ns": a[3], "t_done_ns": done,
                  "clock": "requester_monotonic_ns"})
        finally:
            with plock:
                pending[0] -= 1

    seq, started, next_due = 0, time.monotonic(), time.monotonic()
    try:
        while args.duration_s is None or time.monotonic() - started < args.duration_s:
            running, rate, policy, deadline_ms = config.snapshot()
            now = time.monotonic()
            if not running:
                next_due = now + 0.1
                time.sleep(0.05)
                continue
            if now < next_due:
                time.sleep(min(next_due - now, 0.05))
                continue
            next_due += 1.0 / rate
            if next_due < now - 1:
                next_due = now
            with plock:
                overloaded = pending[0] >= MAX_PENDING
                if not overloaded:
                    pending[0] += 1
            image_id, jpeg = backend.images[seq % len(backend.images)]
            arrival = monotonic_ns()
            if overloaded:
                emit({"kind": "request", "source": "pi", "prototype": "DEMO_FALLBACK_PROTOTYPE", "seq": seq,
                      "image_id": image_id, "policy": policy, "route": "shed",
                      "remote_attempt": {"status": "NOT_ATTEMPTED"},
                      "fallback_reason": "overload", "latency_ms": 0.0, "deadline_ms": deadline_ms,
                      "deadline_met": False, "detections": 0, "t_arrival_ns": arrival, "t_done_ns": arrival,
                      "clock": "requester_monotonic_ns"})
            else:
                pool.submit(job, seq, image_id, jpeg, arrival, policy, deadline_ms)
            seq += 1
    except KeyboardInterrupt:
        pass
    pool.shutdown(wait=True)
    telemetry.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
