"""Read-only analysis of a held-out (E3) and fault (E4) run directory, from retained traces only.

    python -m fleetmesh.heldout_report --run <session folder under runs/policies/> --plan <plan.json> --annotations <instances_val2017.json>
        --scoring <scoring.json> --out runs/policies/heldout/week3-heldout-analysis-<UTC>

For every accepted held-out arm: the frozen scoring (`scoring.json`, the pinned annotation file) over all offered
observations, the requester summary, the foreground summary paired with the arm's own helper-only control, then per-block
tables, the mean, min-max and n per (condition, arm), the block-paired within-block differences (arm minus B4, arm minus
B0), the exclusions with their rule and evidence path, the control position per pair, the predicted against measured B4
admission, the figure data and the E4 tables. Nothing is selected, ranked or tested. A difference is called separated
only when every within-block difference has the same non-zero sign; otherwise the text is "not separated at n=<n>".
The word "matches" is never produced. Absolute ranges of different blocks are never compared: each block offers
different images.
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from . import evaluation, policy_boards as pb, run_layout

METRICS = ("timely_useful_rate_pp", "miss_delta_pp", "p99_delta_ms", "min_slack_treatment_ms")
SIMPLE_VS_B4 = ("B3-A100", "B3-A200", "B3-A400", "B2", "B5")
BORROWING = ("B1", "B2", "B3-A100", "B3-A200", "B3-A400", "B4", "B4-onnx", "B5")
HIGHER_IS_BETTER = {"timely_useful_rate_pp": True, "miss_delta_pp": False, "p99_delta_ms": False,
                    "min_slack_treatment_ms": True}


def spread(values):
    values = [v for v in values if v is not None]
    if not values:
        return {"mean": None, "min": None, "max": None, "n": 0}
    return {"mean": sum(values) / len(values), "min": min(values), "max": max(values), "n": len(values)}


def separated(diffs):
    """'separated' only when every within-block difference has the same non-zero sign; else 'not separated at n=<n>'."""
    values = [d for d in diffs if d is not None]
    n = len(values)
    if n >= 3 and (all(v > 0 for v in values) or all(v < 0 for v in values)):
        return f"separated ({'arm above' if values[0] > 0 else 'arm below'} the reference in all {n} blocks)"
    return f"not separated at n={n}"


def read(path):
    return evaluation.read_trace(path) if Path(path).exists() else None


def arm_dirs(rundir, specs, state):
    out = {}
    for spec in specs:
        entry = state["arms"].get(spec["name"])
        out[spec["name"]] = pb.accepted_dir(rundir, entry) if entry else None
    return out


def requester_record(pi, jetson, annotations, scoring, window_s):
    scored = evaluation.score_trace(pi, annotations, scoring)
    summary = evaluation.summarize_requester(pi, jetson, scored)
    offered = summary["offered"]
    refusals = summary.get("helper_refusals", {})
    admissions = [e for e in jetson if e.get("event_type") == "admission" and e.get("action") in ("accept", "refuse")]
    accepted = sum(e["action"] == "accept" for e in admissions)
    service = sum(e.get("service_ns", 0) for e in jetson if e.get("event_type") == "work_end")
    return {"offered": offered, "timely_valid_rate": summary["timely_valid_rate"],
            "timely_useful_rate": summary["timely_useful_rate"], "fallback_rate": summary["fallback_rate"],
            "retry_rate": summary["retry_rate"], "terminal_reasons": summary["terminal_reasons"],
            "refusals_over_offered": {k: v / offered for k, v in refusals.items()} if offered else {},
            "success_latency_ns": summary["success_latency_ns"],
            "terminal_failure_latency_ns": summary["terminal_failure_latency_ns"],
            "losing_work": summary.get("losing_work"), "borrowed_service_ms_per_s": service / 1e6 / window_s,
            "winner_routes": summary["winner_routes"], "helper_refusals": refusals,
            "measured_admission": accepted / len(admissions) if admissions else None,
            "helper_admission_decisions": len(admissions), "estimator": summary["estimator"]}


def build_records(rundir, plan, annotations, scoring):
    """One record per accepted held-out treatment arm with an accepted control, plus exclusion and E4 rows."""
    rundir = Path(rundir)
    state = json.loads((rundir / "state.json").read_text())
    specs = pb.expand_plan(plan)
    dirs = arm_dirs(rundir, specs, state)
    by_name = {s["name"]: s for s in specs}
    records, exclusions, e4 = [], [], []
    for name, entry in state["arms"].items():
        for attempt in entry["attempts"]:
            if attempt["status"] != "done":
                exclusions.append({"arm": name, "attempt": attempt["name"], "status": attempt["status"],
                                   "rule": attempt.get("reason"), "evidence": attempt["dir"],
                                   "correctness_finding": attempt.get("correctness_finding")})
    order = {}
    for spec in specs:
        if spec.get("pair") and spec.get("block") and spec["stage"].startswith("H-"):
            order.setdefault(spec["pair"], []).append(spec["kind"])
    for spec in specs:
        if spec["kind"] != "treatment" or not spec["stage"].startswith("H-"):
            continue
        t_dir, c_dir = dirs.get(spec["name"]), dirs.get(spec["name"] + "-control")
        base = {"condition": spec["condition"], "block": spec["block"], "arm": spec["arm"], "name": spec["name"],
                "label": spec.get("label"), "control_position": "first" if order[spec["pair"]][0] == "control" else "second"}
        if t_dir is None or c_dir is None:
            records.append({**base, "accepted": False})
            continue
        jobs = plan["conditions"][spec["condition"]]["jobs"]
        pi, jet, fg = (read(t_dir / f) for f in ("pi.jsonl", "jetson.jsonl", "foreground.jsonl"))
        c_jet, c_fg = read(c_dir / "jetson.jsonl"), read(c_dir / "foreground.jsonl")
        requester = requester_record(pi, jet, annotations, scoring, plan["window_s"])
        try:
            paired = evaluation.pair({"foreground": fg, "jetson": jet}, {"foreground": c_fg, "jetson": c_jet},
                                     policy=spec["policy"], scheduled_jobs=jobs)
        except ValueError as exc:
            records.append({**base, "accepted": False, "pairing_failed": str(exc)})
            continue
        manifest = json.loads((t_dir / "arm-manifest.json").read_text()) if (t_dir / "arm-manifest.json").exists() else {}
        verification = json.loads((t_dir / "verification.json").read_text()) if (t_dir / "verification.json").exists() else {}
        clock = json.loads((t_dir / "clock-bound.json").read_text()) if (t_dir / "clock-bound.json").exists() else {}
        records.append({
            **base, "accepted": True, "requester": requester, "pair": {k: paired[k] for k in (
                "delta_pp", "p95_delta_ms", "p99_delta_ms", "min_slack_ns")},
            "treatment_miss_rate": paired["treatment"]["miss_rate"], "control_miss_rate": paired["control"]["miss_rate"],
            "metrics": {
                "timely_useful_rate_pp": None if requester["timely_useful_rate"] is None else 100 * requester["timely_useful_rate"],
                "miss_delta_pp": paired["delta_pp"], "p99_delta_ms": paired["p99_delta_ms"],
                "min_slack_treatment_ms": None if paired["min_slack_ns"]["treatment"] is None
                else paired["min_slack_ns"]["treatment"] / 1e6},
            "provenance": {"requester_dataset_sha256": (manifest.get("requester") or {}).get("dataset_sha256"),
                           "sequence_sha256": (manifest.get("requester") or {}).get("sequence_sha256"),
                           "verified_clean": not any(verification.get(k) for k in ("mismatches", "disruptions", "findings"))
                           if verification else None},
            "clock_bound_ms": clock.get("CLOCK_UNCERTAINTY_MS")})
    for spec in specs:
        if spec["stage"] != "E4" or dirs.get(spec["name"]) is None:
            continue
        d = dirs[spec["name"]]
        e4.append(e4_row(spec, d, annotations, scoring, plan))
    return records, exclusions, e4


def aggregate(records):
    out = {}
    for rec in records:
        if rec.get("accepted"):
            out.setdefault((rec["condition"], rec["arm"]), []).append(rec)
    return {key: {m: spread([r["metrics"][m] for r in rows]) for m in METRICS} | {"blocks": sorted(r["block"] for r in rows)}
            for key, rows in out.items()}


def within_block(records, condition, arm, reference):
    """Block-paired differences (arm minus reference) per metric over the blocks where both arms are accepted."""
    rows = {(r["arm"], r["block"]): r for r in records if r.get("accepted") and r["condition"] == condition}
    blocks = sorted({b for (a, b) in rows if a == arm and (reference, b) in rows})
    result = {"blocks": blocks}
    for metric in METRICS:
        diffs = []
        for b in blocks:
            x, y = rows[(arm, b)]["metrics"][metric], rows[(reference, b)]["metrics"][metric]
            diffs.append(None if x is None or y is None else x - y)
        result[metric] = {"diffs": diffs, **spread(diffs), "verdict": separated(diffs)}
    return result


def offloading_verdict(diff):
    """Offloading did not pay only where every useful-rate difference is at or below zero while the miss-delta or the
    p99-delta differences are all above zero; otherwise 'not separated at n=<n>'."""
    useful = [d for d in diff["timely_useful_rate_pp"]["diffs"] if d is not None]
    cost = any(diff[m]["diffs"] and all(d is not None and d > 0 for d in diff[m]["diffs"]) for m in ("miss_delta_pp", "p99_delta_ms"))
    n = len(useful)
    if n >= 3 and all(d <= 0 for d in useful) and cost:
        return f"did not pay (no gain in all {n} blocks, a cost in all {n} blocks)"
    return f"not separated at n={n}"


def comparisons(records):
    out = {"vs_B4": [], "vs_B0": []}
    for condition in sorted({r["condition"] for r in records}):
        for arm in SIMPLE_VS_B4:
            out["vs_B4"].append({"condition": condition, "arm": arm, "reference": "B4",
                                 **within_block(records, condition, arm, "B4")})
        for arm in BORROWING:
            diff = within_block(records, condition, arm, "B0")
            out["vs_B0"].append({"condition": condition, "arm": arm, "reference": "B0", **diff,
                                 "offloading": offloading_verdict(diff)})
    return out


def b0_order_effect(records):
    return [{"condition": r["condition"], "block": r["block"], "control_position": r["control_position"],
             "miss_delta_pp": r["metrics"]["miss_delta_pp"], "p99_delta_ms": r["metrics"]["p99_delta_ms"]}
            for r in records if r.get("accepted") and r["arm"] == "B0"]


def predicted_vs_measured(records, design):
    rows = []
    for condition, cond in design["conditions"].items():
        for arm, key in (("B4", "B4"), ("B4-onnx", "B4-onnx")):
            measured = [r["requester"]["measured_admission"] for r in records
                        if r.get("accepted") and r["condition"] == condition and r["arm"] == arm]
            rows.append({"condition": condition, "arm": arm,
                         "predicted_replay_fraction": cond["predicted_admission_replay"][key]["fraction"],
                         "measured_admission_fraction_per_block": measured,
                         "definition": "helper admission decisions that were accepted, over accept and refuse decisions"})
    return rows


def e4_row(spec, d, annotations, scoring, plan):
    pi, jet, fg = (read(d / f) for f in ("pi.jsonl", "jetson.jsonl", "foreground.jsonl"))
    requester = requester_record(pi, jet, annotations, scoring, plan["window_s"])
    ends = [e for e in pi if e.get("event_type") == "rpc_end"]
    statuses = Counter((e.get("status"), e.get("status_source"), e.get("disposition")) for e in ends)
    queues = [e for e in jet if e.get("event_type") == "queue"]
    check = json.loads((d / "check.json").read_text()) if (d / "check.json").exists() else {}
    work_ends = [e for e in pi if e.get("event_type") == "work_end"]
    return {"arm": spec["name"], "case": spec["case"], "policy": spec["policy"], "label": spec.get("label"),
            "requester": requester,
            "attempt_statuses": {"/".join(str(p) for p in k): v for k, v in statuses.items()},
            "retries": sum(1 for e in pi if e.get("event_type") == "rpc_start" and e.get("attempt_number", 1) > 1),
            "queue_max_pending": max((e.get("pending", 0) for e in queues), default=0),
            "queue_expiries": sum(1 for e in queues if e.get("action") == "expire"),
            "cancellations": sum(1 for e in ends if e.get("status") == "CANCELLED"),
            "pi_losing_work_count": len(work_ends),
            "par_withdrawal": check.get("par_withdrawal"),
            "disconnect_reset": check.get("disconnect_reset"),
            "unobserved_send": check.get("unobserved_send"),
            "foreground": evaluation.foreground_summary(fg, plan["conditions"][spec["condition"]]["jobs"]) if fg else None}


def e4_cases(rows):
    out = {}
    for row in rows:
        out.setdefault(row["case"], {})[row["policy"] + ("-wr" if row["arm"].endswith("-wr") else "")] = row
    return out


# Figures: plain SVG, no dependencies -------------------------------------------------------------------------


def scatter_svg(points, xlabel, ylabel, title, joined=()):
    """`points`: [{label, x, y, xmin, xmax, ymin, ymax}] (mean with min-max bars); `joined`: label sequences to connect."""
    pts = [p for p in points if p["x"] is not None and p["y"] is not None]
    if not pts:
        return f"<svg xmlns='http://www.w3.org/2000/svg' width='400' height='60'><text x='10' y='30'>{title}: no data</text></svg>"
    xs = [v for p in pts for v in (p["xmin"], p["xmax"])]
    ys = [v for p in pts for v in (p["ymin"], p["ymax"])]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    sx = lambda v: 60 + (v - x0) / ((x1 - x0) or 1) * 520       # noqa: E731
    sy = lambda v: 330 - (v - y0) / ((y1 - y0) or 1) * 280       # noqa: E731
    out = [f"<svg xmlns='http://www.w3.org/2000/svg' width='640' height='400' font-family='sans-serif' font-size='11'>",
           f"<text x='60' y='20' font-size='13'>{title}</text>",
           f"<text x='320' y='385' text-anchor='middle'>{xlabel} (range {x0:.3g} to {x1:.3g})</text>",
           f"<text x='15' y='190' transform='rotate(-90 15 190)' text-anchor='middle'>{ylabel} (range {y0:.3g} to {y1:.3g})</text>",
           "<rect x='60' y='50' width='520' height='280' fill='none' stroke='#888'/>"]
    by = {p["label"]: p for p in pts}
    for seq in joined:
        line = [by[a] for a in seq if a in by]
        if len(line) > 1:
            out.append("<polyline fill='none' stroke='#555' points='" + " ".join(f"{sx(p['x']):.1f},{sy(p['y']):.1f}" for p in line) + "'/>")
    for p in pts:
        out.append(f"<line x1='{sx(p['xmin']):.1f}' x2='{sx(p['xmax']):.1f}' y1='{sy(p['y']):.1f}' y2='{sy(p['y']):.1f}' stroke='#aaa'/>")
        out.append(f"<line y1='{sy(p['ymin']):.1f}' y2='{sy(p['ymax']):.1f}' x1='{sx(p['x']):.1f}' x2='{sx(p['x']):.1f}' stroke='#aaa'/>")
        out.append(f"<circle cx='{sx(p['x']):.1f}' cy='{sy(p['y']):.1f}' r='4' fill='#1f77b4'/>")
        out.append(f"<text x='{sx(p['x']) + 6:.1f}' y='{sy(p['y']) - 6:.1f}'>{p['label']}</text>")
    return "\n".join(out) + "\n</svg>\n"


def figure_points(agg, condition, x_metric):
    points = []
    for (cond, arm), row in sorted(agg.items()):
        if cond != condition:
            continue
        x, y = row[x_metric], row["timely_useful_rate_pp"]
        points.append({"label": arm, "x": x["mean"], "y": y["mean"], "xmin": x["min"], "xmax": x["max"],
                       "ymin": y["min"], "ymax": y["max"]})
    return points


def slack_text(agg, condition):
    return [f"{arm}: treatment minimum slack mean {row['min_slack_treatment_ms']['mean']} ms "
            f"(min-max {row['min_slack_treatment_ms']['min']} to {row['min_slack_treatment_ms']['max']}, n={row['min_slack_treatment_ms']['n']})"
            for (cond, arm), row in sorted(agg.items()) if cond == condition]


def render_text(report):
    lines = ["# Held-out analysis (read-only, from retained traces)", "",
             "Rates are over every offered observation; the foreground miss rate is over every scheduled job. No significance "
             "claim, interval, ranking or selection. 'Separated' means every within-block difference has the same non-zero "
             "sign; otherwise 'not separated at n=<n>'. About 4 of 40 comparisons will separate by chance with 3 blocks.", ""]
    for (cond, arm), row in sorted(report["aggregate"].items()):
        u, m, p = row["timely_useful_rate_pp"], row["miss_delta_pp"], row["p99_delta_ms"]
        lines.append(f"- {cond} {arm}: useful {u['mean']:.2f} pp (min-max {u['min']:.2f} to {u['max']:.2f}, n={u['n']}); "
                     f"miss delta {m['mean']:.3f} pp ({m['min']:.3f} to {m['max']:.3f}); p99 delta {p['mean']:.2f} ms "
                     f"({p['min']:.2f} to {p['max']:.2f})")
    lines += ["", "## Simple admission against B4 (within-block, arm minus B4)"]
    for c in report["comparisons"]["vs_B4"]:
        lines.append(f"- {c['condition']} {c['arm']} (blocks {c['blocks']}): " + "; ".join(
            f"{m} mean {c[m]['mean']:.3g} [{c[m]['min']:.3g}, {c[m]['max']:.3g}] {c[m]['verdict']}" for m in METRICS
            if c[m]["n"]))
    lines += ["", "## Offloading against B0 (within-block, arm minus B0)"]
    for c in report["comparisons"]["vs_B0"]:
        lines.append(f"- {c['condition']} {c['arm']}: {c['offloading']}")
    lines += ["", "## B0 against its own control: the control-position (order) effect plus noise"]
    for r in report["b0_order_effect"]:
        lines.append(f"- {r['condition']} block {r['block']} (control {r['control_position']}): miss delta {r['miss_delta_pp']} pp, p99 delta {r['p99_delta_ms']} ms")
    lines += ["", "## Exclusions"] + [f"- {e['arm']} {e['attempt']} {e['status']}: {e['rule']} (evidence {e['evidence']})"
                                      for e in report["exclusions"]]
    lines += ["", "## Predicted against measured B4 admission"] + [
        f"- {r['condition']} {r['arm']}: predicted {r['predicted_replay_fraction']:.3f}, measured per block {r['measured_admission_fraction_per_block']}"
        for r in report["predicted_vs_measured"]]
    return "\n".join(lines) + "\n"


def analyse(rundir, plan, design, annotations, scoring):
    records, exclusions, e4 = build_records(rundir, plan, annotations, scoring)
    agg = aggregate(records)
    return {"records": records, "aggregate": agg, "comparisons": comparisons(records), "b0_order_effect": b0_order_effect(records),
            "exclusions": exclusions, "predicted_vs_measured": predicted_vs_measured(records, design), "e4": e4,
            "e4_cases": e4_cases(e4),
            "incomplete_blocks": sorted({(r["condition"], r["block"]) for r in records if not r.get("accepted")})}


def write_outputs(report, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    serial = {k: v for k, v in report.items() if k != "aggregate"}
    serial["aggregate"] = {f"{c}/{a}": v for (c, a), v in report["aggregate"].items()}
    (out / "analysis.json").write_text(json.dumps(serial, indent=1, sort_keys=True, default=str))
    (out / "analysis.txt").write_text(render_text(report))
    for cond in sorted({c for c, _ in report["aggregate"]}):
        joined = [("B3-A100", "B3-A200", "B3-A400")]
        (out / f"key-plot-{cond}.svg").write_text(scatter_svg(
            figure_points(report["aggregate"], cond, "miss_delta_pp"), "foreground miss delta (pp)",
            "timely useful rate (pp)", f"{cond}: useful rate against incremental foreground misses", joined))
        (out / f"p99-plot-{cond}.svg").write_text(scatter_svg(
            figure_points(report["aggregate"], cond, "p99_delta_ms"), "foreground p99 delta (ms)",
            "timely useful rate (pp)", f"{cond}: useful rate against the p99 delta", joined))
        (out / f"slack-{cond}.txt").write_text("\n".join(slack_text(report["aggregate"], cond)) + "\n")
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Held-out and fault run analysis (read-only)")
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--design", type=Path, required=True, help="the design folder (heldout-design.json)")
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--scoring", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="a new directory (never overwritten)")
    args = parser.parse_args(argv)
    for name in ("run", "plan", "design", "annotations", "scoring"):          # an old flat path is mapped and printed
        setattr(args, name, run_layout.resolve_arg(getattr(args, name)))
    plan = json.loads(args.plan.read_text())
    design = json.loads((args.design / "heldout-design.json").read_text())
    report = analyse(args.run, plan, design, evaluation.load_annotations(args.annotations), evaluation.load_scoring(args.scoring))
    write_outputs(report, args.out)
    print(f"analysis written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
