"""Run and summarize draft Week 1 profiling measurements."""

import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import random
import sys
from time import monotonic_ns, sleep, time_ns
import urllib.request
import uuid

from .__main__ import add_model_args, add_run_args, load_jpeg, make_emitter, model_options, platform_record, positive_int
from .artifacts import get_annotation, load_manifest, materialize, model_paths, observations
from .profile_summary import foreground_pair, summarize

NS_PER_MS = 1_000_000


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(data, output, indent=2)
        output.write("\n")


def select_inputs(args, emit):
    if args.output.exists():
        raise FileExistsError(args.output)
    source, source_digest = load_manifest(args.source_manifest)
    annotation_path = get_annotation(args.root, source["annotation"], fetch=True)
    with annotation_path.open(encoding="utf-8") as stream:
        annotation = json.load(stream)
    excluded = set()
    excluded_digests = []
    for path in args.exclude_manifest:
        manifest, digest = load_manifest(path)
        if manifest["annotation"]["sha256"] != source["annotation"]["sha256"]:
            raise ValueError(f"exclude manifest uses another annotation revision: {path}")
        excluded.update(entry["id"] for entry in manifest["images"])
        excluded_digests.append(digest.hex())
    eligible = [image for image in annotation["images"] if image["id"] not in excluded]
    if args.count > len(eligible):
        raise ValueError(f"requested {args.count} images with only {len(eligible)} eligible")
    eligible.sort(key=lambda image: (hashlib.sha256(f"{args.seed}:{image['id']}".encode()).digest(), image["id"]))
    images = []
    for image in eligible[:args.count]:
        path = f"val2017/{image['file_name']}"
        with urllib.request.urlopen(source["image_base_url"] + path, timeout=60) as response:
            raw = response.read(args.max_jpeg_bytes + 1)
        if not raw.startswith(b"\xff\xd8") or len(raw) > args.max_jpeg_bytes:
            raise ValueError(f"COCO JPEG download failed the format or size check: {path}")
        sha256 = hashlib.sha256(raw).hexdigest()
        materialize(args.root / path, sha256, lambda destination: destination.write(raw))
        images.append({"id": image["id"], "path": path, "sha256": sha256})
    manifest = {"dataset": source["dataset"], "split": args.split, "source": source["source"], "seed": args.seed,
                "selection": "Exclude listed manifest IDs, then sort by SHA-256 of UTF-8 seed:decimal image id, tie break numeric ID; take the first count.",
                "source_manifest_sha256": source_digest.hex(), "excluded_manifest_sha256": excluded_digests,
                "image_base_url": source["image_base_url"], "annotation": source["annotation"], "images": images}
    write_json(args.output, manifest)
    _, digest = load_manifest(args.output)
    emit({"event": "dataset_created", "manifest": str(args.output), "dataset_manifest_sha256": digest.hex(),
          "observation_ids": [entry["id"] for entry in images]})


def make_schedule(args, emit):
    manifest, digest = load_manifest(args.dataset)
    if not manifest["images"]:
        raise ValueError("cannot schedule an empty dataset")
    if args.jitter_ms < 0 or args.jitter_ms >= args.period_ms:
        raise ValueError("jitter must be less than the period and nonnegative")
    if (args.regime == "steady" and args.jitter_ms) or (args.regime == "variable" and not args.jitter_ms):
        raise ValueError("steady needs zero jitter and variable needs positive jitter")
    rng = random.Random(args.seed)
    offset_ns = 0
    jobs = []
    for index in range(args.count):
        entry = rng.choice(manifest["images"])
        jobs.append({"index": index, "offset_ns": offset_ns, "observation_id": entry["id"],
                     "jpeg_sha256": entry["sha256"]})
        offset_ns += (args.period_ms + rng.randint(-args.jitter_ms, args.jitter_ms)) * NS_PER_MS
    schedule = {"version": 1, "dataset_sha256": digest.hex(), "seed": args.seed,
                "regime": args.regime, "period_ms": args.period_ms, "jitter_ms": args.jitter_ms, "jobs": jobs}
    write_json(args.output, schedule)
    _, schedule_digest = load_manifest(args.output)
    emit({"event": "schedule_created", "schedule": str(args.output), "jobs": len(jobs),
          "schedule_sha256": schedule_digest.hex(), "dataset_manifest_sha256": digest.hex()})


def load_jobs(args):
    dataset_digest, files = observations(args.dataset, args.root)
    schedule, schedule_digest = load_manifest(args.schedule)
    if schedule["version"] != 1 or schedule["dataset_sha256"] != dataset_digest.hex():
        raise ValueError("schedule version or dataset digest mismatch")
    by_id = {entry["id"]: (entry, path) for entry, path in files}
    jpeg_by_id = {}
    previous = -1
    for index, job in enumerate(schedule["jobs"]):
        if job["index"] != index or job["offset_ns"] <= previous:
            raise ValueError("jobs must be indexed and released in strictly increasing order")
        previous = job["offset_ns"]
        image_id = job["observation_id"]
        entry, path = by_id[image_id]
        if job["jpeg_sha256"] != entry["sha256"]:
            raise ValueError(f"schedule JPEG digest mismatch for COCO ID {image_id}")
        if image_id not in jpeg_by_id:
            jpeg_by_id[image_id] = load_jpeg(entry, path, args.max_jpeg_bytes)
    if not schedule["jobs"] or schedule["jobs"][0]["offset_ns"] != 0:
        raise ValueError("schedule needs at least one release and must start at zero")
    return dataset_digest.hex(), schedule_digest.hex(), schedule["jobs"], jpeg_by_id


def start_anchor(args):
    if args.start_at_unix_ns is None:
        wall_ns = time_ns()
        return monotonic_ns() + args.start_delay_ms * NS_PER_MS, wall_ns + args.start_delay_ms * NS_PER_MS
    now = monotonic_ns()
    offset = args.start_at_unix_ns - time_ns()
    if offset <= 0:
        raise ValueError("scheduled wall-clock start elapsed before all preparation finished")
    return now + offset, args.start_at_unix_ns


def sleep_until(target):
    delay = target - monotonic_ns()
    while delay > 0:
        sleep(delay / 1_000_000_000)
        delay = target - monotonic_ns()


def replay(jobs, started, cap, workers, run_id, execute, emit):
    """Retain every scheduled release and drain all accepted physical work."""
    pending = set()
    statuses = Counter()

    def finish(record):
        statuses[record["status"]] += 1
        emit(record)

    def collect(completed):
        for future in sorted(completed, key=lambda item: item.result()["completed_ns"]):
            pending.remove(future)
            finish(future.result())

    def work(offer):
        dispatched = monotonic_ns()
        try:
            result = execute(offer)
        except Exception as exc:
            result = {"status": "EXECUTION_ERROR", "error_type": type(exc).__name__, "error": str(exc)}
        return offer | result | {"event": "profile_outcome", "dispatch_ns": dispatched,
                                 "completed_ns": monotonic_ns(), "executor_wait_ns": dispatched - offer["handled_ns"]}

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for job in jobs:
            release_ns = started + job["offset_ns"]
            while monotonic_ns() < release_ns:
                if not pending:
                    sleep_until(release_ns)
                    break
                completed, _ = wait(pending, timeout=max(0, release_ns - monotonic_ns()) / 1e9,
                                    return_when=FIRST_COMPLETED)
                collect(completed)
            collect({future for future in pending if future.done()})
            handled_ns = monotonic_ns()
            refused = len(pending) >= cap
            offer = job | {"run_id": run_id.hex, "request_id": uuid.uuid4().hex,
                           "release_ns": release_ns, "handled_ns": handled_ns,
                           "release_delay_ns": handled_ns - release_ns, "in_flight_before_offer": len(pending),
                           "in_flight_after_offer": len(pending) + int(not refused)}
            if not refused:
                pending.add(executor.submit(work, offer))
            emit(offer | {"event": "profile_offer"})
            if refused:
                finish(offer | {"event": "profile_outcome", "status": "OVERFLOW", "completed_ns": handled_ns})
        while pending:
            completed, _ = wait(pending, return_when=FIRST_COMPLETED)
            collect(completed)
    emit({"event": "profile_end", "run_id": run_id.hex, "offer_count": len(jobs),
          "outcome_count": sum(statuses.values()), "statuses": dict(statuses),
          "ended_ns": monotonic_ns(), "ended_unix_ns": time_ns()})


def warm(detector, jpeg, args):
    for _ in range(args.warmup):
        detector.infer(jpeg, args.max_pixels)


def profile_model(args, emit):
    from .detector import Detector

    dataset_digest, files = observations(args.dataset, args.root)
    inputs = [(entry, load_jpeg(entry, path, args.max_jpeg_bytes)) for entry, path in files]
    detector = Detector(args.model, args.root, model_options(args))
    warm(detector, inputs[0][1], args)
    run_id = uuid.uuid4()
    emit(platform_record(args) | detector.environment() | {"event": "profile_run", "kind": "model",
         "run_id": run_id.hex, "model": args.model, "dataset_manifest_sha256": dataset_digest.hex(),
         "warmup_count": args.warmup, "repetitions": args.repetitions, "sample_count": len(inputs) * args.repetitions})
    index = 0
    for _ in range(args.repetitions):
        for entry, jpeg in inputs:
            begun_ns = monotonic_ns()
            detections, timings = detector.infer(jpeg, args.max_pixels)
            completed_ns = monotonic_ns()
            emit({"event": "model_sample", "run_id": run_id.hex, "index": index, "observation_id": entry["id"],
                  "jpeg_sha256": entry["sha256"], "status": "OK", "started_ns": begun_ns,
                  "completed_ns": completed_ns, "detection_count": len(detections)} | timings)
            index += 1


def profile_foreground(args, emit):
    from .detector import Detector

    dataset_digest, schedule_digest, jobs, jpegs = load_jobs(args)
    detector = Detector("tiny", args.root, model_options(args))
    warm(detector, jpegs[jobs[0]["observation_id"]], args)
    anchor, wall = start_anchor(args)
    run_id = uuid.uuid4()
    deadline_ns = args.deadline_ms * NS_PER_MS
    emit(platform_record(args) | detector.environment() | {"event": "profile_run", "kind": "foreground",
         "run_id": run_id.hex, "condition": args.condition, "model": "tiny", "start_ns": anchor,
         "start_at_unix_ns": wall, "schedule_sha256": schedule_digest, "dataset_manifest_sha256": dataset_digest,
         "deadline_ns": deadline_ns, "warmup_count": args.warmup, "in_flight_cap": args.in_flight_cap,
         "max_pixels": args.max_pixels, "max_jpeg_bytes": args.max_jpeg_bytes,
         "workers": 1, "job_count": len(jobs)})

    def execute(offer):
        jpeg = jpegs[offer["observation_id"]]
        detections, timings = detector.infer(jpeg, args.max_pixels)
        return timings | {"status": "OK", "jpeg_bytes": len(jpeg), "detection_count": len(detections)}

    def score(record):
        if record["event"] == "profile_outcome":
            cutoff = record["release_ns"] + deadline_ns
            record.update(deadline_ns=cutoff, missed=record["status"] != "OK" or record["completed_ns"] >= cutoff)
        emit(record)

    replay(jobs, anchor, args.in_flight_cap, 1, run_id, execute, score)


def profile_remote(args, emit):
    import grpc

    from . import inference_pb2_grpc as binding
    from .rpc import new_identity, open_channel, unary_inference

    dataset_digest, schedule_digest, jobs, jpegs = load_jobs(args)
    manifest, manifest_digest, _, label_path = model_paths("tiny", args.root)
    label_count = len(json.loads(label_path.read_bytes()))
    run_id = uuid.uuid4()
    timeout_ns = args.timeout_ms * NS_PER_MS
    with open_channel(args.jetson_ip, args.port, args.max_jpeg_bytes) as channel:
        try:
            grpc.channel_ready_future(channel).result(timeout=args.connect_timeout_ms / 1000)
        except grpc.FutureTimeoutError as exc:
            raise RuntimeError("gRPC connection did not become ready before the connection timeout") from exc
        stub = binding.InferenceServiceStub(channel)
        anchor, wall = start_anchor(args)
        emit(platform_record(args) | {"event": "profile_run", "kind": "remote", "condition": args.condition,
             "run_id": run_id.hex, "start_ns": anchor, "start_at_unix_ns": wall, "schedule_sha256": schedule_digest,
             "dataset_manifest_sha256": dataset_digest, "model_manifest_sha256": manifest_digest.hex(),
             "weights_sha256": manifest["weights"]["sha256"], "target": args.jetson_ip, "port": args.port,
             "in_flight_cap": args.in_flight_cap, "workers": args.workers, "job_count": len(jobs)})

        def execute(offer):
            start = monotonic_ns()
            jpeg = jpegs[offer["observation_id"]]
            identity = new_identity(run_id, offer["observation_id"], jpeg, manifest_digest,
                                    request_id=uuid.UUID(hex=offer["request_id"]))
            prepared = monotonic_ns()
            result = unary_inference(stub, jpeg, identity, timeout_ns, label_count)
            if "detections" in result:
                result["detection_count"] = len(result.pop("detections"))
            return result | {"preparation_ns": prepared - start}

        replay(jobs, anchor, args.in_flight_cap, args.workers, run_id, execute, emit)


def schedule_args(parser):
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--schedule", type=Path, required=True)
    parser.add_argument("--in-flight-cap", type=positive_int, required=True)
    anchor = parser.add_mutually_exclusive_group(required=True)
    anchor.add_argument("--start-delay-ms", type=positive_int)
    anchor.add_argument("--start-at-unix-ns", type=positive_int)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("artifacts"))
    commands = parser.add_subparsers(dest="command", required=True)
    select = commands.add_parser("select", help="pin an ordered sample of official COCO validation JPEGs")
    select.add_argument("--source-manifest", type=Path, required=True)
    select.add_argument("--exclude-manifest", type=Path, action="append", default=[])
    select.add_argument("--split", required=True)
    select.add_argument("--count", type=positive_int, required=True)
    select.add_argument("--seed", type=int, required=True)
    select.add_argument("--max-jpeg-bytes", type=positive_int, required=True)
    select.add_argument("--output", type=Path, required=True)
    select.set_defaults(action=select_inputs)
    schedule = commands.add_parser("schedule")
    schedule.add_argument("--dataset", type=Path, required=True)
    schedule.add_argument("--regime", choices=("steady", "variable"), required=True)
    schedule.add_argument("--period-ms", type=positive_int, required=True)
    schedule.add_argument("--jitter-ms", type=int, required=True)
    schedule.add_argument("--count", type=positive_int, required=True)
    schedule.add_argument("--seed", type=int, required=True)
    schedule.add_argument("--output", type=Path, required=True)
    schedule.set_defaults(action=make_schedule)
    model = commands.add_parser("model")
    add_run_args(model)
    add_model_args(model)
    model.add_argument("--dataset", type=Path, required=True)
    model.add_argument("--model", choices=("tiny", "nano"), required=True)
    model.add_argument("--warmup", type=positive_int, required=True)
    model.add_argument("--repetitions", type=positive_int, required=True)
    model.set_defaults(action=profile_model)
    foreground = commands.add_parser("foreground")
    add_run_args(foreground)
    add_model_args(foreground)
    schedule_args(foreground)
    foreground.add_argument("--warmup", type=positive_int, required=True)
    foreground.add_argument("--deadline-ms", type=positive_int, required=True)
    foreground.add_argument("--condition", choices=("helper-only", "shared"), required=True)
    foreground.set_defaults(action=profile_foreground)
    remote = commands.add_parser("remote")
    add_run_args(remote)
    schedule_args(remote)
    remote.add_argument("--jetson-ip", required=True)
    remote.add_argument("--port", type=positive_int, required=True)
    remote.add_argument("--workers", type=positive_int, required=True)
    remote.add_argument("--timeout-ms", type=positive_int, required=True)
    remote.add_argument("--connect-timeout-ms", type=positive_int, required=True)
    remote.add_argument("--condition", required=True, help="deployment and link condition label")
    remote.set_defaults(action=profile_remote)
    summary = commands.add_parser("summarize")
    summary.add_argument("--trace", type=Path, required=True)
    summary.add_argument("--helper-trace", type=Path)
    summary.add_argument("--clock-uncertainty-ms", type=positive_int,
                         help="maximum measured absolute Pi-to-Jetson wall-clock offset for coverage checks")
    summary.set_defaults(action=summarize)
    pair = commands.add_parser("pair")
    pair.add_argument("--baseline", type=Path, required=True)
    pair.add_argument("--shared", type=Path, required=True)
    pair.add_argument("--baseline-helper", type=Path, required=True)
    pair.add_argument("--shared-helper", type=Path, required=True)
    pair.add_argument("--shared-remote", type=Path, required=True)
    pair.add_argument("--clock-uncertainty-ms", type=positive_int,
                      help="maximum measured absolute Pi-to-Jetson wall-clock offset for coverage checks")
    pair.set_defaults(action=foreground_pair)
    args = parser.parse_args()
    if args.command == "remote" and args.workers > args.in_flight_cap:
        parser.error("workers must fit within the in-flight cap")
    if args.command == "foreground" and args.site == "pi":
        parser.error("Jetson runs the independent foreground workload")
    try:
        args.action(args, make_emitter(sys.stdout))
    except (KeyError, OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"FleetMesh profiling: {exc}\n")


if __name__ == "__main__":
    main()
