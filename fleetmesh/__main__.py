"""Week 1 artifact, local inference, helper, and requester commands."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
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


def helper(args, emit):
    from .detector import Detector
    from .rpc import serve

    detector = Detector("tiny", args.root, model_options(args))
    warmup_record = {}
    if (args.warmup is None) != (args.warmup_dataset is None):
        raise ValueError("supply both --warmup and --warmup-dataset for helper warmup")
    if args.stop_file is not None and args.stop_file.exists():
        raise FileExistsError(args.stop_file)
    if args.warmup is not None:
        dataset_digest, items = observations(args.warmup_dataset, args.root)
        entry, path = items[0]
        jpeg = load_jpeg(entry, path, args.max_jpeg_bytes)
        for _ in range(args.warmup):
            detector.infer(jpeg, args.max_pixels)
        warmup_record = {"warmup_dataset_sha256": dataset_digest.hex(), "warmup_jpeg_sha256": entry["sha256"]}
    metadata = platform_record(args) | detector.environment() | {"helper_id": uuid.uuid4().hex}
    counts = Counter()
    tally_lock = Lock()

    def emit_attempt(record):
        with tally_lock:
            counts["attempt_count"] += 1
            counts["dispatch_count"] += int("dispatch_ns" in record)
            counts["onnx_completed_count"] += int("onnx_done_ns" in record)
            emit(record | {"helper_id": metadata["helper_id"]})

    def on_sigterm(_signum, _frame):
        raise KeyboardInterrupt

    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        server = serve(detector, args.bind, args.port, args.pi_ip, args.max_jpeg_bytes,
                       args.max_pixels, args.workers, emit_attempt, executor=executor)
        emit(metadata | warmup_record | {"event": "helper_ready", "ready_ns": monotonic_ns(),
             "ready_unix_ns": time_ns(), "bind": args.bind, "port": args.port, "pi_ip": args.pi_ip,
             "workers": args.workers, "warmup_count": args.warmup or 0,
             "max_jpeg_bytes": args.max_jpeg_bytes, "max_pixels": args.max_pixels})
        previous = signal.signal(signal.SIGTERM, on_sigterm)
        try:
            if args.stop_file is None:
                server.wait_for_termination()
            else:
                while not args.stop_file.exists() and server.wait_for_termination(timeout=0.1):
                    pass
        except KeyboardInterrupt:
            pass
        finally:
            stop_requested_ns = monotonic_ns()
            stop_requested_unix_ns = time_ns()
            server.stop(None).wait()
            signal.signal(signal.SIGTERM, previous)
    stop_identity = {field: metadata[field] for field in ("helper_id", "hostname", "site", "boot_id", "monotonic_clock",
                                                          "revision", "manifest_sha256", "weights_sha256")}
    emit(stop_identity | {"event": "helper_stopped", "stop_requested_ns": stop_requested_ns,
         "stop_requested_unix_ns": stop_requested_unix_ns, "stopped_ns": monotonic_ns(),
         "attempt_count": counts["attempt_count"], "dispatch_count": counts["dispatch_count"],
         "onnx_completed_count": counts["onnx_completed_count"]})


def remote(args, emit):
    from . import inference_pb2_grpc as binding
    from .rpc import new_identity, open_channel, unary_inference

    manifest, manifest_digest, _, label_path = model_paths("tiny", args.root)
    label_count = len(json.loads(label_path.read_bytes()))
    data_digest, items = observations(args.dataset, args.root)
    run_id = uuid.uuid4()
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
    add_run_args(service)
    add_model_args(service)
    service.add_argument("--bind", required=True)
    service.add_argument("--pi-ip", required=True)
    service.add_argument("--port", type=positive_int, required=True)
    service.add_argument("--workers", type=positive_int, required=True)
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
    requester.set_defaults(action=remote)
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
