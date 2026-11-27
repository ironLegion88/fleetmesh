"""Week 1 artifact, local inference, helper, and requester commands."""

import argparse
from dataclasses import asdict
import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import platform
import signal
import sys
from threading import Lock
from time import monotonic_ns, time_ns
import uuid

from .artifacts import MANIFESTS, file_digest, model_paths, observations
from .clock_domain import clock_domain


def make_emitter(stream):
    lock = Lock()

    def emit(record):
        with lock:
            print(json.dumps(record, allow_nan=False), file=stream, flush=True)

    return emit


def positive_int(text):
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("must be positive")
    return value


def nonnegative_float(text):
    value = float(text)
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be finite and nonnegative")
    return value


def platform_record(args):
    return {
        "site": args.site, "revision": args.revision,
        "hostname": platform.node(), "platform": platform.platform(),
        "machine": platform.machine(), "python": platform.python_version(),
        "argv": sys.argv[1:],
    } | clock_domain()


def model_options(args):
    from .detector import ModelOptions

    return ModelOptions(tuple(args.provider), args.intra_op_threads)


def load_jpeg(entry, path, max_jpeg_bytes):
    with path.open("rb") as stream:
        jpeg = stream.read(max_jpeg_bytes + 1)
    if not jpeg or len(jpeg) > max_jpeg_bytes:
        raise ValueError(f"JPEG exceeds the configured byte limit or is empty: {path}")
    if hashlib.sha256(jpeg).hexdigest() != entry["sha256"]:
        raise ValueError(f"JPEG bytes changed after manifest verification: {path}")
    return jpeg


def fetch(args, emit):
    for model in args.model:
        if args.model_mirror:
            from .artifacts import download, load_manifest

            manifest, _ = load_manifest(MANIFESTS / f"yolox-{model}.json")
            weights = manifest["weights"]
            download(args.root / weights["path"], weights["sha256"], weights["mirror"])
        manifest, digest, path, _ = model_paths(model, args.root, fetch=True)
        emit({"event": "model_verified", "model": model, "path": str(path),
              "sha256": manifest["weights"]["sha256"], "manifest_sha256": digest.hex()})
    if args.dataset is not None:
        digest, items = observations(args.dataset, args.root, fetch=True)
        emit({"event": "dataset_verified", "manifest_sha256": digest.hex(),
              "manifest": str(args.dataset), "observation_ids": [entry["id"] for entry, _ in items]})
    if not args.model and args.dataset is None:
        raise ValueError("supply --model and/or --dataset")


def local(args, emit, *, profile=False):
    from .detector import Detector
    from .rpc import identity_record, new_identity

    digest, items = observations(args.dataset, args.root)
    detector = Detector(args.model, args.root, model_options(args), profile_prefix=args.ort_profile if profile else None)
    run_id = uuid.uuid4()
    emit(platform_record(args) | detector.environment() | {"event": "run", "run_id": run_id.hex,
                                                          "dataset_manifest_sha256": digest.hex()})
    if profile:
        entry, path = items[0]
        jpeg = load_jpeg(entry, path, args.max_jpeg_bytes)
        for _ in range(args.warmup):
            detector.infer(jpeg, args.max_pixels)
        detections, _ = detector.infer(jpeg, args.max_pixels)
        emit({"event": "ort_provider_probe", "observation_id": entry["id"], "jpeg_sha256": entry["sha256"],
              "detection_count": len(detections), "warmup_count": args.warmup} | detector.finish_profile())
        return
    for entry, path in items:
        jpeg = load_jpeg(entry, path, args.max_jpeg_bytes)
        identity = new_identity(run_id, entry["id"], jpeg, detector.manifest_digest)
        detections, timings = detector.infer(jpeg, args.max_pixels)
        emit({"event": "result", "route": "local", "status": "OK", "jpeg_bytes": len(jpeg),
              "detections": [asdict(result) for result in detections]} | identity_record(identity) | timings)


def runtime_versions():
    """Wire and library versions recorded in `run_start` on every node."""
    from . import inference_pb2 as wire

    def version(name):
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return None

    proto = Path(__file__).with_name("inference.proto").read_bytes()
    return {"proto_sha256": hashlib.sha256(proto).hexdigest(),
            "wire_descriptor_sha256": hashlib.sha256(wire.DESCRIPTOR.serialized_pb).hexdigest(),
            "grpcio_version": version("grpcio"), "grpcio_tools_version": version("grpcio-tools"),
            "protobuf_version": version("protobuf")}


def hex_run_id(text):
    if len(text) != 32 or text != text.lower() or set(text) - set("0123456789abcdef") or not int(text, 16):
        raise ValueError("--run-id must be 32 lowercase hex characters and nonzero")
    return text


def helper(args, emit):
    import os

    from .faults import FaultInjector, parse_plan
    from .helper_admission import RunGate
    from .rpc import serve
    from .runtime_config import load_config
    from .telemetry import TraceWriter

    from .guards import FixedAllowanceGuard, ForegroundGuard, ForegroundStateReceiver
    from .policy_config import load_policy_config

    config = load_config(args.config)
    fake = args.detector == "fake"
    if (fake or args.fault_plan is not None) and not args.allow_fault_injection:
        raise ValueError("--detector fake and --fault-plan require --allow-fault-injection")
    if (args.fake_device is not None or args.fake_jitter_ms) and not fake:
        raise ValueError("--fake-device and --fake-jitter-ms need --detector fake")
    policy_config = guard = receiver = None
    if args.guard != "common" or args.policy_config is not None:
        if args.policy_config is None:
            raise ValueError("--guard fixed-allowance and foreground need --policy-config")
        policy_config = load_policy_config(args.policy_config)
    if args.guard == "fixed-allowance":
        b3 = policy_config.b3
        guard = FixedAllowanceGuard(window_ns=b3.window_ns, estimate_ns=b3.service_estimate_ns,
                                    allowance_ns=b3.allowance_ns)
    elif args.guard == "foreground":
        b4 = policy_config.b4
        receiver = ForegroundStateReceiver(policy_config.foreground.state_port, clock_domain()["boot_id"])
        guard = ForegroundGuard(receiver, estimate_ns=b4.service_estimate_ns, margin_ns=b4.margin_ns,
                                stale_ns=b4.stale_ns, foreground_service_ns=b4.foreground_service_estimate_ns)
    if (args.warmup is None) != (args.warmup_dataset is None):
        raise ValueError("supply both --warmup and --warmup-dataset for helper warmup")
    if args.stop_file is not None and args.stop_file.exists():
        raise FileExistsError(args.stop_file)
    shared, limits = config.shared, config.helper
    # B14: refuse a closed run before the (slow) detector start-up
    gate = RunGate(bytes.fromhex(args.run_id), args.closed_runs_file)
    if fake:
        from .fake_detector import FakeDetector
        device = None
        if args.fake_device is not None:
            host, _, port = args.fake_device.rpartition(":")
            device = (host, int(port))
        detector = FakeDetector(service_ms=args.fake_service_ms, jitter_ms=args.fake_jitter_ms, device=device)
    else:
        from .detector import Detector, ModelOptions
        detector = Detector("tiny", args.root, ModelOptions(limits.provider, limits.intra_op_threads))
    if args.warmup is not None and not fake:
        _, items = observations(args.warmup_dataset, args.root)
        entry, path = items[0]
        jpeg = load_jpeg(entry, path, shared.max_jpeg_bytes)
        for _ in range(args.warmup):
            detector.infer(jpeg, shared.max_pixels)
    plan = parse_plan(args.fault_plan.read_bytes(), allow=True) if args.fault_plan is not None else None
    trace = TraceWriter("jetson", args.run_id, sys.stdout, monotonic_ns)
    faults = FaultInjector(plan, "helper", trace.emit) if plan is not None else None
    environment = detector.environment()
    count_limits = {name: getattr(limits, name) for name in (
        "workers", "intra_op_threads", "max_pending", "ingress_limit", "ingress_headroom", "waiter_limit",
        "dedup_max_keys", "cache_max_entries", "cache_max_bytes", "max_detections")}
    count_limits.update(max_jpeg_bytes=shared.max_jpeg_bytes, max_pixels=shared.max_pixels)

    def on_sigterm(_signum, _frame):
        raise KeyboardInterrupt

    if receiver is not None:
        receiver.start()
    server = serve(detector, args.bind, args.port, args.pi_ip, limits, shared, gate, trace.emit, faults,
                   guard=guard, receiver=receiver)
    week3 = {} if policy_config is None else dict(policy_config_sha256=policy_config.config_sha256,
                                                  policy_settings_status=policy_config.status)
    trace.emit("run_start", revision=args.revision, site=args.site, hostname=platform.node(), guard=args.guard, **week3,
               boot_id=clock_domain()["boot_id"], process_id=os.getpid(), role="helper", mode="helper",
               config_sha256=config.config_sha256, settings_status=config.status, limits=count_limits,
               model_manifest_sha256=environment["manifest_sha256"], weights_sha256=environment["weights_sha256"],
               ort_version=environment["onnxruntime_version"], session_providers=environment["session_providers"],
               detector_kind=args.detector, transport_path=args.transport_path,
               fault_plan_sha256=None if plan is None else plan.sha256, wall_unix_ns=time_ns(),
               **runtime_versions())
    previous = signal.signal(signal.SIGTERM, on_sigterm)
    outcome = "completed"
    try:
        if args.stop_file is None:
            server.wait_for_termination()
        else:
            while not args.stop_file.exists() and server.wait_for_termination(timeout=0.1):
                pass
    except KeyboardInterrupt:
        pass
    finally:
        drained = server.drain(args.drain_timeout_ms / 1000)
        outcome = "completed" if drained else "disrupted"
        trace.emit("run_end", outcome=outcome, reason=None if drained else "DRAIN_TIMEOUT",
                   counters=server.service.counters())
        server.stop(None).wait()
        signal.signal(signal.SIGTERM, previous)
    return 0


def remote(args, emit):
    from . import inference_pb2_grpc as binding
    from .rpc import new_identity, open_channel, unary_inference

    manifest, manifest_digest, _, label_path = model_paths("tiny", args.root)
    label_count = len(json.loads(label_path.read_bytes()))
    data_digest, items = observations(args.dataset, args.root)
    run_id = uuid.UUID(hex=args.run_id) if args.run_id else uuid.uuid4()
    timeout_ns = args.timeout_ms * 1_000_000
    emit(platform_record(args) | {"event": "run", "run_id": run_id.hex, "target": args.jetson_ip,
                                 "grpcio_version": importlib.metadata.version("grpcio"),
                                 "manifest_sha256": manifest_digest.hex(), "weights_sha256": manifest["weights"]["sha256"],
                                 "dataset_manifest_sha256": data_digest.hex()})
    failed = False
    with open_channel(args.jetson_ip, args.port, args.max_jpeg_bytes) as channel:
        stub = binding.InferenceServiceStub(channel)
        for entry, path in items:
            preparation = monotonic_ns()
            jpeg = load_jpeg(entry, path, args.max_jpeg_bytes)
            identity = new_identity(run_id, entry["id"], jpeg, manifest_digest)
            preparation = monotonic_ns() - preparation
            result = unary_inference(stub, jpeg, identity, timeout_ns, label_count)
            emit({"event": "result", "route": "remote", "preparation_ns": preparation} | result)
            failed |= result["status"] != "OK"
    return int(failed)


def requester_command(args, emit):
    import os

    from .faults import FaultInjector, parse_plan
    from .requester import run_requester
    from .runtime_config import load_config
    from .telemetry import TraceWriter

    from .policy import make_policy
    from .policy_config import load_policy_config

    config = load_config(args.config)
    fake = args.detector == "fake"
    if (fake or args.fault_plan is not None) and not args.allow_fault_injection:
        raise ValueError("--detector fake and --fault-plan require --allow-fault-injection")
    if (args.start_delay_ms is None) == (args.start_at_unix_ns is None):
        raise ValueError("supply exactly one of --start-delay-ms and --start-at-unix-ns")
    policy = policy_config = None
    if args.policy is not None:
        if args.policy_config is None:
            raise ValueError("--policy requires --policy-config")
        policy, policy_config = make_policy(args.policy), load_policy_config(args.policy_config)
    elif args.policy_config is not None:
        raise ValueError("--policy-config is only used with --policy")
    shared, settings = config.shared, config.requester
    nano = policy is not None and policy.local_model == "nano"
    local_detector = None
    if fake:
        from .fake_detector import NANO_MANIFEST_DIGEST, FakeDetector
        detector = FakeDetector(service_ms=args.fake_service_ms)
        if nano:
            local_detector = FakeDetector(service_ms=args.fake_service_ms, manifest_digest=NANO_MANIFEST_DIGEST)
    else:
        from .detector import Detector, ModelOptions
        options = ModelOptions(("CPUExecutionProvider",), settings.local_intra_op_threads)
        detector = Detector("nano" if nano else "tiny", args.root, options)
        if nano:
            local_detector = detector
    lane_detector = local_detector or detector
    if args.warmup is not None and not fake:
        _, items = observations(args.dataset, args.root)
        entry, path = items[0]
        jpeg = load_jpeg(entry, path, shared.max_jpeg_bytes)
        for _ in range(args.warmup):
            lane_detector.infer(jpeg, shared.max_pixels)
    environment = lane_detector.environment()
    if nano and not fake:       # remote requests carry the Tiny identity the helper serves
        tiny_manifest, tiny_digest, _, _ = model_paths("tiny", args.root)
        remote_manifest_hex, remote_weights = tiny_digest.hex(), tiny_manifest["weights"]["sha256"]
    else:                       # the remote identity is the Tiny detector's (the fake Tiny when --detector fake)
        remote_environment = detector.environment()
        remote_manifest_hex, remote_weights = remote_environment["manifest_sha256"], remote_environment["weights_sha256"]
    manifest_digest = bytes.fromhex(remote_manifest_hex)
    local_manifest_hex = environment["manifest_sha256"]
    plan = parse_plan(args.fault_plan.read_bytes(), allow=True) if args.fault_plan is not None else None
    trace = TraceWriter("pi", args.run_id, sys.stdout, monotonic_ns)
    faults = FaultInjector(plan, "pi", trace.emit) if plan is not None else None
    args.model_name = args.detector
    limits = {name: getattr(settings, name) for name in (
        "inflight_cap", "local_workers", "local_intra_op_threads", "local_max_pending")}
    limits.update({name: getattr(settings, name) for name in settings.__dataclass_fields__ if name.endswith("_ns")})
    limits.update(max_jpeg_bytes=shared.max_jpeg_bytes, max_pixels=shared.max_pixels)
    week3 = {}
    if policy is not None:
        limits["policy"] = {**vars(policy_config.estimator), **vars(policy_config.variants)}
        week3 = dict(policy=policy.name, rule=policy.rule, guard=policy.guard, local_model=policy.local_model,
                     policy_config_sha256=policy_config.config_sha256, policy_settings_status=policy_config.status)

    def start(fields):
        trace.emit("run_start", revision=args.revision, site=args.site, hostname=platform.node(),
                   boot_id=clock_domain()["boot_id"], process_id=os.getpid(), role="requester",
                   mode=args.mode or "policy",
                   config_sha256=config.config_sha256, settings_status=config.status, limits=limits,
                   model_manifest_sha256=remote_manifest_hex, **week3,
                   weights_sha256=remote_weights, ort_version=environment["onnxruntime_version"],
                   session_providers=environment["session_providers"], detector_kind=args.detector,
                   transport_path=args.transport_path,
                   fault_plan_sha256=None if plan is None else plan.sha256, wall_unix_ns=time_ns(),
                   **runtime_versions(), **fields)

    outcome, counters = run_requester(config=config, mode=args.mode, args=args, detector=detector,
                                      manifest_digest=manifest_digest, run_hex=args.run_id, trace=trace,
                                      faults=faults, target=args.target_ip, port=args.port, start=start,
                                      policy=policy, policy_config=policy_config, local_detector=local_detector,
                                      local_manifest_sha256=local_manifest_hex)
    trace.emit("run_end", outcome=outcome, reason=None if outcome == "completed" else "DRAIN_TIMEOUT",
               counters=counters)
    return int(outcome != "completed")


def read_results(path):
    with path.open(encoding="utf-8-sig") as stream:
        return [row for line in stream if (row := json.loads(line)).get("event") == "result"]


def detection_match(left, right, score_atol, coordinate_atol):
    return (left["class_id"] == right["class_id"] and abs(left["confidence"] - right["confidence"]) <= score_atol
            and all(abs(left[field] - right[field]) <= coordinate_atol for field in ("xmin", "ymin", "xmax", "ymax")))


def compatible_detections(local_detections, remote_detections, score_atol, coordinate_atol):
    if len(local_detections) != len(remote_detections):
        return False
    edges = [[index for index, other in enumerate(remote_detections)
              if detection_match(detection, other, score_atol, coordinate_atol)] for detection in local_detections]
    matched = {}

    def assign(left, used):
        for right in edges[left]:
            if right in used:
                continue
            used.add(right)
            if right not in matched or assign(matched[right], used):
                matched[right] = left
                return True
        return False

    return all(assign(index, set()) for index in range(len(edges)))


def compare(args, emit):
    local_rows = read_results(args.local_trace)
    remote_rows = read_results(args.remote_trace)
    reference = json.loads(args.dataset.read_bytes())["images"]
    if len(local_rows) != len(reference) or len(remote_rows) != len(reference):
        raise ValueError("smoke traces must each cover the full ordered dataset")
    manifest_digest = file_digest(MANIFESTS / "yolox-tiny.json")
    cases = set()
    for entry, left, right in zip(reference, local_rows, remote_rows, strict=True):
        for route, result in (("local", left), ("remote", right)):
            if (result["status"] != "OK" or result["route"] != route or result["observation_id"] != entry["id"]
                    or result["jpeg_sha256"] != entry["sha256"] or result["model_manifest_sha256"] != manifest_digest):
                raise ValueError(f"invalid {route} result or mismatched input for COCO ID {entry['id']}")
        state = "nonempty" if left["detections"] else "empty"
        if state != entry["expected_result"] or not compatible_detections(
                left["detections"], right["detections"], args.score_atol, args.coordinate_atol):
            raise ValueError(f"detections differ or fail the expected outcome for COCO ID {entry['id']}")
        emit({"event": "smoke_match", "observation_id": entry["id"], "jpeg_sha256": entry["sha256"],
              "manifest_sha256": manifest_digest, "result": state, "detection_count": len(left["detections"]),
              "local_run_id": left["run_id"], "remote_run_id": right["run_id"],
              "score_atol": args.score_atol, "coordinate_atol": args.coordinate_atol})
        cases.add(state)
    if cases != {"nonempty", "empty"}:
        raise ValueError("matched smoke evidence requires both empty and nonempty detections")


def add_model_args(parser):
    parser.add_argument("--provider", action="append", required=True, help="repeat in ONNX Runtime priority order")
    parser.add_argument("--intra-op-threads", type=positive_int, required=True)
    parser.add_argument("--max-pixels", type=positive_int, required=True)


def add_run_args(parser):
    parser.add_argument("--site", choices=("pi", "jetson", "workstation"), required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--max-jpeg-bytes", type=positive_int, required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("artifacts"), help="directory with model and COCO files")
    commands = parser.add_subparsers(dest="command", required=True)
    asset = commands.add_parser("fetch", help="fetch and verify exact model and COCO artifacts")
    asset.add_argument("--model", choices=("tiny", "nano"), action="append", default=[])
    asset.add_argument("--model-mirror", action="store_true", help="use the pinned, checksum-verified model mirror")
    asset.add_argument("--dataset", type=Path)
    asset.set_defaults(action=fetch)
    for mode in ("local", "provider-probe"):
        command = commands.add_parser(mode)
        add_run_args(command)
        add_model_args(command)
        command.add_argument("--model", choices=("tiny", "nano"), required=True)
        command.add_argument("--dataset", type=Path, required=True)
        command.set_defaults(action=local)
        if mode == "provider-probe":
            command.add_argument("--ort-profile", type=Path, required=True)
            command.add_argument("--warmup", type=positive_int, required=True)
    service = commands.add_parser("helper")
    service.add_argument("--site", choices=("pi", "jetson", "workstation"), required=True)
    service.add_argument("--revision", required=True)
    service.add_argument("--config", type=Path, required=True)
    service.add_argument("--run-id", type=hex_run_id, required=True)
    service.add_argument("--closed-runs-file", type=Path, required=True)
    service.add_argument("--bind", required=True)
    service.add_argument("--pi-ip", required=True)
    service.add_argument("--port", type=positive_int, required=True)
    service.add_argument("--detector", choices=("tiny", "fake"), default="tiny")
    service.add_argument("--fake-service-ms", type=int, default=0, help="fake detector service time (test-only)")
    service.add_argument("--fake-jitter-ms", type=int, default=0, help="deterministic per-JPEG fake extra (test-only)")
    service.add_argument("--fake-device", help="HOST:PORT of a shared fake device (test-only)")
    service.add_argument("--guard", choices=("common", "fixed-allowance", "foreground"), default="common",
                         help="Week 3 helper admission guard (B3 fixed-allowance, B4 foreground)")
    service.add_argument("--policy-config", type=Path, help="Week 3 policy settings JSON (guards read it)")
    service.add_argument("--fault-plan", type=Path)
    service.add_argument("--allow-fault-injection", action="store_true")
    service.add_argument("--transport-path", choices=("direct", "fault-proxy", "loopback"), default="direct")
    service.add_argument("--drain-timeout-ms", type=positive_int, default=30000)
    service.add_argument("--warmup", type=positive_int)
    service.add_argument("--warmup-dataset", type=Path)
    service.add_argument("--stop-file", type=Path, help="stop and drain when this initially absent local file appears")
    service.set_defaults(action=helper)
    requester = commands.add_parser("remote")
    add_run_args(requester)
    requester.add_argument("--dataset", type=Path, required=True)
    requester.add_argument("--jetson-ip", required=True)
    requester.add_argument("--port", type=positive_int, required=True)
    requester.add_argument("--timeout-ms", type=positive_int, required=True)
    requester.add_argument("--run-id", type=hex_run_id, required=True, help="must equal the helper run ID")
    requester.set_defaults(action=remote)
    pi = commands.add_parser("requester", help="Week 2 Pi requester: replay a schedule in a fixed route mode")
    pi.add_argument("--site", choices=("pi", "jetson", "workstation"), required=True)
    pi.add_argument("--revision", required=True)
    pi.add_argument("--config", type=Path, required=True)
    route = pi.add_mutually_exclusive_group(required=True)
    route.add_argument("--mode", choices=("local", "remote", "remote-fallback"))
    route.add_argument("--policy", choices=("B0", "B1", "B2", "B3", "B4", "B5", "seq-nano", "par-nano"),
                       help="Week 3 placement policy (needs --policy-config)")
    pi.add_argument("--policy-config", type=Path, help="Week 3 policy settings JSON")
    pi.add_argument("--start-at-unix-ns", type=positive_int, help="shared wall-clock start anchor")
    pi.add_argument("--dataset", type=Path, required=True)
    pi.add_argument("--schedule", type=Path, required=True)
    pi.add_argument("--run-id", type=hex_run_id, required=True)
    pi.add_argument("--target-ip", required=True)
    pi.add_argument("--port", type=positive_int, required=True)
    pi.add_argument("--detector", choices=("tiny", "fake"), default="tiny")
    pi.add_argument("--fake-service-ms", type=int, default=0, help="fake detector service time (test-only)")
    pi.add_argument("--warmup", type=positive_int, help="warm the local model with this many calls on the first image")
    pi.add_argument("--fault-plan", type=Path)
    pi.add_argument("--allow-fault-injection", action="store_true")
    pi.add_argument("--transport-path", choices=("direct", "fault-proxy", "loopback"), default="direct")
    pi.add_argument("--start-delay-ms", type=positive_int, help="local start delay (or use --start-at-unix-ns)")
    pi.add_argument("--drain-timeout-ms", type=positive_int, default=60000)
    pi.set_defaults(action=requester_command)
    match = commands.add_parser("compare", help="check ordered matched Tiny smoke results")
    match.add_argument("--dataset", type=Path, required=True)
    match.add_argument("--local-trace", type=Path, required=True)
    match.add_argument("--remote-trace", type=Path, required=True)
    match.add_argument("--score-atol", type=nonnegative_float, required=True)
    match.add_argument("--coordinate-atol", type=nonnegative_float, required=True)
    match.set_defaults(action=compare)
    args = parser.parse_args()
    emit = make_emitter(sys.stdout)
    try:
        if args.command == "provider-probe":
            return local(args, emit, profile=True)
        return args.action(args, emit)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"FleetMesh: {exc}\n")


if __name__ == "__main__":
    sys.exit(main())
