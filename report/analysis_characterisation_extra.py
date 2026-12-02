"""Derive additional characterisation numbers from retained evidence (read-only).

Writes data-characterisation-extra.json: per-stage service-time means, ORT profiler node counts, load-pilot per-trial
variability. Run:  python analysis_characterisation_extra.py [path-to-fleetmesh-runs]
"""
import json, sys, glob, statistics as st
from pathlib import Path
from collections import Counter

HERE = Path(__file__).resolve().parent
RUNS = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent.parent / "fleetmesh" / "runs"
PROF = RUNS / "foundations" / "profiles"
LOAD = RUNS / "foundations" / "load"
CPU = PROF / "week1-cpu-warm-c0c22b3-20261126T205636Z"
CUDA = PROF / "week1-jetson-accel-3fea0df-20261126T212015Z" / "profile-20261126T213339Z"


def text(p):
    b = Path(p).read_bytes()
    for e in ("utf-8-sig", "utf-16"):
        try:
            return b.decode(e)
        except Exception:
            pass
    raise ValueError(p)


def samples(p):
    return [r for r in (json.loads(l) for l in text(p).splitlines() if l.strip()) if r.get("event") == "model_sample"]


def stages(p):
    rs = samples(p)
    ms = lambda k: [r[k] / 1e6 for r in rs]
    out = {"n": len(rs)}
    for k in ("decode_ns", "preprocess_ns", "onnx_ns", "postprocess_ns", "service_ns"):
        v = ms(k)
        out[k[:-3]] = {"mean": st.mean(v), "p50": st.median(v)}
    s = out["decode"]["mean"] + out["preprocess"]["mean"] + out["onnx"]["mean"] + out["postprocess"]["mean"]
    out["stage_mean_sum"] = s
    out["untimed_remainder_mean"] = out["service"]["mean"] - s
    return out


def ort_events(p):
    d = json.loads(text(p))
    c = Counter()
    for e in d:
        if e.get("cat") == "Node":
            c[e.get("args", {}).get("provider", "?")] += 1
    names = Counter(e.get("cat") for e in d)
    return {"node_events_by_provider": dict(c), "categories": dict(names)}


def main():
    out = {"stages": {}, "ort_profile": {}}
    cfgs = {"Pi Tiny CPU 4t": CPU / "pi" / "warm-tiny-t4.jsonl", "Jetson Tiny CPU 6t": CPU / "jetson" / "warm-tiny-t6.jsonl",
            "Jetson Tiny CUDA 1t": CUDA / "warm-tiny-t1.jsonl", "Jetson Tiny CUDA 6t": CUDA / "warm-tiny-t6.jsonl"}
    for k, p in cfgs.items():
        out["stages"][k] = stages(p)
    for k, p in {"Jetson Tiny CUDA 1t": next(CUDA.glob("ort-tiny-t1_*.json")), "Jetson Tiny CPU 6t": next((CPU / "jetson").glob("ort-tiny-t6_*.json")),
                 "Pi Tiny CPU 4t": next((CPU / "pi").glob("ort-tiny-t4_*.json"))}.items():
        out["ort_profile"][k] = ort_events(p)
    # load pilot per-trial variability
    rows = json.loads((LOAD / "week1-load-pilot-20261126T214615Z" / "analysis-rows.json").read_text(encoding="utf-8"))
    g = {}
    for r in rows:
        if r["ramp"]:
            continue
        g.setdefault(round(r["rate"], 2), []).append(r)
    sweep = []
    for rate, v in sorted(g.items()):
        per = [r["ok"] / r["offered"] * 100 for r in v]
        sweep.append({"offered_per_s": rate, "trials": len(v), "offers": sum(r["offered"] for r in v), "ok": sum(r["ok"] for r in v),
                      "success_pct": 100 * sum(r["ok"] for r in v) / sum(r["offered"] for r in v), "success_pct_trials": per,
                      "ok_per_s": [r["okps"] for r in v], "p50_ms": [r["p50"] for r in v],
                      "refusals": sum(sum(r["other"].values()) for r in v)})
    out["load_sweep"] = sweep
    out["load_ramp"] = [{"rate": r["rate"], "okps": r["okps"], "offered": r["offered"], "ok": r["ok"]} for r in rows if r["ramp"]]
    (HERE / "data-characterisation-extra.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for k, v in out["stages"].items():
        print(k, {a: round(b["mean"], 2) for a, b in v.items() if isinstance(b, dict)}, "sum", round(v["stage_mean_sum"], 3), "rem", round(v["untimed_remainder_mean"], 4))
    print(out["ort_profile"])
    for s in sweep:
        print(s["offered_per_s"], s["offers"], s["ok"], round(s["success_pct"], 2), [round(x, 2) for x in s["success_pct_trials"]])


if __name__ == "__main__":
    main()


def paired():
    """Per-condition pooled results of the paired foreground trials (R-PAIR 8/s and 16/s, R-PAIRH 50 ms period)."""
    out = []
    spec = [("week1-paired-c0c22b3-20261126T235708Z", "8/s, 100 ms period"), ("week1-paired-c0c22b3-20261127T003015Z", "16/s, 100 ms period"),
            ("week1-paired-c0c22b3-20261127T014355Z", "8/s, 50 ms period")]
    for run, label in spec:
        for reg in ("steady", "variable"):
            rows = []
            for f in sorted((LOAD / run / "pairs").glob(f"pair-normal-{reg}-r*.json")):
                d = json.loads(text(f))
                b, s = d["baseline"], d["shared"]
                rows.append({"miss_b": b["foreground_misses"], "miss_s": s["foreground_misses"], "jobs": s["offered"],
                             "p95_b": b["successful_response_ns"]["p95"] / 1e6, "p95_s": s["successful_response_ns"]["p95"] / 1e6,
                             "p99_b": b["successful_response_ns"]["p99"] / 1e6, "p99_s": s["successful_response_ns"]["p99"] / 1e6,
                             "ovl": d["borrowed_onnx_executions_simultaneous_with_foreground_onnx"], "win": d["borrowed_onnx_executions_in_foreground_window"],
                             "fg_deadline_ms": s["run"]["deadline_ns"] / 1e6, "fg_period_cfg": s["mean_scheduled_offers_per_second"]})
            out.append({"run": run, "label": label, "regime": reg, "repeats": len(rows),
                        "misses_helper_only": sum(r["miss_b"] for r in rows), "misses_shared": sum(r["miss_s"] for r in rows), "jobs_per_arm_set": sum(r["jobs"] for r in rows),
                        "p95_helper_only": st.mean(r["p95_b"] for r in rows), "p95_shared": st.mean(r["p95_s"] for r in rows),
                        "p99_helper_only": st.mean(r["p99_b"] for r in rows), "p99_shared": st.mean(r["p99_s"] for r in rows),
                        "overlap_pooled_pct": 100 * sum(r["ovl"] for r in rows) / sum(r["win"] for r in rows),
                        "overlap_per_repeat_pct": [100 * r["ovl"] / r["win"] for r in rows],
                        "fg_deadline_ms": rows[0]["fg_deadline_ms"], "fg_offered_per_s": rows[0]["fg_period_cfg"]})
    return out


if __name__ == "__main__":
    j = json.loads((HERE / "data-characterisation-extra.json").read_text(encoding="utf-8"))
    j["paired"] = paired()
    (HERE / "data-characterisation-extra.json").write_text(json.dumps(j, indent=1), encoding="utf-8")
    for p in j["paired"]:
        print(p["label"], p["regime"], "miss", p["misses_helper_only"], p["misses_shared"], "/", p["jobs_per_arm_set"], "p95 %.1f->%.1f" % (p["p95_helper_only"], p["p95_shared"]),
              "ovl %.1f" % p["overlap_pooled_pct"], [round(x, 1) for x in p["overlap_per_repeat_pct"]], "fg dl", p["fg_deadline_ms"], "fg/s", p["fg_offered_per_s"])
