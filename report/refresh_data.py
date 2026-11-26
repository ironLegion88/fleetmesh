"""Rebuild the machine-readable parts of data.json from run directories.

Usage: python refresh_data.py   (reads fleetmesh/runs and the simulation outputs;
never contacts the boards). Hand-entered facts live in data.json under "static"
and are preserved.
"""
import json, re, glob, os
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent.parent                      # ...\Final Project
RUNS = PROJECT / "fleetmesh" / "runs"
SIMOUT = PROJECT / "FleetMesh-Presentation" / "sim" / "out"
DATA = HERE / "data.json"

IDS = {
    "cpu": "week1-cpu-warm-c0c22b3-20261126T205636Z",
    "cuda": "week1-jetson-accel-3fea0df-20261126T212015Z",
    "clock": "week1-clock-20261126T205355Z",
    "xprov": "week1-smoke-xprov-c0c22b3-20261126T214407Z",
    "load": "week1-load-pilot-20261126T214615Z",
    "direct": "week1-direct-c0c22b3",
}


def jl(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def svc(c):
    s = c["stage_ms"]["service_ms"]
    return {k: round(s[k], 2) for k in ("p50", "p95", "p99")} | {"onnx_p50": round(c["stage_ms"]["onnx_ms"]["p50"], 2)}


def profiles():
    out = []
    for c in jl(RUNS / IDS["cpu"] / "summary.json")["configs"]:
        out.append({"board": c["site"].capitalize(), "model": c["model"].capitalize(), "provider": "CPU (ORT %s)" % c["onnxruntime"],
                    "threads": c["threads"], "run": "cpu", "temp_c_max": c["temp_c_max"],
                    "events": sum(c["executed_providers"].values())} | svc(c))
    prof = RUNS / IDS["cuda"] / "profile-20261126T213339Z" / "summary.json"
    for c in jl(prof)["configs"]:
        if "CUDAExecutionProvider" in c["executed_providers"]:
            out.append({"board": "Jetson", "model": "Tiny", "provider": "CUDA (ORT %s)" % c["onnxruntime"], "threads": c["threads"],
                        "run": "cuda", "temp_c_max": c["temp_c_max"], "events": sum(c["executed_providers"].values()),
                        "cpu_fallback_nodes": c.get("cpu_fallback_nodes")} | svc(c))
    return out


def clock():
    b = jl(RUNS / IDS["clock"] / "bound-qual2.json")
    keep = {k: b[k] for k in b if not isinstance(b[k], (dict, list))}
    keep["client_max_E_ms"] = b["client"]["max_E_s"] * 1e3
    keep["samples"] = b["client"]["samples"]
    keep["window_s"] = round(b["client"]["window_s"], 1)
    return keep


def xprov():
    t = (RUNS / IDS["xprov"] / "max-diff.txt").read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"max confidence diff ([\d.eE+-]+) max coordinate diff ([\d.eE+-]+)", t)
    return {"max_conf_diff": float(m.group(1)), "max_coord_diff": float(m.group(2))}


def load():
    d = RUNS / IDS["load"]
    res = {"ramp": [], "sweep": [], "planned_cells": None, "planned_blocks": None}
    cap = jl(d / "capacity.json")
    for s in cap["steps"]:
        res["ramp"].append({"offered_per_s": round(s["offered_per_s"], 2), "success_per_s": round(s["success_per_s"], 2),
                            "statuses": s["statuses"]})
    res["ramp_capacity"] = round(cap["capacity_successful_per_s"], 2)
    plan = jl(d / "sweep-plan.json")
    res["planned_cells"] = len(plan["cells"]); res["planned_blocks"] = plan["blocks"]
    res["plan_capacity"] = plan["capacity"]
    for tdir in sorted(glob.glob(str(d / "b[0-9]*-*"))):
        f = Path(tdir) / "remote-summary.json"
        try:
            s = jl(f)
        except Exception:
            continue
        r = s["run"]
        res["sweep"].append({"trial": Path(tdir).name, "offered": s["offered"], "offered_per_s": s["mean_scheduled_offers_per_second"],
                             "success_per_s": round(s["successful_per_second"], 2), "statuses": s["statuses"],
                             "p50_ms": round(s["successful_response_ns"]["p50"] / 1e6, 1),
                             "p95_ms": round(s["successful_response_ns"]["p95"] / 1e6, 1),
                             "workers": r["workers"], "cap": r["in_flight_cap"]})
    return res


def sim():
    out = {}
    for f in sorted(glob.glob(str(SIMOUT / "*" / "summary.json"))):
        s = jl(f)
        out[s["scenario"]] = {"description": s["description"], "seeds": s["seeds"],
                              "comparison": {p: {k: v[k] for k in ("name", "timely_useful_rate_mean", "fg_miss_change_pp_mean",
                                                                   "helper_utilization_mean", "timely_rate_by_seed")}
                                             for p, v in s["comparison"].items()}}
    return out


def main():
    data = json.loads(DATA.read_text(encoding="utf-8")) if DATA.exists() else {}
    data["ids"] = IDS
    data["profiles"] = profiles()
    data["clock"] = clock()
    data["xprov"] = xprov()
    data["load"] = load()
    data["sim"] = sim()
    data.setdefault("static", {})
    DATA.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print("sweep trials found:", len(data["load"]["sweep"]), "of", data["load"]["planned_cells"] * data["load"]["planned_blocks"], "planned per arm (normal arm)")


if __name__ == "__main__":
    main()
