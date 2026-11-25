"""Summarize raw Week 1 traces and verify matched foreground trials."""

from collections import Counter
import json
import math


SERVICE_TIMINGS = ("decode_ns", "preprocess_ns", "onnx_ns", "postprocess_ns", "service_ns")


def read(path):
    with path.open(encoding="utf-8-sig") as source:
        return [json.loads(line) for line in source]


def one(rows, event):
    matches = [row for row in rows if row["event"] == event]
    if len(matches) != 1:
        raise ValueError(f"expected one {event} event, got {len(matches)}")
    return matches[0]


def percentiles(values):
    ordered = sorted(values)
    count = len(ordered)
    if not count:
        return {"count": 0, "p50": None, "p95": None, "p99": None}
    return {"count": count, **{f"p{int(p * 100)}": ordered[math.ceil(p * count) - 1] for p in (.50, .95, .99)}}


def elapsed_fields(rows, names):
    return {name: percentiles(row[name] for row in rows if name in row) for name in names}


def check_replay(rows, run):
    offers = sorted((row for row in rows if row["event"] == "profile_offer"), key=lambda row: row["index"])
    outcomes = sorted((row for row in rows if row["event"] == "profile_outcome"), key=lambda row: row["index"])
    if len(offers) != run["job_count"] or len(outcomes) != len(offers):
        raise ValueError("each scheduled release must have one offer and one outcome")
    fields = ("run_id", "index", "offset_ns", "observation_id", "jpeg_sha256", "release_ns", "handled_ns")
    for index, (offer, outcome) in enumerate(zip(offers, outcomes, strict=True)):
        if (offer["run_id"] != run["run_id"] or offer["index"] != index
                or any(offer[field] != outcome[field] for field in fields)
                or offer["release_ns"] != run["start_ns"] + offer["offset_ns"]
                or offer["handled_ns"] < offer["release_ns"]
                or outcome["completed_ns"] < offer["handled_ns"]
                or offer["in_flight_after_offer"] > run["in_flight_cap"]):
            raise ValueError(f"mismatched release/outcome or invalid timestamps/cap at index {index}")
    return offers, outcomes


def summarize_replay(run, offers, outcomes):
    success = [row for row in outcomes if row["status"] == "OK"]
    failures = [row for row in outcomes if row["status"] != "OK"]
    completed = max(row["completed_ns"] for row in outcomes)
    elapsed = completed - run["start_ns"]
    schedule_span = offers[-1]["release_ns"] - offers[0]["release_ns"]
    return {
        "run": run, "offered": len(offers), "statuses": dict(Counter(row["status"] for row in outcomes)),
        "failure_reasons": dict(Counter(row["failure_reason"] for row in failures if "failure_reason" in row)),
        "window_start_to_last_outcome_ns": elapsed,
        "mean_scheduled_offers_per_second": (len(offers) - 1) * 1e9 / schedule_span if schedule_span > 0 else None,
        "successful_per_second": len(success) * 1e9 / elapsed if elapsed > 0 else None,
        "peak_in_flight_at_offer": max(row["in_flight_after_offer"] for row in offers),
        "successful_response_ns": percentiles(row["completed_ns"] - row["release_ns"] for row in success),
        "terminal_failure_ns": percentiles(row["completed_ns"] - row["release_ns"] for row in failures),
    } | elapsed_fields(outcomes, ("release_delay_ns", "executor_wait_ns"))


def work_key(row):
    return row["run_id"], row["request_id"], row["attempt_number"]


def peak_overlap(intervals):
    points = []
    for start, end in intervals:
        if start < end:
            points.extend(((start, 1), (end, -1)))
    current, peak = 0, 0
    for _, delta in sorted(points):
        current += delta
        peak = max(peak, current)
    return peak


def summarize_remote(run, outcomes, helper):
    ready = one(helper, "helper_ready")
    if (ready["manifest_sha256"] != run["model_manifest_sha256"] or ready["port"] != run["port"]
            or ready["bind"] != run["target"] or ready["revision"] != run["revision"] or not ready["warmup_count"]):
        raise ValueError("helper trace must match the requester revision, target and model and show a warmup")
    attempts = {}
    for row in helper:
        if row["event"] == "helper_attempt" and row.get("run_id") == run["run_id"]:
            key = work_key(row)
            if key in attempts:
                raise ValueError("duplicate helper attempt in a first-attempt profile")
            attempts[key] = row
    rtt_residual = []
    joined_count = 0
    for client in outcomes:
        if "request_id" not in client:
            continue
        server = attempts.pop(work_key(client), None)
        if server is None:
            if client["status"] == "OK":
                raise ValueError("successful remote request is missing matching helper evidence")
            continue
        if any(client[field] != server[field] for field in ("observation_id", "jpeg_sha256", "model_manifest_sha256")):
            raise ValueError("helper response evidence does not match requester input identity")
        joined_count += 1
        if client["status"] == "OK":
            if server["status"] != "OK":
                raise ValueError("successful requester response has a failure in the helper trace")
            rtt_residual.append(client["rpc_ns"] - (server["end_ns"] - server["enter_ns"]))
    if attempts:
        raise ValueError("helper ran an attempt with no corresponding requester outcome")
    all_attempts = [row for row in helper if row["event"] == "helper_attempt" and row.get("run_id") == run["run_id"]]
    active = [row for row in all_attempts if "dispatch_ns" in row]
    intervals = [(row["dispatch_ns"], row["physical_done_ns"]) for row in active]
    return {
        "helper_ready": ready, "joined_helper_attempts": joined_count,
        "helper_attempt_statuses": dict(Counter(row["status"] for row in all_attempts)),
        "helper_peak_overlapping_worker_intervals": peak_overlap(intervals),
        "helper_physical_dispatches": len(active),
        "helper_worker_ns": percentiles(end - start for start, end in intervals),
        "helper_handler_ns": percentiles(row["end_ns"] - row["enter_ns"] for row in all_attempts),
        "helper_entry_to_dispatch_ns": percentiles(row["dispatch_ns"] - row["enter_ns"] for row in active),
        "rpc_minus_helper_handler_ns_unattributed": percentiles(rtt_residual),
    } | elapsed_fields(outcomes, ("preparation_ns", "rpc_ns", "validation_ns", "request_proto_bytes",
                                   "response_proto_bytes")) | elapsed_fields(active, SERVICE_TIMINGS)


def summarize(args, emit):
    rows = read(args.trace)
    run = one(rows, "profile_run")
    if run["kind"] == "model":
        samples = [row for row in rows if row["event"] == "model_sample"]
        if len(samples) != run["sample_count"] or any(row["run_id"] != run["run_id"] or row["index"] != index
                              for index, row in enumerate(samples)):
            raise ValueError("model sample indexes or run IDs do not match")
        elapsed = samples[-1]["completed_ns"] - samples[0]["started_ns"]
        result = {"run": run, "sample_count": len(samples), "successful_per_second": len(samples) * 1e9 / elapsed}
        emit(result | elapsed_fields(samples, SERVICE_TIMINGS))
        return
    offers, outcomes = check_replay(rows, run)
    result = summarize_replay(run, offers, outcomes)
    if run["kind"] == "remote":
        if args.helper_trace is None:
            raise ValueError("remote summary requires the matching --helper-trace")
        result |= summarize_remote(run, outcomes, read(args.helper_trace))
    elif run["kind"] == "foreground":
        result |= foreground_results(run, outcomes)
    else:
        raise ValueError(f"unknown profile kind {run['kind']}")
    emit(result)


def foreground_results(run, outcomes):
    missed = 0
    for row in outcomes:
        deadline = row["release_ns"] + run["deadline_ns"]
        miss = row["status"] != "OK" or row["completed_ns"] >= deadline
        if row["deadline_ns"] != deadline or row["missed"] != miss:
            raise ValueError("foreground deadline or miss flag differs from recomputation")
        missed += int(miss)
    return {"foreground_misses": missed, "foreground_miss_pct": 100 * missed / len(outcomes)}


def foreground_pair(args, emit):
    baseline_rows = read(args.baseline)
    shared_rows = read(args.shared)
    baseline = one(baseline_rows, "profile_run")
    shared = one(shared_rows, "profile_run")
    if (baseline["kind"], baseline["condition"], shared["kind"], shared["condition"]) != (
            "foreground", "helper-only", "foreground", "shared"):
        raise ValueError("expected one foreground helper-only run and a shared run")
    common = ("hostname", "site", "revision", "schedule_sha256", "dataset_manifest_sha256", "deadline_ns",
              "in_flight_cap", "warmup_count", "manifest_sha256", "requested_providers", "session_provider_options",
              "intra_op_threads", "onnxruntime_version", "max_pixels", "max_jpeg_bytes")
    if any(baseline[key] != shared[key] for key in common):
        raise ValueError("foreground schedule or deployment changed between compared trials")
    base_offers, base_outcomes = check_replay(baseline_rows, baseline)
    share_offers, share_outcomes = check_replay(shared_rows, shared)
    keys = ("offset_ns", "observation_id", "jpeg_sha256")
    if ([tuple(row[key] for key in keys) for row in base_offers]
            != [tuple(row[key] for key in keys) for row in share_offers]):
        raise ValueError("foreground scheduled jobs differ between compared trials")
    helper_base = read(args.baseline_helper)
    helper_share = read(args.shared_helper)
    ready_base = one(helper_base, "helper_ready")
    ready_share = one(helper_share, "helper_ready")
    helper_keys = ("hostname", "site", "revision", "manifest_sha256", "requested_providers", "session_provider_options",
                   "intra_op_threads", "onnxruntime_version", "bind", "pi_ip", "port", "warmup_count", "workers",
                   "warmup_dataset_sha256", "warmup_jpeg_sha256", "max_jpeg_bytes", "max_pixels")
    if (any(ready_base[key] != ready_share[key] for key in helper_keys)
            or ready_base["hostname"] != baseline["hostname"]
            or ready_base["site"] != baseline["site"]
            or ready_base["ready_ns"] >= baseline["start_ns"] or ready_share["ready_ns"] >= shared["start_ns"]):
        raise ValueError("the matched helper must be ready before the foreground starts in both trials")

    def during(helper_rows, run, outcomes):
        stop = max(row["completed_ns"] for row in outcomes)
        return [row for row in helper_rows if row["event"] == "helper_attempt" and row["enter_ns"] < stop
                and row["end_ns"] > run["start_ns"]]

    if during(helper_base, baseline, base_outcomes):
        raise ValueError("helper-only trial had borrowed RPC activity during the foreground run")
    share_stop = max(row["completed_ns"] for row in share_outcomes)
    share_dispatches = [row for row in during(helper_share, shared, share_outcomes) if "dispatch_ns" in row
                        and row["dispatch_ns"] < share_stop and row["physical_done_ns"] > shared["start_ns"]]
    if not share_dispatches:
        raise ValueError("shared trial had no overlapping borrowed dispatch")
    first = summarize_replay(baseline, base_offers, base_outcomes) | foreground_results(baseline, base_outcomes)
    second = summarize_replay(shared, share_offers, share_outcomes) | foreground_results(shared, share_outcomes)
    emit({"baseline": first, "shared": second, "overlapping_borrowed_dispatches": len(share_dispatches),
          "foreground_miss_change_percentage_points": second["foreground_miss_pct"] - first["foreground_miss_pct"]})
