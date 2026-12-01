"""Week 3 evaluation harness: scoring, per-arm summaries, paired foreground comparison, sweep tables, split, manifest.

    python -m fleetmesh.evaluation score|summarize|foreground|pair|sweep|split|manifest|quality ...

Everything here reads retained traces; nothing is selected or frozen. Rates are over ALL offered observations
(overflow, NO_FEASIBLE_ROUTE, refusals, expiry, late and invalid outcomes stay in the denominator). The foreground
miss rate is over ALL scheduled jobs (late, overflow, execution failure and not completed). Scoring parameters
come from a scoring file whose `status` is `draft` until the owner approves a split and thresholds (OD2).
Outputs from the workstation fake-service model are labelled "harness exercised", never results.
"""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random
import sys

from .profile_summary import percentiles

PERSON = "person"
MAX_JPEG_BYTES = 4_194_304
COCO_BASE_URL = "https://s3.amazonaws.com/images.cocodataset.org/"
LAYER_WORKSTATION = "workstation fake-service model: harness exercised, not a result"


def read_trace(path):
    rows = []
    with Path(path).open(encoding="utf-8-sig") as stream:
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def first(rows, event_type):
    return next((row for row in rows if row.get("event_type") == event_type), {})


def pct(numerator, denominator):
    return None if not denominator else numerator / denominator


# Scoring ------------------------------------------------------------------------------------------------


def iou(a, b):
    """IoU of two (xmin, ymin, xmax, ymax) boxes."""
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    inter = max(width, 0) * max(height, 0)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def inside_fraction(det, region):
    """Share of the detection's area inside `region` (the crowd ignore rule)."""
    width = min(det[2], region[2]) - max(det[0], region[0])
    height = min(det[3], region[3]) - max(det[1], region[1])
    area = (det[2] - det[0]) * (det[3] - det[1])
    return max(width, 0) * max(height, 0) / area if area > 0 else 0.0


def load_annotations(path):
    """image id -> {'width', 'height', 'eligible': [normalized boxes], 'crowd': [normalized boxes]} for persons."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    person_ids = {c["id"] for c in data.get("categories", []) if c.get("name") == PERSON} or {1}
    images = {i["id"]: {"width": i["width"], "height": i["height"], "eligible": [], "crowd": []}
              for i in data["images"]}
    for ann in data.get("annotations", []):
        if ann["category_id"] not in person_ids or ann["image_id"] not in images:
            continue
        image = images[ann["image_id"]]
        x, y, w, h = ann["bbox"]
        box = (x / image["width"], y / image["height"], (x + w) / image["width"], (y + h) / image["height"])
        image["crowd" if ann.get("iscrowd") else "eligible"].append(box)
    return images


def score_image(detections, truth, *, score_threshold, overlap_threshold, person_class_id=0):
    """One committed result against one image. Returns {'truth': present|absent, 'useful': bool, ...}.

    Present (at least one eligible, iscrowd=0 person annotation): useful when a person detection at or above the
    score threshold has IoU at or above the overlap threshold with an eligible person annotation. Absent: useful
    when no person detection at or above the threshold remains after ignoring detections that lie (by area share
    at or above the overlap threshold) inside a crowd region."""
    boxes = [(d["xmin"], d["ymin"], d["xmax"], d["ymax"]) for d in detections
             if d["class_id"] == person_class_id and d["confidence"] >= score_threshold]
    if truth["eligible"]:
        matched = any(iou(box, ann) >= overlap_threshold for box in boxes for ann in truth["eligible"])
        return {"truth": "present", "useful": matched, "person_detections": len(boxes)}
    alarms = [box for box in boxes if not any(inside_fraction(box, c) >= overlap_threshold for c in truth["crowd"])]
    return {"truth": "absent", "useful": not alarms, "person_detections": len(boxes), "alarms": len(alarms)}


def load_scoring(path):
    scoring = json.loads(Path(path).read_text(encoding="utf-8"))
    for name in ("status", "score_threshold", "overlap_threshold"):
        if scoring.get(name) is None:
            raise ValueError(f"scoring file: {name} is required")
    scoring.setdefault("person_class_id", 0)
    return scoring


def score_trace(events, annotations, scoring):
    """request_id -> scored record for every SUCCESS terminal with `winner_detections`."""
    out = {}
    for ev in events:
        if ev.get("event_type") != "app_terminal" or ev.get("reason") != "SUCCESS":
            continue
        truth = annotations.get(ev["observation_id"])
        if truth is None or ev.get("winner_detections") is None:
            continue
        out[ev["request_id"]] = score_image(ev["winner_detections"], truth,
                                            score_threshold=scoring["score_threshold"],
                                            overlap_threshold=scoring["overlap_threshold"],
                                            person_class_id=scoring["person_class_id"])
    return out


# Requester summary --------------------------------------------------------------------------------------


def summarize_requester(pi, jetson=None, scored=None):
    """Per-run metrics from retained traces. `scored` (request_id -> score record) enables timely useful."""
    offers = [e for e in pi if e.get("event_type") == "offer"]
    terminals = {e["request_id"]: e for e in pi if e.get("event_type") == "app_terminal"}
    offered = len(offers)
    reasons = Counter(t.get("reason") for t in terminals.values())
    success = [t for t in terminals.values() if t.get("reason") == "SUCCESS"]
    failures = [t for t in terminals.values() if t.get("reason") != "SUCCESS"]
    useful = None if scored is None else sum(1 for t in success if scored.get(t["request_id"], {}).get("useful"))
    placements = [e for e in pi if e.get("event_type") == "placement"]
    ends = [e for e in pi if e.get("event_type") == "rpc_end"]
    by_route = Counter((t.get("winner_route"), t.get("winner_model")) for t in success)
    summary = {
        "offered": offered, "timely_valid": len(success), "timely_valid_rate": pct(len(success), offered),
        "timely_useful": useful, "timely_useful_rate": None if useful is None else pct(useful, offered),
        "terminal_reasons": dict(reasons),
        "rates_over_offered": {reason: pct(n, offered) for reason, n in sorted(reasons.items(), key=lambda i: str(i[0]))},
        "winner_routes": {f"{route}/{model}": n for (route, model), n in by_route.items()},
        "success_latency_ns": percentiles(t["latency_ns"] for t in success if "latency_ns" in t),
        "terminal_failure_latency_ns": percentiles(t["latency_ns"] for t in failures if "latency_ns" in t),
        "retry_rate": pct(sum(bool(t.get("retry_used")) for t in terminals.values()), offered),
        "fallback_rate": pct(sum(bool(t.get("fallback_used")) for t in terminals.values()), offered),
        "request_bytes": sum(e.get("request_proto_bytes", 0) for e in pi if e.get("event_type") == "rpc_start"),
        "response_bytes": sum(e.get("response_proto_bytes", 0) for e in ends),
        "estimator": {   # C3 diagnostics: the inputs actually seen
            "estimate_source": dict(Counter(p.get("estimate_source") for p in placements if "estimate_source" in p)),
            "feedback_samples": percentiles(p["feedback_samples"] for p in placements if "feedback_samples" in p),
            "screen_exclusions": dict(Counter(r for p in placements for r in (p.get("excluded") or {}).values())),
            "rpc_ns_ok": percentiles(e["rpc_ns"] for e in ends if e.get("status") == "OK" and "rpc_ns" in e),
            "remote_estimate_ns": percentiles(p["remote_estimate_ns"] for p in placements
                                              if p.get("decision") == "remote" and "remote_estimate_ns" in p),
        },
    }
    if jetson is not None:
        guards = Counter((g.get("guard"), g.get("action"), g.get("reason")) for g in jetson
                         if g.get("event_type") == "guard")
        summary["helper_guard_actions"] = {"/".join(str(p) for p in key): n for key, n in guards.items()}
        summary["helper_refusals"] = dict(Counter(a.get("failure_reason") for a in jetson
                                                  if a.get("event_type") == "admission" and a.get("failure_reason")))
        starts = {w["request_id"]: w for w in jetson if w.get("event_type") == "work_end"}
        won = {t["request_id"] for t in success if t.get("winner_route") == "remote"}
        losing = [w for rid, w in starts.items() if rid not in won]
        # Pi-lane work whose result did not win (the local model ran, the remote answer or a refusal came first).
        pi_starts = {w["request_id"]: w for w in pi if w.get("event_type") == "work_end"}
        won_local = {t["request_id"] for t in success if t.get("winner_route") == "local"}
        pi_losing = [w for rid, w in pi_starts.items() if rid not in won_local]
        losing_all = losing + pi_losing
        summary["losing_work"] = {"count": len(losing_all), "service_ns": sum(w.get("service_ns", 0) for w in losing_all),
                                  "jetson": {"count": len(losing), "service_ns": sum(w.get("service_ns", 0) for w in losing)},
                                  "pi": {"count": len(pi_losing),
                                         "service_ns": sum(w.get("service_ns", 0) for w in pi_losing)}}
    return summary


# Foreground summary -------------------------------------------------------------------------------------


def foreground_summary(events, scheduled_jobs):
    """Misses over ALL scheduled jobs: late, overflow, execution failure, and jobs never terminated
    (analysis reason NOT_COMPLETED). Minimum slack is over completed jobs and may be negative."""
    releases = {e["schedule_index"]: e for e in events if e.get("event_type") == "foreground_release"}
    terminals = {e["schedule_index"]: e for e in events if e.get("event_type") == "foreground_terminal"}
    misses = Counter()
    for index in range(scheduled_jobs):
        terminal = terminals.get(index)
        if terminal is None:
            misses["NOT_COMPLETED"] += 1
        elif terminal["outcome"] == "missed":
            misses[terminal["reason"]] += 1
    completed = [t for t in terminals.values() if "physical_done_ns" in t]
    missed = sum(misses.values())
    return {"scheduled": scheduled_jobs, "released": len(releases), "misses": dict(misses), "missed": missed,
            "miss_rate": pct(missed, scheduled_jobs),
            "response_ns": percentiles(t["response_ns"] for t in completed),
            "min_slack_ns": min((t["deadline_ns"] - t["physical_done_ns"] for t in completed), default=None),
            "completed": len(completed)}


def foreground_window(events):
    releases = [e["monotonic_ns"] for e in events if e.get("event_type") == "foreground_release"]
    ends = [e["monotonic_ns"] for e in events if e.get("event_type") in ("foreground_terminal", "run_end")]
    return (min(releases), max(ends)) if releases and ends else None


# Pairing ------------------------------------------------------------------------------------------------

PAIR_FIELDS = (("foreground", "foreground_schedule_sha256"), ("foreground", "config_sha256"),
               ("foreground", "policy_config_sha256"), ("helper", "revision"), ("helper", "session_providers"),
               ("helper", "link_condition"), ("helper", "transport_path"))


def helper_activity(jetson, window):
    low, high = window
    rows = [e for e in jetson if e.get("event_type") in ("admission", "dispatch") and low <= e["monotonic_ns"] <= high]
    return Counter(e["event_type"] for e in rows)


def pair(treatment, control, *, policy, scheduled_jobs, seed=None, allow_policy_digest_difference=False,
         clock_bound_ms=None):
    """Compare a treatment arm with its helper-only control. Each arm is {'foreground': [...], 'jetson': [...]}
    (trace rows). Raises ValueError on any pairing rule violation."""
    problems = []
    t_start = {"foreground": first(treatment["foreground"], "run_start"), "helper": first(treatment["jetson"], "run_start")}
    c_start = {"foreground": first(control["foreground"], "run_start"), "helper": first(control["jetson"], "run_start")}
    for node, field in PAIR_FIELDS:
        if allow_policy_digest_difference and field == "policy_config_sha256":
            continue
        if t_start[node].get(field) != c_start[node].get(field):
            problems.append(f"{node}.{field} differs between treatment and control")
    for arm, name in ((t_start, "treatment"), (c_start, "control")):
        if arm["foreground"].get("policy_config_sha256") != arm["helper"].get("policy_config_sha256"):
            problems.append(f"{name}: policy config digest differs between foreground and helper")
    t_window, c_window = foreground_window(treatment["foreground"]), foreground_window(control["foreground"])
    if t_window is None or c_window is None:
        problems.append("an arm has no foreground window")
    else:
        borrowed = helper_activity(control["jetson"], c_window)
        if borrowed:
            problems.append(f"control has borrowed activity inside its foreground window: {dict(borrowed)}")
        activity = helper_activity(treatment["jetson"], t_window)
        if policy != "B0" and not activity.get("admission"):
            problems.append("treatment has no borrowed activity (no helper admission inside the window)")
    if problems:
        raise ValueError("; ".join(problems))
    t_fg, c_fg = foreground_summary(treatment["foreground"], scheduled_jobs), foreground_summary(
        control["foreground"], scheduled_jobs)

    def diff(key):
        a, b = t_fg["response_ns"][key], c_fg["response_ns"][key]
        return None if a is None or b is None else (a - b) / 1e6

    return {"policy": policy, "seed": seed, "treatment": t_fg, "control": c_fg,
            "delta_pp": 100 * (t_fg["miss_rate"] - c_fg["miss_rate"]),
            "p95_delta_ms": diff("p95"), "p99_delta_ms": diff("p99"),
            "min_slack_ns": {"treatment": t_fg["min_slack_ns"], "control": c_fg["min_slack_ns"]},
            "clock_bound_ms": clock_bound_ms, "borrowed_activity": dict(activity)}


# Sweep --------------------------------------------------------------------------------------------------


def sweep(points):
    """Every point and repeat is kept, in input order. Nothing is selected, ranked or budgeted."""
    rows = []
    for p in points:
        row = {"point": p["point"], "repeat": p.get("repeat", 1), "reference": p.get("reference"),
               "allowance_ms": p.get("allowance_ms")}
        for key in ("offered", "timely_valid_rate", "timely_useful_rate", "fixed_allowance_refusal_rate",
                    "fallback_rate", "borrowed_service_per_s_ms", "delta_pp", "p95_delta_ms", "p99_delta_ms",
                    "min_slack_ns", "foreground_miss_rate", "success_latency_ns", "clock_bound_ms", "helper_refusals"):
            row[key] = p.get(key)
        rows.append(row)
    return {"layer": p.get("layer") if points else None, "points": rows, "selected": None,
            "note": "Every point is listed. No budget is applied and no point is preferred."}


def sweep_csv(table):
    columns = ["point", "repeat", "reference", "allowance_ms", "offered", "timely_valid_rate", "timely_useful_rate",
               "fixed_allowance_refusal_rate", "fallback_rate", "borrowed_service_per_s_ms", "delta_pp",
               "p95_delta_ms", "p99_delta_ms", "foreground_miss_rate", "min_slack_treatment_ns", "min_slack_control_ns"]
    lines = [",".join(columns)]
    for row in table["points"]:
        slack = row.get("min_slack_ns") or {}
        flat = {**row, "min_slack_treatment_ns": slack.get("treatment"), "min_slack_control_ns": slack.get("control")}
        lines.append(",".join("" if flat.get(c) is None else str(flat.get(c)) for c in columns))
    return "\n".join(lines) + "\n"


def sweep_text(table, label):
    out = [f"{label}", "Every point is listed; none is selected, ranked or budgeted.", ""]
    for row in table["points"]:
        slack = row.get("min_slack_ns") or {}
        out.append(f"{row['point']} (repeat {row['repeat']}): valid {fmt(row['timely_valid_rate'])}, "
                   f"miss delta {fmt(row['delta_pp'])} pp, p95 {fmt(row['p95_delta_ms'])} ms, "
                   f"p99 {fmt(row['p99_delta_ms'])} ms, min slack T/C {slack.get('treatment')}/{slack.get('control')} ns, "
                   f"helper refusals {row.get('helper_refusals')}")
    return "\n".join(out) + "\n"


def fmt(value):
    return "n/a" if value is None else (f"{value:.3f}" if isinstance(value, float) else str(value))


# Split and manifest -------------------------------------------------------------------------------------


def crowd_only_ids(annotations):
    """Image ids whose person annotations are all crowd regions (at least one, none eligible): they can never
    be scored as present, and their crowd regions make absent scoring ambiguous, so the split leaves them out."""
    return sorted(i for i, truth in annotations.items() if truth["crowd"] and not truth["eligible"])


def split(images, *, seed, calibration, held_out, exclude=(), held_out_seed=None, calibration_only=(),
          crowd_only=(), status="draft"):
    """Exclude listed IDs and crowd-only images, sort by SHA-256 of `seed:id` (tie break numeric ID) and take the
    calibration images first. The held-out images come from the remainder, sorted by SHA-256 of `held_out_seed:id`
    (default: the same seed), and never include a `calibration_only` image (the Week 1 profiling images, which
    may be calibration but never held-out). Disjoint by construction, with digests."""
    if held_out_seed is not None and held_out_seed == seed:
        raise ValueError("the calibration and held-out seeds must differ")
    out = set(exclude) | set(crowd_only)
    ids = sorted(i for i in images if i not in out)

    def ranked(pool, key):
        return sorted(pool, key=lambda i: (hashlib.sha256(f"{key}:{i}".encode()).digest(), i))

    if calibration + held_out > len(ids):
        raise ValueError("not enough eligible images for both splits")
    cal = ranked(ids, seed)[:calibration]
    rest = [i for i in ids if i not in set(cal) and i not in set(calibration_only)]
    if held_out > len(rest):
        raise ValueError("not enough eligible images for the held-out split")
    held = ranked(rest, seed if held_out_seed is None else held_out_seed)[:held_out]
    if set(cal) & set(held) or set(held) & set(calibration_only) or (set(cal) | set(held)) & out:
        raise ValueError("calibration and held-out overlap, or use an excluded or calibration-only image")

    def digest(part):
        return hashlib.sha256(json.dumps(part).encode()).hexdigest()

    return {"status": status, "seed": seed, "calibration_seed": seed,
            "held_out_seed": seed if held_out_seed is None else held_out_seed,
            "calibration": cal, "held_out": held, "calibration_sha256": digest(cal), "held_out_sha256": digest(held),
            "excluded": sorted(exclude), "excluded_crowd_only": sorted(crowd_only),
            "calibration_only": sorted(calibration_only), "population": len(images), "eligible": len(ids)}


PENDING = "pending"
POLICIES = ("B0", "B1", "B2", "B3", "B4", "B5")


def build_manifest(design, arms=None):
    """A held-out run manifest from a design file. Every block repeats each policy arm once (B0-B5 by default, or the
    arm list `arms`, or the design's `arm_list`, for example the nine frozen E3 arms); each policy arm has its own
    helper-only control; arm order is shuffled by the seed and control-first alternates by block. Fields that depend on
    OD1 to OD3 stay explicit `pending` markers. The output is a draft unless the design has `status: approved` and no
    pending marker anywhere (seed, blocks, digests and the other design fields)."""
    names = tuple(arms or design.get("arm_list") or POLICIES)
    seed, blocks = design.get("seed", PENDING), design.get("blocks", PENDING)
    seeded = seed != PENDING
    rng = random.Random(seed) if seeded else None
    arms = []
    for block in range(1, (blocks if blocks != PENDING else 1) + 1):    # a pending block count shows one template block
        order = list(names)
        if seeded:
            rng.shuffle(order)
        for position, policy in enumerate(order, 1):
            control_first = (block % 2 == 1)
            pair_id = f"b{block}-{policy}"
            pair_arms = [(f"{pair_id}-control", "control"), (f"{pair_id}-policy", "policy")]
            if not control_first:
                pair_arms.reverse()
            for slot, (arm_id, kind) in enumerate(pair_arms, 1):
                arms.append({"arm_id": arm_id, "block": block, "position": position, "pair": pair_id, "kind": kind,
                             "policy": policy if kind == "policy" else None, "slot": slot,
                             "wire_run_id": f"derived: wire_run_id(<run name>, {arm_id})"})
    fields = ("runtime_config_sha256", "policy_config_sha256", "dataset_sha256", "schedule_sha256",
              "model_manifest_sha256", "link_condition", "held_out_split", "approved_settings", "foreground_schedule",
              "repeats_per_policy", "uncertainty_rule", "disrupted_run_rule", "miss_budget")
    has_pending = not seeded or blocks == PENDING or any(
        design.get(name, PENDING) == PENDING or str(design.get(name)).startswith(PENDING) for name in fields)
    approved = design.get("status") == "approved" and not has_pending
    return {"status": "approved" if approved else "draft",
            "layer": "approved manifest from a design with no pending marker" if approved
            else "draft manifest: not an approved or frozen design",
            "seed": seed, "blocks": blocks,
            "order": "shuffled by the seed within each block" if seeded else
                     "canonical placeholder order; shuffled by the seed once it is set (OD3)",
            "arms": arms,
            "digests": {name: design.get(name, PENDING) for name in
                        ("runtime_config_sha256", "policy_config_sha256", "dataset_sha256", "schedule_sha256",
                         "model_manifest_sha256")},
            "link_condition": design.get("link_condition", PENDING),
            "pending": {name: design.get(name, PENDING) for name in
                        ("held_out_split", "approved_settings", "foreground_schedule", "repeats_per_policy",
                         "uncertainty_rule", "disrupted_run_rule", "miss_budget")},
            "variants": "separate manifest (seq-nano, par-nano are not part of the six-policy comparison)"}


# Quality rule table (C4): Tiny detector on the approved calibration split --------------------------------


def quality_table(results, annotations, score_thresholds, overlap_thresholds, person_class_id=0):
    """results: image id -> detections. Per (score, overlap): person-detection rate on present images and the
    false-alarm rate on absent images."""
    table = []
    for score in score_thresholds:
        for overlap in overlap_thresholds:
            present = hit = absent = alarm = 0
            for image_id, detections in results.items():
                scored = score_image(detections, annotations[image_id], score_threshold=score,
                                     overlap_threshold=overlap, person_class_id=person_class_id)
                if scored["truth"] == "present":
                    present += 1
                    hit += scored["useful"]
                else:
                    absent += 1
                    alarm += not scored["useful"]
            table.append({"score_threshold": score, "overlap_threshold": overlap, "present_images": present,
                          "detection_rate": pct(hit, present), "absent_images": absent,
                          "false_alarm_rate": pct(alarm, absent)})
    return table


QUALITY_LAYER = "workstation Tiny detector, CPU provider, calibration split only (not a board result)"
DEFAULT_SCORES = (0.10, 0.15, 0.20, 0.25, 0.30, 0.35, 0.40, 0.50, 0.60, 0.70, 0.80)
DEFAULT_OVERLAPS = (0.5,)
DETECTOR_KEYS = ("class_id", "confidence", "xmin", "ymin", "xmax", "ymax")


def propose_threshold(table, overlap):
    """A proposal for the owner, not a selection: the score threshold that maximizes detection rate minus false
    alarm rate (Youden's J) at `overlap`, ties to the lower threshold."""
    rows = [r for r in table if r["overlap_threshold"] == overlap and r["detection_rate"] is not None
            and r["false_alarm_rate"] is not None]
    if not rows:
        return None
    best = max(rows, key=lambda r: (r["detection_rate"] - r["false_alarm_rate"], -r["score_threshold"]))
    return {"rule": "maximize detection_rate - false_alarm_rate (Youden J) at the overlap threshold, ties to the "
                    "lower score threshold; a proposal for owner approval, never applied automatically",
            "overlap_threshold": overlap, "score_threshold": best["score_threshold"],
            "detection_rate": best["detection_rate"], "false_alarm_rate": best["false_alarm_rate"]}


def quality_text(report):
    split_info, truth = report["split"], report["truth"]
    lines = [f"C4 quality rule table. Layer: {report['layer']}.",
             f"Split: {split_info['calibration_images']} calibration images, split status {split_info['status']}, "
             f"calibration_sha256 {split_info['calibration_sha256']}.",
             f"Truth: {truth['present']} present, {truth['absent']} absent images; present = at least one non-crowd "
             "person annotation, crowd regions ignored.", "",
             "score  overlap  present  detection_rate  absent  false_alarm_rate"]
    lines += [f"{r['score_threshold']:<6} {r['overlap_threshold']:<8} {r['present_images']:<8} "
              f"{fmt(r['detection_rate']):<15} {r['absent_images']:<7} {fmt(r['false_alarm_rate'])}"
              for r in report["table"]]
    proposals = report.get("proposal") or {}
    for prop in ([proposals] if "score_threshold" in proposals else [p for p in proposals.values() if p]):
        lines += ["", f"Proposal (owner decides): score threshold {prop['score_threshold']} at overlap "
                      f"{prop['overlap_threshold']} (detection {fmt(prop['detection_rate'])}, false alarm "
                      f"{fmt(prop['false_alarm_rate'])}); rule: {prop['rule']}"]
    return "\n".join(lines) + "\n"


def fetch_jpeg(path, url, opener=None):
    """The image file at `path`, downloaded from `url` when missing. Returns its bytes."""
    path = Path(path)
    if not path.exists():
        import urllib.request
        path.parent.mkdir(parents=True, exist_ok=True)
        with (opener or urllib.request.urlopen)(url, timeout=60) as response:
            raw = response.read(MAX_JPEG_BYTES + 1)
        if not raw.startswith(b"\xff\xd8") or len(raw) > MAX_JPEG_BYTES:
            raise ValueError(f"image download failed the JPEG or size check: {url}")
        path.write_bytes(raw)
    return path.read_bytes()


def run_quality(split_path, annotations_path, root, out_dir, *, scores=DEFAULT_SCORES, overlaps=DEFAULT_OVERLAPS,
                detector=None, opener=None, max_pixels=4_194_304, base_url=COCO_BASE_URL):
    """C4 over the calibration images of an approved split. `detector.infer(jpeg, max_pixels)` returns
    (detections, timings); the default is the workstation Tiny detector on the CPU provider. The held-out list is
    never read. Writes `detections.json`, `calibration-dataset.json`, `quality.json` and `quality.txt`."""
    split_data = json.loads(Path(split_path).read_text(encoding="utf-8"))
    if split_data.get("status") != "approved":
        raise PermissionError(f"quality not run: split status is {split_data.get('status')!r}; "
                              "an approved split (OD2) is required")
    root, out_dir = Path(root), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    truth = load_annotations(annotations_path)
    meta = {i["id"]: i for i in json.loads(Path(annotations_path).read_text(encoding="utf-8"))["images"]}
    if detector is None:
        from .detector import Detector, ModelOptions
        detector = Detector("tiny", root, ModelOptions(("CPUExecutionProvider",), 4))
    calibration = list(split_data["calibration"])
    results, entries = {}, []
    for image_id in calibration:
        rel = f"val2017/{meta[image_id]['file_name']}"
        jpeg = fetch_jpeg(root / rel, base_url + rel, opener)
        entries.append({"id": image_id, "path": rel, "sha256": hashlib.sha256(jpeg).hexdigest()})
        detections, _ = detector.infer(jpeg, max_pixels)
        results[image_id] = [d if isinstance(d, dict) else {k: getattr(d, k) for k in DETECTOR_KEYS}
                             for d in detections]
    table = quality_table(results, truth, list(scores), list(overlaps))
    present = sum(1 for i in calibration if truth[i]["eligible"])
    annotation_sha = hashlib.sha256(Path(annotations_path).read_bytes()).hexdigest()
    proposal = {str(o): propose_threshold(table, o) for o in overlaps}
    report = {"layer": QUALITY_LAYER, "status": "draft: a table for the owner, nothing is selected",
              "split": {"path": str(split_path), "status": split_data["status"], "calibration_images": len(calibration),
                        "calibration_sha256": split_data["calibration_sha256"], "held_out_read": False},
              "annotation_sha256": annotation_sha, "truth": {"present": present, "absent": len(calibration) - present},
              "detector_score_floor": 0.1, "table": table,
              "proposal": next(iter(proposal.values())) if len(proposal) == 1 else proposal}
    dump(results, out_dir / "detections.json")
    dump({"dataset": "COCO 2017 validation", "split": "week3-calibration", "source": "https://cocodataset.org/#download",
          "seed": split_data["calibration_seed"], "selection": "the calibration list of the approved split",
          "split_calibration_sha256": split_data["calibration_sha256"], "image_base_url": base_url,
          "annotation": {"path": "annotations/instances_val2017.json", "sha256": annotation_sha}, "images": entries},
         out_dir / "calibration-dataset.json")
    dump(report, out_dir / "quality.json")
    (out_dir / "quality.txt").write_text(quality_text(report), encoding="utf-8")
    return report


# CLI ----------------------------------------------------------------------------------------------------


def dump(obj, path=None):
    text = json.dumps(obj, indent=1, sort_keys=True) + "\n"
    if path:
        Path(path).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="fleetmesh.evaluation", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("score")
    s.add_argument("--pi", type=Path, required=True)
    s.add_argument("--annotations", type=Path, required=True)
    s.add_argument("--scoring", type=Path, required=True)
    s.add_argument("--out", type=Path)
    s = sub.add_parser("summarize")
    s.add_argument("--pi", type=Path, required=True)
    s.add_argument("--jetson", type=Path)
    s.add_argument("--scored", type=Path, help="output of `score`")
    s.add_argument("--out", type=Path)
    s = sub.add_parser("foreground")
    s.add_argument("--foreground", type=Path, required=True)
    s.add_argument("--schedule", type=Path, required=True)
    s.add_argument("--out", type=Path)
    s = sub.add_parser("pair")
    for name in ("treatment-foreground", "treatment-jetson", "control-foreground", "control-jetson", "schedule"):
        s.add_argument(f"--{name}", type=Path, required=True)
    s.add_argument("--policy", required=True)
    s.add_argument("--out", type=Path)
    s = sub.add_parser("sweep")
    s.add_argument("--points", type=Path, required=True, help="JSON list of per-point records")
    s.add_argument("--out-dir", type=Path, required=True)
    s = sub.add_parser("split")
    s.add_argument("--dataset", type=Path, help="a dataset manifest; its images are the population")
    s.add_argument("--annotations", type=Path, help="COCO instances file: population is its images and crowd-only "
                   "images are excluded (use instead of --dataset)")
    s.add_argument("--seed", type=int, required=True, help="calibration seed")
    s.add_argument("--held-out-seed", type=int, help="held-out seed (must differ from --seed)")
    s.add_argument("--calibration", type=int, required=True)
    s.add_argument("--held-out", type=int, required=True)
    s.add_argument("--exclude", type=Path, help="JSON list of IDs to exclude")
    s.add_argument("--exclude-manifest", type=Path, action="append", default=[], help="dataset manifests whose images are excluded (the smoke set)")
    s.add_argument("--calibration-only-manifest", type=Path, action="append", default=[],
                   help="dataset manifests whose images may be calibration but never held-out (the profiling images)")
    s.add_argument("--status", default="draft", choices=("draft", "approved"))
    s.add_argument("--out", type=Path)
    s = sub.add_parser("manifest")
    s.add_argument("--design", type=Path, required=True)
    s.add_argument("--out", type=Path)
    s = sub.add_parser("heldout-dataset", help="verified fetch of the approved held-out JPEGs (task T2); refuses, never drops")
    s.add_argument("--ids", type=Path, required=True, help="heldout-ids.json (the approved IDs; no image is read before this)")
    s.add_argument("--annotations", type=Path, required=True, help="the pinned instances_val2017.json")
    s.add_argument("--root", type=Path, required=True, help="a NEW private directory for the images (val2017/ is created in it)")
    s.add_argument("--out", type=Path, required=True, help="the COCO-format manifest to write")
    s.add_argument("--profile", type=Path, required=True, help="the runtime profile (shared.max_jpeg_bytes, shared.max_pixels)")
    s = sub.add_parser("quality", help="C4: Tiny detector (CPU) over the calibration images of an approved split")
    s.add_argument("--split", type=Path, required=True)
    s.add_argument("--annotations", type=Path, required=True)
    s.add_argument("--root", type=Path, required=True,
                   help="artifact root with yolox_tiny.onnx and val2017/ (images are fetched when missing)")
    s.add_argument("--out-dir", type=Path, required=True)
    s.add_argument("--scores", type=float, nargs="+", default=list(DEFAULT_SCORES))
    s.add_argument("--overlaps", type=float, nargs="+", default=list(DEFAULT_OVERLAPS))
    args = parser.parse_args(argv)
    if args.command == "score":
        scoring = load_scoring(args.scoring)
        scored = score_trace(read_trace(args.pi), load_annotations(args.annotations), scoring)
        dump({"scoring_status": scoring["status"], "scored": scored}, args.out)
    elif args.command == "summarize":
        scored = json.loads(args.scored.read_text())["scored"] if args.scored else None
        dump(summarize_requester(read_trace(args.pi), read_trace(args.jetson) if args.jetson else None, scored), args.out)
    elif args.command == "foreground":
        jobs = len(json.loads(args.schedule.read_text())["jobs"])
        dump(foreground_summary(read_trace(args.foreground), jobs), args.out)
    elif args.command == "pair":
        jobs = len(json.loads(args.schedule.read_text())["jobs"])
        dump(pair({"foreground": read_trace(args.treatment_foreground), "jetson": read_trace(args.treatment_jetson)},
                  {"foreground": read_trace(args.control_foreground), "jetson": read_trace(args.control_jetson)},
                  policy=args.policy, scheduled_jobs=jobs), args.out)
    elif args.command == "sweep":
        table = sweep(json.loads(args.points.read_text()))
        args.out_dir.mkdir(parents=True, exist_ok=True)
        dump(table, args.out_dir / "sweep.json")
        (args.out_dir / "sweep.csv").write_text(sweep_csv(table))
        (args.out_dir / "sweep.txt").write_text(sweep_text(table, "B3 allowance sweep"))
    elif args.command == "split":
        if (args.dataset is None) == (args.annotations is None):
            parser.error("give exactly one of --dataset and --annotations")
        crowd = []
        if args.annotations is not None:
            truth = load_annotations(args.annotations)
            ids, crowd = sorted(truth), crowd_only_ids(truth)
        else:
            ids = [i["id"] for i in json.loads(args.dataset.read_text())["images"]]
        exclude = json.loads(args.exclude.read_text()) if args.exclude else []
        exclude += [i["id"] for m in args.exclude_manifest for i in json.loads(m.read_text())["images"]]
        only = sorted({i["id"] for m in args.calibration_only_manifest for i in json.loads(m.read_text())["images"]})
        dump(split(ids, seed=args.seed, calibration=args.calibration, held_out=args.held_out, exclude=exclude,
                   held_out_seed=args.held_out_seed, calibration_only=only, crowd_only=crowd, status=args.status),
             args.out)
    elif args.command == "manifest":
        dump(build_manifest(json.loads(args.design.read_text())), args.out)
    elif args.command == "heldout-dataset":
        from . import heldout_dataset
        limits = json.loads(args.profile.read_text(encoding="utf-8"))["shared"]
        try:
            record = heldout_dataset.build_dataset(args.ids, args.annotations, args.root, args.out,
                                                   max_jpeg_bytes=limits["max_jpeg_bytes"], max_pixels=limits["max_pixels"])
        except heldout_dataset.HeldoutFetchError as exc:
            parser.exit(2, chr(10).join(exc.failures) + chr(10))
        print(json.dumps({k: record[k] for k in ("sha256", "count", "annotation_sha256")}))
    elif args.command == "quality":
        try:
            run_quality(args.split, args.annotations, args.root, args.out_dir, scores=args.scores,
                        overlaps=args.overlaps)
        except PermissionError as exc:
            parser.exit(2, f"{exc}\n")
        sys.stdout.write((args.out_dir / "quality.txt").read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
