"""Timed probe of crafted helper attempts (Week 2 test tool, behind `--allow-fault-injection`).

Script JSON: {"steps": [{"at_ms": 0, "label": "a1", "request": "r1", "attempt": 1, "timeout_ms": 500,
"validity_ms": 500, "observation": 1, "mutate": "...", "cancel_after_ms": 50, "wait_for_ready": false}]}.
`request` names a request key (its wire ID is derived from the run and the name). Steps run concurrently
at their offsets from the start. Mutations: observation_id, payload (new bytes, matching digest), bad_digest,
manifest, zero_request_id, missing_observation, missing_validity, bad_attempt (uses `attempt`), nonjpeg,
oversized (one byte over max_jpeg_bytes, helper-typed), oversized_library (over the message limit,
library-refused), corrupt_body (valid headers, garbage scan data), wrong_run. Each step emits `rpc_start` and `rpc_end` events.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sys
import threading
from time import monotonic_ns, sleep, time_ns
import uuid

import grpc

from . import inference_pb2 as wire
from . import inference_pb2_grpc as binding
from .clock_domain import clock_domain
from .rpc import new_identity, open_channel
from .wire_status import classify_rpc_error

MUTATIONS = ("observation_id", "payload", "bad_digest", "manifest", "zero_request_id", "missing_observation",
             "missing_validity", "bad_attempt", "nonjpeg", "oversized", "oversized_library", "corrupt_body",
             "wrong_run")
NS_PER_MS = 1_000_000


class ProbeError(ValueError):
    pass


def request_uuid(run_hex, name):
    return uuid.UUID(hex=hashlib.sha256(f"{run_hex}:{name}".encode()).hexdigest()[:32])


def parse_steps(raw):
    if not isinstance(raw, dict) or set(raw) != {"steps"} or not isinstance(raw["steps"], list) or not raw["steps"]:
        raise ProbeError("script is an object with a nonempty steps list")
    allowed = {"at_ms", "label", "request", "attempt", "timeout_ms", "validity_ms", "observation", "mutate",
               "cancel_after_ms", "wait_for_ready"}
    labels = set()
    for step in raw["steps"]:
        if not isinstance(step, dict) or set(step) - allowed or not {"at_ms", "label", "request", "attempt",
                                                                       "timeout_ms", "observation"} <= set(step):
            raise ProbeError(f"bad step {step!r}")
        if step["label"] in labels:
            raise ProbeError("duplicate label")
        labels.add(step["label"])
        if step.get("mutate") not in (None, *MUTATIONS):
            raise ProbeError(f"unknown mutation {step.get('mutate')!r}")
    return raw["steps"]


def build(step, run_hex, jpeg, manifest_digest, max_jpeg_bytes):
    """Return (identity, jpeg, remaining_validity_ns or None) for a step, applying its mutation."""
    run_id = uuid.UUID(hex=run_hex)
    mutate = step.get("mutate")
    request_id = request_uuid(run_hex, step["request"])
    observation = step["observation"]
    if mutate == "payload":
        jpeg = jpeg + b"\x00"
    elif mutate == "nonjpeg":
        jpeg = b"not-a-jpeg" * 20
    elif mutate == "oversized":
        # one byte over the helper's max_jpeg_bytes: under the channel's message limit (max + 256), so the helper's
        # own size check (typed INVALID_IMAGE) answers, not the library
        jpeg = jpeg + b"\x00" * max(1, max_jpeg_bytes + 1 - len(jpeg))
    elif mutate == "oversized_library":
        jpeg = jpeg + b"\x00" * (max_jpeg_bytes + 1)      # over the message limit: the library refuses it
    elif mutate == "corrupt_body":
        scan = jpeg.find(b"\xff\xda")                    # keep the headers so the pre-admission check passes
        jpeg = jpeg[:scan + 12] + b"\x00\xff" * 16 + b"\xff\xd9"
    elif mutate == "observation_id":
        observation += 1000
    elif mutate == "manifest":
        manifest_digest = hashlib.sha256(manifest_digest).digest()
    elif mutate == "zero_request_id":
        request_id = uuid.UUID(int=0)
    elif mutate == "wrong_run":
        run_id = uuid.UUID(int=run_id.int ^ 1)
    identity = new_identity(run_id, observation, jpeg, manifest_digest, request_id=request_id,
                            attempt_number=step["attempt"])
    if mutate == "bad_digest":
        jpeg = jpeg + b"\x00"
    if mutate == "missing_observation":
        identity.ClearField("observation_id")
    validity = None if mutate == "missing_validity" else step.get("validity_ms", step["timeout_ms"]) * NS_PER_MS
    return identity, jpeg, validity


def run_step(step, *, channel, run_hex, jpeg, manifest_digest, max_jpeg_bytes, emit):
    identity, payload, validity = build(step, run_hex, jpeg, manifest_digest, max_jpeg_bytes)
    request_hex = identity.request_id.hex()
    timeout_ns = step["timeout_ms"] * NS_PER_MS
    request = wire.InferRequest(identity=identity, jpeg=payload)
    if validity is not None:
        request.remaining_validity_ns = validity
    wait_for_ready = bool(step.get("wait_for_ready", False))
    emit("rpc_start", request_id=request_hex, attempt_number=step["attempt"], wait_for_ready=wait_for_ready,
         timeout_ns=timeout_ns, remaining_validity_ns=validity, request_proto_bytes=request.ByteSize())
    stub = binding.InferenceServiceStub(channel)
    start = monotonic_ns()
    fields = {"request_id": request_hex, "attempt_number": step["attempt"]}
    future = stub.Infer.future(request, timeout=timeout_ns / 1e9, wait_for_ready=wait_for_ready)
    if step.get("cancel_after_ms") is not None:
        sleep(step["cancel_after_ms"] / 1000)
        if future.cancel():
            emit("rpc_end", status="CANCELLED", status_source="library", rpc_ns=monotonic_ns() - start, **fields)
            return
    try:
        response = future.result()
    except grpc.RpcError as exc:
        outcome = classify_rpc_error(exc, identity)
        emit("rpc_end", status=outcome.status, status_source=outcome.status_source,
             failure_reason=outcome.failure_reason, detail_flags=list(outcome.detail_flags) or None,
             rpc_ns=monotonic_ns() - start, **fields)
        return
    emit("rpc_end", status="OK", status_source="ok", disposition=wire.WorkDisposition.Name(response.disposition),
         origin_attempt_number=response.origin_attempt_number if response.HasField("origin_attempt_number") else None,
         response_proto_bytes=response.ByteSize(), rpc_ns=monotonic_ns() - start, **fields)


def run_probe(steps, *, channel, run_hex, jpegs, manifest_digest, max_jpeg_bytes, emit, clock=monotonic_ns):
    """Run the steps at their offsets; return when all finished."""
    origin = clock()
    threads = []

    def fire(step):
        wait = origin + step["at_ms"] * NS_PER_MS - clock()
        if wait > 0:
            sleep(wait / 1e9)
        run_step(step, channel=channel, run_hex=run_hex, jpeg=jpegs[step["observation"]],
                 manifest_digest=manifest_digest, max_jpeg_bytes=max_jpeg_bytes, emit=emit)

    for step in sorted(steps, key=lambda item: item["at_ms"]):
        thread = threading.Thread(target=fire, args=(step,), name=f"probe-{step['label']}")
        thread.start()
        threads.append(thread)
    for thread in threads:
        thread.join()


def main(argv=None):
    from .__main__ import runtime_versions
    from .artifacts import observations
    from .profiling import load_jpeg
    from .telemetry import TraceWriter

    parser = argparse.ArgumentParser(description="FleetMesh helper dedup probe (test-only)")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--script", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--site", choices=("pi", "jetson", "workstation"), required=True,
                        help="where the probe runs (recorded in its run_start)")
    parser.add_argument("--target-ip", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--max-jpeg-bytes", type=int, required=True)
    parser.add_argument("--extra-image", action="append", default=[], metavar="ID=PATH",
                        help="a raw JPEG served as observation ID (test input outside the pinned dataset)")
    parser.add_argument("--manifest-sha256", default=None, help="model manifest digest (default: the fake detector's)")
    parser.add_argument("--transport-path", choices=("direct", "fault-proxy", "loopback"), default="direct")
    parser.add_argument("--allow-fault-injection", action="store_true", required=True)
    args = parser.parse_args(argv)
    import os
    import platform
    from .fake_detector import MANIFEST_DIGEST

    steps = parse_steps(json.loads(args.script.read_text()))
    _, items = observations(args.dataset, args.root)
    jpegs = {entry["id"]: load_jpeg(entry, path, args.max_jpeg_bytes) for entry, path in items}
    for item in args.extra_image:
        number, _, path = item.partition("=")
        jpegs[int(number)] = Path(path).read_bytes()
    trace = TraceWriter("pi", args.run_id, sys.stdout, monotonic_ns)
    trace.emit("run_start", revision=args.revision, site=args.site, hostname=platform.node(),
               boot_id=clock_domain()["boot_id"], process_id=os.getpid(), role="probe", mode="probe",
               detector_kind="none", transport_path=args.transport_path, wall_unix_ns=time_ns(),
               **runtime_versions())
    manifest = bytes.fromhex(args.manifest_sha256) if args.manifest_sha256 else MANIFEST_DIGEST
    channel = open_channel(args.target_ip, args.port, args.max_jpeg_bytes)
    try:
        run_probe(steps, channel=channel, run_hex=args.run_id, jpegs=jpegs, manifest_digest=manifest,
                  max_jpeg_bytes=args.max_jpeg_bytes, emit=trace.emit)
    finally:
        channel.close()
    trace.emit("run_end", outcome="completed", counters={"steps": len(steps)})
    return 0


if __name__ == "__main__":
    sys.exit(main())
