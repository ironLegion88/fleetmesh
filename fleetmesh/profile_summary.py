"""Summarize raw Week 1 traces and verify matched foreground trials."""

from collections import Counter
import json
import math
import uuid


SERVICE_TIMINGS = ("decode_ns", "preprocess_ns", "onnx_ns", "postprocess_ns", "service_ns")
CLOCK_DOMAIN = ("hostname", "boot_id", "monotonic_clock")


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
    ending = one(rows, "profile_end")
    if (not offers or len(offers) != run["job_count"] or len(outcomes) != len(offers)
            or ending["run_id"] != run["run_id"] or ending["offer_count"] != len(offers)
            or ending["outcome_count"] != len(outcomes)
            or ending["statuses"] != Counter(row["status"] for row in outcomes)
            or ending["ended_ns"] < max(row["completed_ns"] for row in outcomes)
            or ending["ended_unix_ns"] < run["start_at_unix_ns"]):
        raise ValueError("each scheduled release must have one offer and one outcome")
    fields = ("run_id", "request_id", "index", "offset_ns", "observation_id", "jpeg_sha256", "release_ns", "handled_ns")
    request_ids = set()
    for index, (offer, outcome) in enumerate(zip(offers, outcomes, strict=True)):
        request_id = uuid.UUID(hex=offer["request_id"])
        if (offer["run_id"] != run["run_id"] or offer["index"] != index
                or not request_id.int or request_id in request_ids
                or any(offer[field] != outcome[field] for field in fields)
                or offer["release_ns"] != run["start_ns"] + offer["offset_ns"]
                or offer["handled_ns"] < offer["release_ns"]
                or outcome["completed_ns"] < offer["handled_ns"]
                or offer["in_flight_after_offer"] > run["in_flight_cap"]):
            raise ValueError(f"mismatched release/outcome or invalid timestamps/cap at index {index}")
        request_ids.add(request_id)
        if run["kind"] == "remote":
            check_remote_attempt(outcome, run)
    return offers, outcomes, ending


def check_remote_attempt(outcome, run):
    rpc_fields = ("attempt_number", "model_manifest_sha256", "rpc_ns", "request_proto_bytes", "response_proto_bytes")
    if outcome["status"] in ("OVERFLOW", "EXECUTION_ERROR"):
        if (any(field in outcome for field in rpc_fields)
                or (outcome["status"] == "OVERFLOW" and "dispatch_ns" in outcome)):
            raise ValueError("overflow or pre-RPC failure cannot claim an RPC attempt")
        return
    if (outcome.get("attempt_number") != 1 or outcome.get("model_manifest_sha256") != run["model_manifest_sha256"]
            or not all(field in outcome for field in ("dispatch_ns", "rpc_ns", "request_proto_bytes"))):
        raise ValueError("RPC terminal outcome must carry first-attempt identity and timing")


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


def validate_helper_lifecycle(rows):
    ready = one(rows, "helper_ready")
    stopped = one(rows, "helper_stopped")
    attempts = [row for row in rows if row["event"] == "helper_attempt"]
    common = CLOCK_DOMAIN + ("site", "revision", "manifest_sha256", "weights_sha256", "helper_id")
    if (not ready["boot_id"] or not ready["warmup_count"]
            or any(ready[field] != stopped[field] for field in common)
            or not ready["ready_ns"] < stopped["stop_requested_ns"] <= stopped["stopped_ns"]
            or ready["ready_unix_ns"] >= stopped["stop_requested_unix_ns"]
            or len(attempts) != stopped["attempt_count"]
            or sum("dispatch_ns" in row for row in attempts) != stopped["dispatch_count"]
            or sum("onnx_done_ns" in row for row in attempts) != stopped["onnx_completed_count"]):
        raise ValueError("helper readiness, drain or attempt counts do not establish the same warmed helper lifecycle")
    for row in attempts:
        if (row["helper_id"] != ready["helper_id"]
                or not ready["ready_ns"] <= row["enter_ns"] <= row["end_ns"] <= stopped["stopped_ns"]):
            raise ValueError("helper attempt falls outside its logged lifecycle")
        if "dispatch_ns" in row and not row["enter_ns"] <= row["dispatch_ns"] <= row["physical_done_ns"] <= row["end_ns"]:
            raise ValueError("invalid physical helper worker interval")
        if "onnx_done_ns" in row and not row["dispatch_ns"] <= row["onnx_start_ns"] < row["onnx_done_ns"] <= row["physical_done_ns"]:
            raise ValueError("invalid helper ONNX execution interval")
    return ready, stopped, attempts


def same_clock(left, right):
    return bool(left["boot_id"]) and all(left[field] == right[field] for field in CLOCK_DOMAIN)


def covers_monotonic(ready, stopped, run, ending):
    return ready["ready_ns"] <= run["start_ns"] and ending["ended_ns"] <= stopped["stop_requested_ns"]


def summarize_remote(run, outcomes, ending, helper_lifecycle, uncertainty_ms):
    ready, stopped, all_attempts = helper_lifecycle
    if (ready["manifest_sha256"] != run["model_manifest_sha256"] or ready["port"] != run["port"]
            or ready["weights_sha256"] != run["weights_sha256"] or ready["bind"] != run["target"]
            or ready["revision"] != run["revision"] or not run["boot_id"]):
        raise ValueError("helper trace must match the requester revision, target and model")
    if same_clock(ready, run):
        covered = covers_monotonic(ready, stopped, run, ending)
        coverage = {"clock": "same_host_boot_monotonic"}
    else:
        if uncertainty_ms is None:
            raise ValueError("cross-host remote coverage requires a measured --clock-uncertainty-ms")
        bound = uncertainty_ms * 1_000_000
        covered = (ready["ready_unix_ns"] + bound <= run["start_at_unix_ns"]
                   and ending["ended_unix_ns"] + bound <= stopped["stop_requested_unix_ns"])
        coverage = {"clock": "wall_clock_coverage_only", "relative_clock_uncertainty_ms": uncertainty_ms}
    if not covered:
        raise ValueError("helper did not cover the complete measured requester window")
    all_attempts = [row for row in all_attempts if row.get("run_id") == run["run_id"]]
    attempts = {}
    for row in all_attempts:
        key = work_key(row)
        if key in attempts:
            raise ValueError("duplicate helper attempt in a first-attempt profile")
        attempts[key] = row
    rtt_residual = []
    joined_count = 0
    for client in outcomes:
        if "attempt_number" not in client:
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
    active = [row for row in all_attempts if "dispatch_ns" in row]
    intervals = [(row["dispatch_ns"], row["physical_done_ns"]) for row in active]
    return {
        "helper_ready": ready, "helper_stopped": stopped, "coverage": coverage, "joined_helper_attempts": joined_count,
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
    offers, outcomes, ending = check_replay(rows, run)
    result = summarize_replay(run, offers, outcomes) | {"profile_end": ending}
    if run["kind"] == "remote":
        if args.helper_trace is None:
            raise ValueError("remote summary requires the matching --helper-trace")
        lifecycle = validate_helper_lifecycle(read(args.helper_trace))
        result |= summarize_remote(run, outcomes, ending, lifecycle, args.clock_uncertainty_ms)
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
    common = CLOCK_DOMAIN + ("site", "revision", "schedule_sha256", "dataset_manifest_sha256", "deadline_ns",
              "in_flight_cap", "warmup_count", "manifest_sha256", "requested_providers", "session_provider_options",
              "intra_op_threads", "onnxruntime_version", "max_pixels", "max_jpeg_bytes")
    if any(baseline[key] != shared[key] for key in common):
        raise ValueError("foreground schedule or deployment changed between compared trials")
    base_offers, base_outcomes, base_end = check_replay(baseline_rows, baseline)
    share_offers, share_outcomes, share_end = check_replay(shared_rows, shared)
    keys = ("offset_ns", "observation_id", "jpeg_sha256")
    if ([tuple(row[key] for key in keys) for row in base_offers]
            != [tuple(row[key] for key in keys) for row in share_offers]):
        raise ValueError("foreground scheduled jobs differ between compared trials")
    ready_base, stopped_base, attempts_base = validate_helper_lifecycle(read(args.baseline_helper))
    ready_share, stopped_share, attempts_share = validate_helper_lifecycle(read(args.shared_helper))
    helper_keys = ("site", "revision", "manifest_sha256", "weights_sha256", "requested_providers", "session_provider_options",
                   "intra_op_threads", "onnxruntime_version", "bind", "pi_ip", "port", "warmup_count", "workers",
                   "warmup_dataset_sha256", "warmup_jpeg_sha256", "max_jpeg_bytes", "max_pixels")
    shared_keys = ("site", "revision", "manifest_sha256", "weights_sha256")
    if any(ready_base[key] != ready_share[key] for key in helper_keys):
        raise ValueError("matched trials need the same effective helper setup")
    for ready, stopped, run, ending in ((ready_base, stopped_base, baseline, base_end),
                                        (ready_share, stopped_share, shared, share_end)):
        if (not same_clock(ready, run) or any(ready[key] != run[key] for key in shared_keys)
                or not covers_monotonic(ready, stopped, run, ending)):
            raise ValueError("helper must match the foreground host, boot, revision and model and cover its window")

    def during(attempts, run, outcomes):
        stop = max(row["completed_ns"] for row in outcomes)
        return [row for row in attempts if row["enter_ns"] < stop and row["end_ns"] > run["start_ns"]]

    if during(attempts_base, baseline, base_outcomes):
        raise ValueError("helper-only trial had borrowed RPC activity during the foreground run")
    remote_rows = read(args.shared_remote)
    remote = one(remote_rows, "profile_run")
    if remote["kind"] != "remote":
        raise ValueError("shared borrowed trace must be a remote profile")
    remote_offers, remote_outcomes, remote_end = check_replay(remote_rows, remote)
    remote_measurement = summarize_remote(remote, remote_outcomes, remote_end,
                                          (ready_share, stopped_share, attempts_share), args.clock_uncertainty_ms)
    share_stop = max(row["completed_ns"] for row in share_outcomes)
    shared_window = during(attempts_share, shared, share_outcomes)
    if any(row.get("run_id") != remote["run_id"] for row in shared_window):
        raise ValueError("shared foreground window contains borrowed activity from another run")
    borrowed_ort = [row for row in shared_window if "onnx_done_ns" in row
                    and row["onnx_start_ns"] < share_stop and row["onnx_done_ns"] > shared["start_ns"]]
    if not borrowed_ort:
        raise ValueError("shared trial had no completed borrowed ONNX execution overlapping its foreground window")
    foreground_ort = [row for row in share_outcomes if "onnx_done_ns" in row]
    simultaneous = sum(any(borrowed["onnx_start_ns"] < foreground["onnx_done_ns"]
                           and borrowed["onnx_done_ns"] > foreground["onnx_start_ns"] for foreground in foreground_ort)
                       for borrowed in borrowed_ort)
    first = summarize_replay(baseline, base_offers, base_outcomes) | foreground_results(baseline, base_outcomes)
    second = summarize_replay(shared, share_offers, share_outcomes) | foreground_results(shared, share_outcomes)
    emit({"baseline": first | {"profile_end": base_end}, "shared": second | {"profile_end": share_end},
          "shared_remote": summarize_replay(remote, remote_offers, remote_outcomes) | remote_measurement | {"profile_end": remote_end},
          "borrowed_onnx_executions_in_foreground_window": len(borrowed_ort),
          "borrowed_onnx_executions_simultaneous_with_foreground_onnx": simultaneous,
          "foreground_miss_change_percentage_points": second["foreground_miss_pct"] - first["foreground_miss_pct"]})
