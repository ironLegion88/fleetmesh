"""Metrics and trace assembly. SIMULATION output; every artifact carries the disclaimer."""
from . import DISCLAIMER
from .calibration import RUN_CPU, RUN_CUDA, RUN_CLOCK
from .engine import FLOW_FIELDS, REQ_FIELDS, POLICY_NAMES

TRACE_VERSION = 1


def pct(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(int(p / 100 * len(xs)), len(xs) - 1)]


def metrics(sim):
    sc = sim.sc
    reqs = sim.reqs
    n = len(reqs)
    outs = {}
    lat, via = [], {}
    for r in reqs:
        o = sim.final_outcome(r)
        outs[o] = outs.get(o, 0) + 1
        if r.done:
            lat.append(r.t_commit - r.t0)
            via[r.via] = via.get(r.via, 0) + 1
    timely = outs.get("timely", 0)
    atts = [a for r in reqs for a in r.atts]
    fg_rel = sum(h.fg_rel for h in sim.hel)
    fg_miss = sum(h.fg_miss for h in sim.hel)
    helpers = []
    for h in sim.hel:
        up_ms = max(sim.end_ms - h.down_ms, 1.0)
        qs = [s[0] for s in sim.qseries[h.i]]
        qb = [s[1] for s in sim.qseries[h.i]]
        helpers.append({
            "helper": h.i,
            "utilization": round((h.busy_b + h.busy_f) / up_ms, 4),
            "utilization_borrowed": round(h.busy_b / up_ms, 4),
            "utilization_foreground": round(h.busy_f / up_ms, 4),
            "queue_depth_mean": round(sum(qs) / max(len(qs), 1), 3),
            "queue_depth_max": max(qs) if qs else 0,
            "borrowed_queue_max": h.max_bq,
            "borrowed_completed": h.borrowed_done,
            "fg_released": h.fg_rel, "fg_missed": h.fg_miss, "fg_dropped_inflight_cap": h.fg_drop,
            "fg_lost_to_failure": h.fg_lost,
            "fg_miss_rate": round(h.fg_miss / h.fg_rel, 5) if h.fg_rel else None,
            "down_s": round(h.down_ms / 1000, 3)})
    return {
        "offered": n,
        "timely_useful": timely,
        "timely_useful_rate": round(timely / n, 5) if n else None,
        "deadline_miss_rate": round(1 - timely / n, 5) if n else None,
        "outcomes": outs,
        "timely_via": via,
        "latency_ms_timely": {"p50": pct(lat, 50), "p95": pct(lat, 95)},
        "attempts": {"remote": sum(1 for a in atts if a.kind == "R"), "local": sum(1 for a in atts if a.kind == "L"),
                     "local_nano": sum(1 for a in atts if a.kind == "L" and a.model == "nano"),
                     "remote_rejected": sum(1 for a in atts if a.kind == "R" and a.outcome == "rejected"),
                     "remote_unavailable": sum(1 for a in atts if a.kind == "R" and a.outcome in ("unavailable", "lost")),
                     "remote_expired": sum(1 for a in atts if a.kind == "R" and a.outcome == "expired")},
        "foreground": {"released": fg_rel, "missed": fg_miss,
                       "miss_rate": round(fg_miss / fg_rel, 5) if fg_rel else None},
        "helpers": helpers,
    }


def fg_delta(m, base):
    """Foreground miss-rate change in percentage points versus the no-borrowing baseline (B0 never uses helpers)."""
    a, b = m["foreground"]["miss_rate"], base["foreground"]["miss_rate"]
    d = {"fg_miss_rate_with_borrowing": a, "fg_miss_rate_without_borrowing": b,
         "fg_miss_change_pp": None if a is None or b is None else round((a - b) * 100, 3), "per_helper_pp": []}
    for hm, hb in zip(m["helpers"], base["helpers"]):
        ra, rb = hm["fg_miss_rate"], hb["fg_miss_rate"]
        d["per_helper_pp"].append(None if ra is None or rb is None else round((ra - rb) * 100, 3))
    return d


def trace(sim, seed):
    sc, w = sim.sc, sim.w
    nb = int(sc.duration_s) + 2
    flows = []
    for r in sim.reqs:
        for a in r.atts:
            flows.append([r.id, r.veh, a.kind, a.node, a.model] + [None if x is None else round(x / 1000, 4) for x in
                         (a.t_send, a.t_arr, a.t_start, a.t_end, a.t_resp)] + [a.outcome])
    reqs = [[r.id, r.veh, round(r.t0 / 1000, 4), round(r.dl / 1000, 4), sim.final_outcome(r), r.via,
             None if r.t_commit is None else round(r.t_commit / 1000, 4)] for r in sim.reqs]
    bins = lambda k: [sim.bin[k].get(s, 0) for s in range(nb)]
    return {
        "trace_version": TRACE_VERSION,
        "disclaimer": DISCLAIMER,
        "kind": "simulation",
        "scenario": sc.name, "description": sc.description, "policy": sim.policy,
        "policy_name": POLICY_NAMES[sim.policy], "seed": seed,
        "calibration_runs": [RUN_CPU, RUN_CUDA, RUN_CLOCK],
        "duration_s": sc.duration_s,
        "map": {"size_m": sc.map_m, "unit": "m"},
        "params": {"deadline_ms": sc.deadline_ms, "fg_period_ms": sc.fg_period_ms, "fg_deadline_ms": sc.fg_deadline_ms,
                   "helper_borrowed_queue_bound": sc.bq_bound, "local_waiting_cap": sc.local_wait_cap},
        "nodes": {
            "vehicles": [{"id": v, "period_ms": round(w.periods[v], 2),
                          "path": [[round(t / 1000, 3), round(x, 1), round(y, 1)] for t, x, y in w.paths[v]]}
                         for v in range(sc.n_veh)],
            "helpers": [{"id": h.i, "x": round(h.pos[0], 1), "y": round(h.pos[1], 1)} for h in sim.hel]},
        "events": sorted(sim.events_out, key=lambda e: e["t"]),
        "request_fields": REQ_FIELDS, "requests": reqs,
        "flow_fields": FLOW_FIELDS, "flows": flows,
        "queue_series": {"dt_s": 0.1, "fields": ["waiting_total", "waiting_borrowed", "busy"],
                         "helpers": [sim.qseries[i] for i in range(len(sim.hel))]},
        "series_1s": {"offered": bins("offered"), "timely": bins("timely"),
                      "fg_released": bins("fg_rel"), "fg_missed": bins("fg_miss")},
    }
