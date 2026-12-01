"""Supplementary read-only analyses of the retained held-out and fault evidence (targeted revision audit).

Uses the same accepted treatment arms, scoring and trace readers as the frozen analysis (fleetmesh heldout_report,
evaluation, policy_boards). Writes only report/data-heldout-extra.json. Run with the main environment:

    ..\\..\\fleetmesh\\runs\\_env\\venv-main\\Scripts\\python.exe analysis_heldout_extra.py [path-to-fleetmesh-runs]

Definitions used here (all recomputed from retained traces; the post-initialisation analysis is POST HOC and never
replaces the whole-run comparison):
  committed     app_terminal reason SUCCESS (one valid result strictly before the effective cutoff)
  useful        committed and passing evaluation.score_image (frozen scoring)
  initialised   a request is 'initialisation-affected' when its helper admission event (Jetson clock) precedes the
                helper's first work_end physical completion (Jetson clock) in the same arm. Requests that never reached
                the helper are not affected by helper initialisation. No offer-index cutoff is used.
"""
import json, math, sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
RUNS = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent.parent / "fleetmesh" / "runs"
sys.path.insert(0, str(RUNS.parent))
from fleetmesh import evaluation, heldout_report as hr, policy_boards as pb  # noqa: E402

HELD = RUNS / "policies" / "heldout"
BOARD = HELD / "week3-board-458fa0f-20261129T125002Z"
PLAN = HELD / "week3-heldout-plan-20261129T123711Z" / "plan.json"
SCORING = HELD / "week3-heldout-design-20261129T093033Z" / "scoring.json"
ANN = RUNS / "policies" / "calibration" / "week3-calibration-split-20261129T0300Z" / "assets" / "annotations" / "instances_val2017.json"
OUT = HERE / "data-heldout-extra.json"
ARMS = ["B0", "B1", "B2", "B3-A100", "B3-A200", "B3-A400", "B4", "B4-onnx", "B5"]


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else None


def spread(xs):
    xs = [x for x in xs if x is not None]
    return {"mean": mean(xs), "min": min(xs) if xs else None, "max": max(xs) if xs else None, "n": len(xs)}


def pct(a, b):
    return 100.0 * a / b if b else None


def clopper_pearson(k, n, alpha=0.05):
    """Exact two-sided interval for a binomial proportion (bisection on the binomial tail)."""
    def cdf(x, p):           # P(X <= x)
        return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(x + 1))
    def solve(f):
        lo, hi = 0.0, 1.0
        for _ in range(200):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) else (lo, mid)
        return (lo + hi) / 2
    lower = 0.0 if k == 0 else solve(lambda p: 1 - cdf(k - 1, p) < alpha / 2)
    upper = 1.0 if k == n else solve(lambda p: cdf(k, p) > alpha / 2)
    return lower, upper


def main():
    plan = json.loads(PLAN.read_text())
    state = json.loads((BOARD / "state.json").read_text())
    annotations = evaluation.load_annotations(ANN)
    scoring = evaluation.load_scoring(SCORING)
    specs = pb.expand_plan(plan)
    dirs = hr.arm_dirs(BOARD, specs, state)
    out = {"revision_of_session": state.get("revision"), "run": state.get("run")}

    # ---- per treatment arm extraction ----
    arms = {}
    for spec in specs:
        if spec["kind"] != "treatment" or not spec["stage"].startswith("H-"):
            continue
        t_dir, c_dir = dirs.get(spec["name"]), dirs.get(spec["name"] + "-control")
        if t_dir is None or c_dir is None:
            continue
        pi, jet, fg = (hr.read(t_dir / f) for f in ("pi.jsonl", "jetson.jsonl", "foreground.jsonl"))
        c_fg = hr.read(c_dir / "foreground.jsonl")
        scored = evaluation.score_trace(pi, annotations, scoring)
        offers = {e["request_id"]: e for e in pi if e["event_type"] == "offer"}
        terms = {e["request_id"]: e for e in pi if e["event_type"] == "app_terminal"}
        work_end = [e for e in jet if e["event_type"] == "work_end"]
        first_done = min((e["physical_done_ns"] for e in work_end), default=None)
        admissions = {e["request_id"]: e for e in jet if e["event_type"] == "admission" and e.get("action") in ("accept", "refuse")}
        pi_work = [e for e in pi if e["event_type"] == "work_end"]
        rows = []
        for rid, o in offers.items():
            t = terms.get(rid, {})
            ok = t.get("reason") == "SUCCESS"
            adm = admissions.get(rid)
            affected = bool(adm and first_done is not None and adm["monotonic_ns"] < first_done)
            rows.append({"idx": o["schedule_index"], "obs": o["observation_id"], "reason": t.get("reason"), "committed": ok,
                         "useful": bool(ok and scored.get(rid, {}).get("useful")), "route": t.get("winner_route") if ok else None,
                         "model": t.get("winner_model") if ok else None, "latency_ms": t["latency_ns"] / 1e6 if ok and "latency_ns" in t else None,
                         "slack_ms": (t["cutoff_ns"] - t["terminal_ns"]) / 1e6 if ok and "cutoff_ns" in t else None,
                         "affected": affected, "reached_helper": adm is not None, "fallback": bool(t.get("fallback_used")),
                         "det": ([(d["xmin"], d["ymin"], d["xmax"], d["ymax"], round(d["confidence"], 3)) for d in t.get("winner_detections") or []] if False else None)})
        rows.sort(key=lambda r: r["idx"])
        # foreground p99 with and without the initialisation window (helper and foreground share the Jetson clock)
        fgm = {}
        c_terms = {e["schedule_index"]: e for e in c_fg if e["event_type"] == "foreground_terminal"}
        t_terms = {e["schedule_index"]: e for e in fg if e["event_type"] == "foreground_terminal"}
        rel = {e["schedule_index"]: e["release_ns"] for e in fg if e["event_type"] == "foreground_release"}
        excl = {i for i, r in rel.items() if first_done is not None and r < first_done}
        def p99(terms_, skip):
            v = [t_["response_ns"] / 1e6 for i, t_ in terms_.items() if "response_ns" in t_ and i not in skip]
            return evaluation.percentiles(v).get("p99") if v else None
        fgm = {"p99_delta_all": (p99(t_terms, set()) - p99(c_terms, set())) if p99(t_terms, set()) is not None else None,
               "p99_delta_after_init": (p99(t_terms, excl) - p99(c_terms, excl)) if p99(t_terms, excl) is not None else None,
               "excluded_jobs": len(excl)}
        helper_refusals = sum(1 for a in admissions.values() if a["action"] == "refuse")
        helper_accepts = sum(1 for a in admissions.values() if a["action"] == "accept")
        arms[(spec["condition"], spec["arm"], spec["block"])] = {
            "name": spec["name"], "rows": rows, "fg": fgm, "first_done_s_after_run_start": None,
            "helper_accepts": helper_accepts, "helper_refusals": helper_refusals,
            "helper_work": len(work_end), "helper_service_ms": sum(e["service_ns"] for e in work_end) / 1e6,
            "pi_work": len(pi_work), "pi_service_ms": sum(e["service_ns"] for e in pi_work) / 1e6,
            "first_inference_ms": (sorted(work_end, key=lambda e: e["dispatch_ns"])[0]["service_ns"] / 1e6 if work_end else None),
            "retries": sum(1 for e in pi if e["event_type"] == "rpc_start" and e.get("attempt_number", 1) > 1),
            "reasons": dict(Counter(r["reason"] for r in rows)),
        }

    # ---- A4.2 populations and losses ----
    pop = {"treatment_arms": len(arms), "offers_per_arm": 240,
           "by_policy_arms": dict(Counter(k[1] for k in arms)), "controls_in_state": sum(1 for s in specs if s["kind"] == "control" and s["stage"].startswith("H-")),
           "accepted_repeats": [s["name"] for s in specs if state["arms"].get(s["name"]) and len(state["arms"][s["name"]]["attempts"]) > 1
                                and s["stage"].startswith("H-")]}
    all_offers = sum(len(a["rows"]) for a in arms.values())
    lost = [(k, r) for k, a in arms.items() for r in a["rows"] if not r["committed"]]
    lost_nonb0 = [x for x in lost if x[0][1] != "B0"]
    by_idx = Counter(r["idx"] for _, r in lost)
    by_reason = Counter(r["reason"] for _, r in lost)
    by_policy = defaultdict(int)
    for k, _ in lost:
        by_policy[f"{k[0]}/{k[1]}"] += 1
    nb = sum(len(a["rows"]) for k, a in arms.items() if k[1] != "B0")
    lost_first6 = sum(v for i, v in by_idx.items() if i <= 5)
    lost_first17 = sum(v for i, v in by_idx.items() if i <= 16)
    # arms losing offers 0..5
    lost05 = defaultdict(list)
    for k, r in lost:
        if r["idx"] <= 5:
            lost05[f"{k[0]}/{k[1]}"].append(r["idx"])
    b1 = {f"{c}/b{b}": sorted(r["idx"] for r in a["rows"] if not r["committed"]) for (c, p, b), a in arms.items() if p == "B1"}
    aff_not_committed = sum(1 for _, r in lost if r["affected"])
    out["populations"] = {
        **pop, "offers_total": all_offers, "offers_non_b0": nb, "not_committed_total": len(lost), "not_committed_non_b0": len(lost_nonb0),
        "not_committed_by_reason": dict(by_reason), "not_committed_by_policy_condition": dict(by_policy),
        "not_committed_by_offer_index": {str(k): v for k, v in sorted(by_idx.items())},
        "lost_first6": lost_first6, "lost_first17": lost_first17, "lost_after_16": len(lost) - lost_first17,
        "lost_after_offer_20": sum(v for i, v in by_idx.items() if i > 20), "indices_after_20": sorted(i for i in by_idx if i > 20),
        "completion_pct_all_treatments": pct(all_offers - len(lost), all_offers),
        "completion_pct_non_b0": pct(nb - len(lost_nonb0), nb),
        "b1_lost_offer_indices_by_arm": b1, "arms_losing_offers_0_to_5": {k: v for k, v in lost05.items()},
        "lost_while_initialisation_affected": aff_not_committed,
        "arms_that_executed_borrowed_work": sorted({f"{k[0]}/{k[1]}" for k, a in arms.items() if a["helper_work"] > 0}),
        "arms_with_zero_borrowed_work": sorted({f"{k[0]}/{k[1]}/b{k[2]}" for k, a in arms.items() if a["helper_work"] == 0 and k[1] != "B0"}),
        "heavy_b4_helper_decisions": {f"b{k[2]}": {"accepts": a["helper_accepts"], "refusals": a["helper_refusals"]}
                                      for k, a in arms.items() if k[0] == "HEAVY" and k[1] == "B4"},
        "first_inference_ms_range": [min(a["first_inference_ms"] for a in arms.values() if a["first_inference_ms"]),
                                     max(a["first_inference_ms"] for a in arms.values() if a["first_inference_ms"])],
    }
    # ---- A4.2 reconcile with the diagnosis count (offers released before the helper's first inference ended) ----
    out["populations"]["alt_counts"] = {
        "non_success_terminals": len(lost),
        "non_success_or_late_valid": None,
    }

    # ---- A3.9 whole-run vs post-initialisation, same observation set for B0 ----
    def rates(rows):
        n = len(rows)
        return (pct(sum(r["committed"] for r in rows), n), pct(sum(r["useful"] for r in rows), n))
    table = defaultdict(lambda: defaultdict(list))
    for (cond, pol, blk), a in arms.items():
        rows = a["rows"]
        keep = [r for r in rows if not r["affected"]]
        b0 = {r["idx"]: r for r in arms[(cond, "B0", blk)]["rows"]}
        wv, wu = rates(rows)
        pv, pu = rates(keep)
        b0v, b0u = rates([b0[r["idx"]] for r in keep])
        for k, v in (("whole_valid", wv), ("whole_useful", wu), ("post_valid", pv), ("post_useful", pu),
                     ("b0_same_set_valid", b0v), ("b0_same_set_useful", b0u), ("excluded_offers", len(rows) - len(keep)),
                     ("post_n", len(keep)), ("post_not_committed", sum(not r["committed"] for r in keep))):
            table[(cond, pol)][k].append(v)
    out["post_initialisation"] = {f"{c}/{p}": {k: spread(v) for k, v in d.items()} for (c, p), d in table.items()}
    out["post_initialisation_note"] = ("POST HOC steady-state analysis; the whole-run comparison remains the primary result. "
                                       "Excluded: requests whose helper admission preceded the helper's first completed inference (helper clock). "
                                       "b0_same_set_* is B0 in the same block on the same retained observations.")
    out["foreground_initialisation_check"] = {f"{c}/{p}/b{b}": a["fg"] for (c, p, b), a in arms.items()}

    # ---- A3.10 per-image comparison with B0 ----
    cmp = defaultdict(lambda: Counter())
    for (cond, pol, blk), a in arms.items():
        if pol == "B0":
            continue
        b0 = {r["idx"]: r for r in arms[(cond, "B0", blk)]["rows"]}
        c = cmp[f"{cond}/{pol}"]
        for r in a["rows"]:
            z = b0[r["idx"]]
            assert z["obs"] == r["obs"]
            c["offers"] += 1
            if z["useful"] and not r["useful"]:
                c["b0_useful_arm_not"] += 1
                c["lost_no_committed_result" if not r["committed"] else "lost_committed_not_useful"] += 1
                if r["committed"]:
                    c[f"committed_not_useful_via_{r['route']}"] += 1
            elif r["useful"] and not z["useful"]:
                c["arm_useful_b0_not"] += 1
                c[f"gain_via_{r['route']}"] += 1
            if not z["committed"]:
                c["b0_not_committed"] += 1
            c["both_useful"] += int(z["useful"] and r["useful"])
    out["per_image_vs_b0"] = {k: dict(v) for k, v in cmp.items()}

    # ---- A5 requester-side table ----
    side = defaultdict(lambda: defaultdict(list))
    for (cond, pol, blk), a in arms.items():
        rows = a["rows"]
        com = [r for r in rows if r["committed"]]
        lat = sorted(r["latency_ms"] for r in com if r["latency_ms"] is not None)
        sl = sorted(r["slack_ms"] for r in com if r["slack_ms"] is not None)
        P = lambda v, q: evaluation.percentiles(v).get(q) if v else None
        d = side[(cond, pol)]
        d["valid_pct"].append(pct(len(com), len(rows))); d["useful_pct"].append(pct(sum(r["useful"] for r in rows), len(rows)))
        for q in ("p50", "p95", "p99"):
            d[f"latency_{q}_ms"].append(P(lat, q))
        d["slack_min_ms"].append(min(sl) if sl else None); d["slack_p50_ms"].append(P(sl, "p50"))
        d["local_wins"].append(sum(1 for r in com if r["route"] == "local")); d["remote_wins"].append(sum(1 for r in com if r["route"] == "remote"))
        d["fallback_used"].append(sum(r["fallback"] for r in rows))
        d["pi_inferences"].append(a["pi_work"]); d["pi_service_ms_per_offer"].append(a["pi_service_ms"] / len(rows))
        d["helper_dispatched"].append(a["helper_work"]); d["helper_service_ms"].append(a["helper_service_ms"])
        d["helper_refusals"].append(a["helper_refusals"])
    out["requester_side"] = {f"{c}/{p}": {k: spread(v) for k, v in d.items()} for (c, p), d in side.items()}
    out["requester_side_note"] = ("Latency = app_terminal latency_ns (release to terminal) over COMMITTED results only; valid_pct is the committed share of all "
                                  "240 offers. Slack = cutoff_ns - terminal_ns of committed results. Pi inferences = Pi work_end events (winners and losers). "
                                  "Helper dispatched = helper work_end events (all inferences, including those later discarded). No utilisation or energy inferred.")

    # ---- A3.4 borrowed service and B3/B4 numbers ----
    bs = {}
    for (cond, pol, blk), a in arms.items():
        bs.setdefault(f"{cond}/{pol}", {"service_ms_per_s": [], "accept_pct_decisions": [], "accept_pct_offers": []})
        bs[f"{cond}/{pol}"]["service_ms_per_s"].append(a["helper_service_ms"] / plan["window_s"])
        dec = a["helper_accepts"] + a["helper_refusals"]
        bs[f"{cond}/{pol}"]["accept_pct_decisions"].append(pct(a["helper_accepts"], dec))
        bs[f"{cond}/{pol}"]["accept_pct_offers"].append(pct(a["helper_accepts"], 240))
    out["borrowed_service"] = {k: {m: spread(v) for m, v in d.items()} for k, d in bs.items()}
    out["borrowed_service_definition"] = ("sum over helper work_end events of service_ns = physical_done_ns - dispatch_ns (wall-clock from worker dispatch to "
                                          "detector and output-validation return, covering decode, preprocess, ONNX and postprocess), divided by the 30 s window; "
                                          "includes inferences whose result was later discarded; not GPU kernel time (src/heldout_report.py requester_record).")

    # ---- E4 accounting ----
    e4 = {k: v for k, v in state["arms"].items() if v["stage"] == "E4"}
    acc = {"planned_cells": len(e4), "accepted": sorted(k for k, v in e4.items() if v["status"] == "done"),
           "excluded": sorted(k for k, v in e4.items() if v["status"] != "done"),
           "executions_total": sum(len(v["attempts"]) for v in e4.values()),
           "executions_by_cell": {k: [(x["name"], x["status"]) for x in v["attempts"]] for k, v in e4.items() if len(v["attempts"]) > 1},
           "cells_by_case": dict(Counter(k.split("-")[1] for k in e4))}
    out["fault_accounting"] = acc
    # winners and withdrawn work in the nominal arms
    par = {}
    for nm in ("e4-nom-par-nano-wr", "e4-nom-seq-nano"):
        d = dirs[nm]
        pi, jet = hr.read(d / "pi.jsonl"), hr.read(d / "jetson.jsonl")
        terms = {e["request_id"]: e for e in pi if e["event_type"] == "app_terminal"}
        ends = [e for e in pi if e["event_type"] == "rpc_end"]
        helper_work = [e for e in jet if e["event_type"] == "work_end"]
        won = {r for r, t in terms.items() if t.get("reason") == "SUCCESS" and t.get("winner_route") == "remote"}
        hw_discarded = [e for e in helper_work if e["request_id"] not in won]
        cancelled = [e for e in ends if e.get("status") == "CANCELLED"]
        cancelled_ids = {e["request_id"] for e in cancelled}
        reached = {e["request_id"] for e in jet if e["event_type"] == "admission" and e.get("action") == "accept"}
        par[nm] = {"cancelled_remote_attempts": len(cancelled), "cancelled_that_were_admitted_by_helper": len(cancelled_ids & reached),
                   "cancelled_that_had_helper_work_end": len(cancelled_ids & {e["request_id"] for e in helper_work}),
                   "helper_work_end_total": len(helper_work), "helper_work_not_winning_result": len(hw_discarded),
                   "helper_work_service_ms_discarded": sum(e["service_ns"] for e in hw_discarded) / 1e6,
                   "remote_winners": len(won), "local_winners": sum(1 for t in terms.values() if t.get("reason") == "SUCCESS" and t.get("winner_route") == "local"),
                   "pi_inferences_total": sum(1 for e in pi if e["event_type"] == "work_end"),
                   "cancelled_cancelled_before_helper_reply": None}
    out["parallel_waste"] = par

    # ---- boundary race / retry gate ----
    race = {}
    pops = {}
    for cond in ("MAIN", "HEAVY"):
        for pol in ("B2", "B5"):
            n_off = n_send2 = n_send12 = n_unobs = 0
            for spec in specs:
                if spec["kind"] != "treatment" or spec["condition"] != cond or spec["arm"] != pol or not spec["stage"].startswith("H-"):
                    continue
                ent = state["arms"][spec["name"]]
                for att in ent["attempts"]:
                    d = Path(BOARD) / att["dir"]
                    jet = hr.read(d / "jetson.jsonl")
                    chk = json.loads((d / "check.json").read_text()) if (d / "check.json").exists() else {}
                    pi = hr.read(d / "pi.jsonl")
                    offers = sum(1 for e in pi if e["event_type"] == "offer")
                    sends = [e for e in jet if e["event_type"] == "waiter_end" and e.get("send_check_ns") is not None and e.get("outcome") in ("sent", "sent_ok")]
                    near2 = sum(1 for e in sends if 0 <= e["waiter_deadline_ns"] - e["send_check_ns"] <= 2e6)
                    near12 = sum(1 for e in sends if 0 <= e["waiter_deadline_ns"] - e["send_check_ns"] <= 1.2e6)
                    key = f"{cond}/{pol}"
                    pops.setdefault(key, []).append({"attempt": att["name"], "status": att["status"], "offers": offers,
                                                     "unobserved": len(chk.get("unobserved_send") or []), "sends_within_2ms": near2, "within_1p2ms": near12})
            race[f"{cond}/{pol}"] = pops[f"{cond}/{pol}"]
    out["race_attempts"] = race
    tot = lambda cond, f, only_done=False: sum(x[f] for pol in ("B2", "B5") for x in pops[f"{cond}/{pol}"] if (x["status"] == "done" or not only_done))
    out["race_summary"] = {}
    for cond in ("MAIN", "HEAVY"):
        n, k = tot(cond, "offers"), tot(cond, "unobserved")
        lo, hi = clopper_pearson(k, n)
        n2, k2 = tot(cond, "offers", True), tot(cond, "unobserved", True)
        lo2, hi2 = clopper_pearson(k2, n2)
        out["race_summary"][cond] = {"all_attempts": {"offers": n, "unobserved": k, "per_1000": 1000 * k / n if n else None, "cp95_per_1000": [1000 * lo, 1000 * hi],
                                                      "sends_within_2ms": tot(cond, "sends_within_2ms"), "within_1p2ms": tot(cond, "within_1p2ms"),
                                                      "attempts": sum(len(pops[f"{cond}/{p}"]) for p in ("B2", "B5"))},
                                     "accepted_attempts_only": {"offers": n2, "unobserved": k2, "per_1000": 1000 * k2 / n2 if n2 else None, "cp95_per_1000": [1000 * lo2, 1000 * hi2]}}
    # retry gate: all retry placements in the E4 B5 UNA/TMO attempts and across the session
    rg = {}
    for nm in ("e4-una-B5", "e4-una-B5-a1", "e4-tmo-B5", "e4-tmo-B5-a1"):
        d = BOARD / "arms" / nm
        pi = hr.read(d / "pi.jsonl")
        retries = [e for e in pi if e["event_type"] == "placement" and e.get("phase") == "retry" and e.get("decision") == "remote"]
        rg[nm] = {"retry_placements": len(retries), "keys": sorted({k for e in retries for k in e})[:30]}
        waits = [e["caller_wait_ns"] / 1e6 for e in retries if "caller_wait_ns" in e]
        est = Counter(round(e["remote_estimate_ns"] / 1e6, 3) for e in retries if "remote_estimate_ns" in e)
        rg[nm].update({"waits_ms_min": min(waits) if waits else None, "waits_ms_max": max(waits) if waits else None,
                       "in_band_100_to_101": sum(1 for w in waits if 100 < w <= 101), "logged_estimate_ms": dict(est),
                       "waits_in_101_102": sum(1 for w in waits if 101 < w <= 102), "waits_in_102_103": sum(1 for w in waits if 102 < w <= 103), "waits_at_or_below_100": sum(1 for w in waits if w <= 100)})
    out["retry_gate"] = rg
    out["retry_gate_totals"] = {"retries_in_four_attempts": sum(v["retry_placements"] for v in rg.values()),
                                "in_band": sum(v["in_band_100_to_101"] for v in rg.values())}

    # ---- revisions ----
    revs = {}
    for name, p in (("heldout", BOARD), ("calibration", RUNS / "policies" / "calibration" / "week3-board-885595b-20261129T041620Z")):
        f = p / "revision.txt"
        revs[name] = f.read_text(encoding="utf-8").splitlines()[:2] if f.exists() else None
    out["revisions"] = revs
    OUT.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
