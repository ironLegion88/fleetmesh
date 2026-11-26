"""CLI: python -m fleetmesh_sim list | run <scenario|all> [--policies B0,B1] [--seeds 1,2,3] [--out DIR] [--no-trace]"""
import argparse
import json
import os
import sys

from . import DISCLAIMER
from .calibration import RUN_CPU, RUN_CUDA, RUN_CLOCK
from .engine import Sim, World, POLICIES, POLICY_NAMES
from .output import metrics, fg_delta, trace
from .scenarios import SCENARIOS


def run_scenario(sc, policies, seeds, out, write_trace=True, all_traces=False):
    per_seed = []
    for si, seed in enumerate(seeds):
        world = World(sc, seed)
        res = {}
        for p in policies:
            sim = Sim(sc, p, seed, world).run_all()
            res[p] = metrics(sim)
            if write_trace and (si == 0 or all_traces):
                d = os.path.join(out, sc.name, "seed%d" % seed)
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, p + ".trace.json"), "w") as f:
                    json.dump(trace(sim, seed), f, separators=(",", ":"))
        base = res.get("B0")
        if base is None:
            base = metrics(Sim(sc, "B0", seed, world).run_all())
        for p in policies:
            res[p]["foreground_interference"] = fg_delta(res[p], base)
        per_seed.append({"seed": seed, "policies": res})
    agg = {}
    for p in policies:
        rows = [s["policies"][p] for s in per_seed]
        mean = lambda xs: round(sum(xs) / len(xs), 5)
        agg[p] = {"name": POLICY_NAMES[p],
                  "timely_useful_rate_mean": mean([r["timely_useful_rate"] for r in rows]),
                  "deadline_miss_rate_mean": mean([r["deadline_miss_rate"] for r in rows]),
                  "fg_miss_change_pp_mean": mean([r["foreground_interference"]["fg_miss_change_pp"] for r in rows]),
                  "fg_miss_rate_mean": mean([r["foreground_interference"]["fg_miss_rate_with_borrowing"] for r in rows]),
                  "helper_utilization_mean": mean([sum(h["utilization"] for h in r["helpers"]) / len(r["helpers"]) for r in rows]),
                  "helper_queue_depth_mean": mean([sum(h["queue_depth_mean"] for h in r["helpers"]) / len(r["helpers"]) for r in rows]),
                  "helper_queue_depth_max": max(h["queue_depth_max"] for r in rows for h in r["helpers"]),
                  "timely_rate_by_seed": [r["timely_useful_rate"] for r in rows]}
    summary = {"disclaimer": DISCLAIMER, "kind": "simulation", "scenario": sc.name, "description": sc.description,
               "calibration_runs": [RUN_CPU, RUN_CUDA, RUN_CLOCK], "seeds": seeds,
               "fg_baseline": "B0 (helpers never borrowed; same seeded foreground schedule and failures)",
               "comparison": agg, "per_seed": per_seed}
    os.makedirs(os.path.join(out, sc.name), exist_ok=True)
    with open(os.path.join(out, sc.name, "summary.json"), "w") as f:
        json.dump(summary, f, indent=1)
    return summary


def print_table(s):
    print("\n[SIMULATION, not a measured result] scenario %s: %s" % (s["scenario"], s["description"]))
    print("%-4s %-32s %8s %8s %9s %8s %8s %6s" % ("pol", "name", "timely", "miss", "fg dpp", "fg miss", "h.util", "q.max"))
    for p, a in s["comparison"].items():
        print("%-4s %-32s %8.3f %8.3f %9.3f %8.4f %8.3f %6d" % (
            p, a["name"], a["timely_useful_rate_mean"], a["deadline_miss_rate_mean"], a["fg_miss_change_pp_mean"],
            a["fg_miss_rate_mean"], a["helper_utilization_mean"], a["helper_queue_depth_max"]))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="fleetmesh_sim", description=DISCLAIMER)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("run")
    r.add_argument("scenario", help="scenario name or 'all'")
    r.add_argument("--policies", default=",".join(POLICIES))
    r.add_argument("--seeds", default="1,2,3")
    r.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out"))
    r.add_argument("--no-trace", action="store_true")
    r.add_argument("--all-traces", action="store_true", help="write traces for every seed (default: first seed)")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for n, s in SCENARIOS.items():
            print("%-20s %s" % (n, s.description))
        return 0
    names = list(SCENARIOS) if a.scenario == "all" else [a.scenario]
    for n in names:
        if n not in SCENARIOS:
            print("unknown scenario", n, file=sys.stderr)
            return 2
        s = run_scenario(SCENARIOS[n], a.policies.split(","), [int(x) for x in a.seeds.split(",")], a.out,
                         not a.no_trace, a.all_traces)
        print_table(s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
