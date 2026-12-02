"""Collect the held-out comparison and the policy-level fault runs into report/data-heldout.json.

Reads the retained analysis and the raw Pi traces under fleetmesh/runs/policies/heldout/ (private, ignored by Git)
and writes one small JSON file that the report figures and the deck read.

    python refresh_heldout.py [path-to-fleetmesh-runs]
"""
import json, sys, statistics as st
from pathlib import Path
from collections import defaultdict, Counter

HERE = Path(__file__).resolve().parent
RUNS = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent.parent / "fleetmesh" / "runs"
HELD = RUNS / "policies" / "heldout"
ANALYSIS = HELD / "week3-heldout-analysis-20261129T172922Z" / "analysis.json"
BOARD = HELD / "week3-board-458fa0f-20261129T125002Z"
OUT = HERE / "data-heldout.json"


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def main():
    A = json.loads(ANALYSIS.read_text(encoding="utf-8"))
    out = {"source": {"board_run": BOARD.name, "analysis": ANALYSIS.parent.name}}

    # Per condition and arm: the four headline metrics over three blocks, plus requester-side means.
    arms = {}
    for key, v in A["aggregate"].items():
        cond, arm = key.split("/")
        arms.setdefault(cond, {})[arm] = {
            m: {k: v[m][k] for k in ("mean", "min", "max")}
            for m in ("timely_useful_rate_pp", "p99_delta_ms", "min_slack_treatment_ms", "miss_delta_pp")
        }
        arms[cond][arm]["blocks"] = v["blocks"]
    by = defaultdict(list)
    for r in A["records"]:
        by[(r["condition"], r["arm"])].append(r)
    for (cond, arm), rs in by.items():
        q = [r["requester"] for r in rs]
        a = arms[cond][arm]
        a["admission_pct"] = mean([x.get("measured_admission") * 100 if x.get("measured_admission") is not None else None for x in q])
        a["borrowed_ms_per_s"] = mean([x.get("borrowed_service_ms_per_s") for x in q])
        a["fallback_pct"] = mean([x.get("fallback_rate", 0) * 100 for x in q])
        a["valid_pct"] = mean([x.get("timely_valid_rate", 0) * 100 for x in q])
        a["success_p50_ms"] = mean([x["success_latency_ns"]["p50"] / 1e6 for x in q if x.get("success_latency_ns")])
        a["success_p99_ms"] = mean([x["success_latency_ns"]["p99"] / 1e6 for x in q if x.get("success_latency_ns")])
        a["lost"] = sum(240 - round(x["timely_valid_rate"] * 240) for x in q)
    out["arms"] = arms
    out["predicted_vs_measured"] = A["predicted_vs_measured"]

    # Start-of-arm losses: terminal outcome by offer index over the accepted treatment arms.
    lost_by_index = Counter()
    first_latency = defaultdict(list)
    n_arms = 0
    for r in A["records"]:
        # a repeated arm is accepted as its -a1 attempt; the first attempt failed the checker
        acc = BOARD / "arms" / (r["name"] + "-a1")
        f = (acc if acc.exists() else BOARD / "arms" / r["name"]) / "pi.jsonl"
        if not f.exists():
            continue
        n_arms += 1
        offers = {}
        for line in f.open(encoding="utf-8"):
            e = json.loads(line)
            if e["event_type"] == "offer":
                offers[e["request_id"]] = e["schedule_index"]
            elif e["event_type"] == "app_terminal":
                idx = offers.get(e["request_id"])
                if e["reason"] != "SUCCESS":
                    lost_by_index[idx] += 1
                if r["arm"] == "B1" and idx is not None and idx < 12:
                    first_latency[idx].append(e["latency_ns"] / 1e6)
    out["cold_start"] = {
        "arms": n_arms,
        "lost_total": sum(lost_by_index.values()),
        "lost_by_offer_index": {str(k): v for k, v in sorted(lost_by_index.items())},
        "b1_latency_ms_by_offer_index": {str(k): st.median(v) for k, v in sorted(first_latency.items())},
    }

    # Policy-level fault runs: one row per case and policy.
    e4 = []
    for case, pols in A["e4_cases"].items():
        for pol, v in pols.items():
            q = v.get("requester") or {}
            e4.append({
                "case": case, "policy": pol, "arm": v["arm"],
                "useful_pct": (q.get("timely_useful_rate") or 0) * 100,
                "valid_pct": (q.get("timely_valid_rate") or 0) * 100,
                "fallback_pct": (q.get("fallback_rate") or 0) * 100,
                "cancellations": v.get("cancellations"),
                "pi_inferences": v.get("pi_losing_work_count"),
                "fg_missed": v["foreground"]["missed"],
                "fg_min_slack_ms": v["foreground"]["min_slack_ns"] / 1e6,
            })
    out["e4"] = e4
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print("wrote", OUT, "arms", n_arms, "lost", out["cold_start"]["lost_total"], "e4 rows", len(e4))


if __name__ == "__main__":
    main()
