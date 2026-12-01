"""Reproduce the measured results from saved run evidence (read-only, offline).

    python -m fleetmesh.reproduce [--evidence-root DIR] [--out-dir DIR] [--report-data FILE] [--deck-data FILE]

Every headline number the report and slides quote is recomputed here from the RAW traces and per-run
summaries in the evidence root (never from the docs) and compared with the number that was quoted: the saved
run summaries, the report data file (``report/data.json``), the deck data file (``results.json``) and the
figures printed in ``docs/performance-profiling.md`` and ``docs/decisions-and-talking-points.md`` (embedded
below with their rounding, so a quote is only as precise as the document made it). The tool prints a table
(claim, recomputed value, units, sample count, run ID, source file, quoted value, PASS or MISMATCH), writes
``reproduction.json`` and ``reproduction.md`` and exits non-zero on any MISMATCH or on missing or unreadable
evidence. It never writes inside the evidence root and never contacts a board.

Statuses: PASS (every quote agrees within the quoted precision), MISMATCH, MISSING (evidence absent or
unreadable) and NOTE (recomputed, nothing quoted to compare, or a documented ambiguity).
"""
import argparse
import contextlib
import io
import json
import math
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from . import clock_qualification, profile_summary, run_layout

TOOL_VERSION = 1
IDS = {
    "cpu": "week1-cpu-warm-c0c22b3-20261126T205636Z",
    "cuda": "week1-jetson-accel-3fea0df-20261126T212015Z",
    "clock": "week1-clock-20261126T205355Z",
    "clock1": "week1-clock-20261126T201632Z",
    "xprov": "week1-smoke-xprov-c0c22b3-20261126T214407Z",
    "load": "week1-load-pilot-20261126T214615Z",
    "paired": ["week1-paired-c0c22b3-20261126T235708Z", "week1-paired-c0c22b3-20261127T003015Z",
               "week1-paired-c0c22b3-20261127T014355Z"],
    "constrained": "week1-constrained-c0c22b3-20261127T010554Z",
    "week2": ["week2-direct-ef30efa-20261127T025722Z", "week2-direct-ef30efa-20261127T030448Z",
              "week2-direct-ef30efa-20261127T031212Z", "week2-direct-ef30efa-20261127T032107Z"],
}
DOC_PERF = "docs/performance-profiling.md"
DOC_DEC = "docs/decisions-and-talking-points.md"
SERVICE_STAGES = ("decode_ns", "preprocess_ns", "onnx_ns", "postprocess_ns", "service_ns")


class MissingEvidence(Exception):
    pass


# ---------------------------------------------------------------- readers (read-only)

def read_text(path):
    """Decode UTF-8 (with or without BOM) or UTF-16 (PowerShell redirection wrote several summaries that way)."""
    data = Path(path).read_bytes()
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16")
    return data.decode("utf-8-sig")


def read_json(path):
    return json.loads(read_text(path))


def read_rows(path):
    return [json.loads(line) for line in read_text(path).splitlines() if line.strip()]


def pct(values, p):
    """Nearest-rank percentile with integer arithmetic (p in 0..100)."""
    ordered = sorted(values)
    return ordered[max(0, -(-p * len(ordered) // 100) - 1)]


def median(values):
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


class Evidence:
    def __init__(self, root):
        self.root = Path(root)

    def need(self, *parts):
        """A file or folder of the run named by `parts[0]`, found through the run layout (grouped or flat)."""
        base = run_layout.locate(self.root, parts[0]) or self.root / parts[0]
        path = base.joinpath(*parts[1:])
        if not path.exists():
            raise MissingEvidence(f"missing evidence: {path}")
        return path

    def rel(self, path):
        """The path relative to the run's parent (`<run ID>/...`), the same in a flat and a grouped root."""
        try:
            return run_layout.rel_from_run(self.root, path)
        except ValueError:
            return str(path)


# ---------------------------------------------------------------- quotes and report

def eq(src, q, dec=None):
    return {"src": src, "kind": "eq", "q": q, "dec": dec}


def rng(src, lo, hi, dec):
    return {"src": src, "kind": "rng", "lo": lo, "hi": hi, "dec": dec}


def lst(src, q, dec=None):
    return {"src": src, "kind": "lst", "q": list(q), "dec": dec}


def le(src, bound):
    return {"src": src, "kind": "le", "q": bound}


def exact(src, q):
    return {"src": src, "kind": "ex", "q": q}


def _tol(dec):
    return 1e-9 if dec is None else 0.5 * 10 ** -dec + 1e-9


def _close(a, b, dec):
    if dec is None:
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return abs(a - b) <= _tol(dec)


def judge(quote, value):
    kind = quote["kind"]
    try:
        if kind == "eq":
            return _close(value, quote["q"], quote["dec"])
        if kind == "rng":
            return _close(min(value), quote["lo"], quote["dec"]) and _close(max(value), quote["hi"], quote["dec"])
        if kind == "lst":
            return len(value) == len(quote["q"]) and all(_close(a, b, quote["dec"]) for a, b in zip(value, quote["q"]))
        if kind == "le":
            return value <= quote["q"] + 1e-9
        return value == quote["q"]
    except TypeError:
        return False


def show(value):
    if isinstance(value, bool) or value is None:
        return str(value)
    if isinstance(value, float):
        return f"{value:.6g}"
    if isinstance(value, (list, tuple)):
        items = [show(v) for v in value]
        return ", ".join(items) if len(items) <= 6 else f"{items[0]} .. {items[-1]} ({len(items)} values)"
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True)
    return str(value)


def show_quote(quote):
    kind = quote["kind"]
    if kind == "rng":
        return f"{quote['lo']}-{quote['hi']}"
    if kind == "le":
        return f"<= {quote['q']}"
    return show(quote["q"])


class Report:
    def __init__(self):
        self.rows = []
        self.windows = []
        self.notes = []

    def add(self, group, cid, claim, value, units="", n=None, run="", source="", quotes=(), note=""):
        results = [judge(q, value) for q in quotes]
        status = "NOTE" if not quotes else ("PASS" if all(results) else "MISMATCH")
        self.rows.append({
            "group": group, "id": cid, "claim": claim, "value": value, "units": units, "n": n, "run_id": run,
            "source": source, "status": status, "note": note,
            "quoted": [{"src": q["src"], "value": show_quote(q), "ok": r} for q, r in zip(quotes, results)]})

    def missing(self, group, text):
        self.rows.append({"group": group, "id": f"{group}.missing", "claim": text, "value": None, "units": "", "n": None,
                          "run_id": "", "source": "", "status": "MISSING", "note": "", "quoted": []})

    def counts(self):
        return dict(Counter(row["status"] for row in self.rows))


def guarded(report, group, function, *args):
    try:
        function(*args)
    except MissingEvidence as error:
        report.missing(group, str(error))
    except (OSError, ValueError, KeyError, IndexError, TypeError, json.JSONDecodeError, AttributeError) as error:
        report.missing(group, f"unreadable or invalid evidence in {group}: {type(error).__name__}: {error}")


class Quotes:
    """The quoted numbers that are read live from the report and deck data files, when given."""

    def __init__(self, report_data=None, deck_data=None):
        self.report = report_data
        self.deck = deck_data

    def profile(self, board, model, provider, threads):
        for entry in (self.report or {}).get("profiles", []):
            if (entry["board"].lower(), entry["model"].lower(), entry["provider"].split()[0], entry["threads"]) == (
                    board, model, provider, threads):
                return entry
        return None

    def deck_value(self, key):
        return ((self.deck or {}).get("values", {}).get(key) or {}).get("value")


# ---------------------------------------------------------------- warm profiles, CUDA, cross-provider

CPU_CONFIGS = [("pi", "tiny", 1), ("pi", "tiny", 4), ("pi", "nano", 1), ("pi", "nano", 4),
               ("jetson", "tiny", 1), ("jetson", "tiny", 6)]
DECK_KEYS = {("pi", "nano", 4, "CPU"): "pi_nano_p50", ("pi", "tiny", 4, "CPU"): "pi_tiny_p50",
             ("jetson", "tiny", 6, "CPU"): "jetson_cpu_tiny_p50", ("jetson", "tiny", 1, "CUDA"): "jetson_cuda_tiny_p50"}


def warm_stats(path):
    rows = read_rows(path)
    header = next((r for r in rows if r.get("event") == "profile_run"), rows[0])
    samples = [r for r in rows if r.get("event") == "model_sample"]
    if any(r.get("status") != "OK" for r in samples):
        raise ValueError(f"{path.name}: a warm sample is not OK")
    if "sample_count" in header and header["sample_count"] != len(samples):
        raise ValueError(f"{path.name}: header says {header['sample_count']} samples, trace holds {len(samples)}")
    stats = {"n": len(samples)}
    for stage in SERVICE_STAGES:
        values = [r[stage] / 1e6 for r in samples]
        stats[stage[:-3]] = {"p50": pct(values, 50), "p95": pct(values, 95), "p99": pct(values, 99)}
    service = [r["service_ns"] / 1e6 for r in samples]
    per_rep = [pct(service[i:i + 64], 50) for i in range(0, len(service), 64)] if len(service) % 64 == 0 else []
    stats["rep_p50_range_ms"] = (max(per_rep) - min(per_rep)) if per_rep else None
    return stats


def node_counts(directory, pattern):
    files = sorted(directory.glob(pattern))
    if len(files) != 1:
        raise MissingEvidence(f"expected exactly one raw ORT profile {directory / pattern}, found {len(files)}")
    events = json.loads(read_text(files[0]))
    return Counter(e["args"]["provider"] for e in events if e.get("cat") == "Node" and e.get("args", {}).get("provider"))


def profile_claims(report, ev, quotes, group, run_id, directory, board, model, threads, provider, saved, label, run_name):
    stats = warm_stats(directory / f"warm-{model}-t{threads}.jsonl")
    source = ev.rel(directory / f"warm-{model}-t{threads}.jsonl")
    data = quotes.profile(board, model, provider, threads)
    deck_key = DECK_KEYS.get((board, model, threads, provider))
    for stage_name, key, field in (("service", "service", "service_ms"), ("ONNX", "onnx", "onnx_ms")):
        for p in ("p50", "p95", "p99"):
            if stage_name == "ONNX" and p != "p50":
                continue
            value = stats[key][p]
            qs = []
            if saved is not None:
                qs.append(eq("run summary.json (unrounded)", saved["stage_ms"][field][p], 6))
            if data is not None and p in data and stage_name == "service":
                qs.append(eq("report data.json", data[p], 2))
            if data is not None and stage_name == "ONNX":
                qs.append(eq("report data.json", data["onnx_p50"], 2))
            deck = quotes.deck_value(deck_key) if deck_key and stage_name == "service" and p == "p50" else None
            if deck is not None:
                qs.append(eq("deck results.json", deck, 1))
            report.add(group, f"{group}.{board}.{model}.t{threads}.{provider}.{stage_name}.{p}",
                       f"{label} {stage_name} {p}", value, "ms", stats["n"], run_name, source, qs)
    return stats


def sec_warm(report, ev, quotes):
    run = ev.need(IDS["cpu"])
    saved = {(c["site"], c["model"], c["threads"]): c for c in read_json(ev.need(IDS["cpu"], "summary.json"))["configs"]}
    ranges, per_config, spreads = [], [], []
    for board, model, threads in CPU_CONFIGS:
        directory = ev.need(IDS["cpu"], board)
        label = f"{board.capitalize()} {model.capitalize()} {threads} thread{'s' if threads > 1 else ''} CPU"
        stats = profile_claims(report, ev, quotes, "warm", IDS["cpu"], directory, board, model, threads, "CPU",
                               saved.get((board, model, threads)), label, IDS["cpu"])
        if stats["rep_p50_range_ms"] is not None:
            ranges.append(stats["rep_p50_range_ms"])
            per_config.append(f"{board} {model} t{threads} {stats['rep_p50_range_ms']:.2f}")
            spreads.append(stats["rep_p50_range_ms"])
        counts = node_counts(directory, f"ort-{model}-t{threads}_*.json")
        data = quotes.profile(board, model, "CPU", threads)
        qs = [eq("run summary.json executed_providers", sum(saved[(board, model, threads)]["executed_providers"].values()), 0)] \
            if (board, model, threads) in saved else []
        if data:
            qs.append(eq("report data.json events", data["events"], 0))
        report.add("warm", f"warm.{board}.{model}.t{threads}.nodes", f"{label} profiled graph nodes",
                   sum(counts.values()), "nodes", sum(counts.values()), IDS["cpu"],
                   ev.rel(directory) + f"/ort-{model}-t{threads}_*.json", qs, f"by provider: {dict(counts)}")
    report.add("warm", "warm.rep-drift", "largest per-repetition p50 spread over the 10 repetitions (all CPU configs)",
               spreads if ranges else None, "ms", len(ranges), IDS["cpu"], f"{IDS['cpu']}/*/warm-*.jsonl",
               [rng(f"{DOC_PERF} stability (0.18 to 1.46 ms)", 0.18, 1.46, 2),
                lst(f"{DOC_PERF} stability, per config", [0.18, 0.31, 0.44, 0.27, 1.46, 0.90], 2)] if ranges else [],
               "per-config spread, ms: " + "; ".join(per_config))
    problems = read_json(ev.need(IDS["cpu"], "summary.json")).get("problems")
    report.add("warm", "warm.problems", "problems recorded by the saved B1 summary", problems, "", None, IDS["cpu"],
               f"{IDS['cpu']}/summary.json", [exact("expected none", [])])
    del run


def sec_cuda(report, ev, quotes):
    base = ev.need(IDS["cuda"])
    profiles = sorted(base.glob("profile-*"))
    if len(profiles) != 1:
        raise MissingEvidence(f"expected exactly one {base}/profile-* directory, found {len(profiles)}")
    directory = profiles[0]
    saved = {c["threads"]: c for c in read_json(directory / "summary.json")["configs"]
             if "CUDAExecutionProvider" in c["executed_providers"]}
    for threads in (1, 6):
        label = f"Jetson Tiny CUDA (threads={threads})"
        profile_claims(report, ev, quotes, "cuda", IDS["cuda"], directory, "jetson", "tiny", threads, "CUDA",
                       saved.get(threads), label, IDS["cuda"])
        counts = node_counts(directory, f"ort-tiny-t{threads}_*.json")
        total = sum(counts.values())
        qs = []
        data = quotes.profile("jetson", "tiny", "CUDA", threads)
        if data:
            qs.append(eq("report data.json events", data["events"]))
        if threads == 1 and quotes.deck_value("cuda_nodes") is not None:
            qs.append(eq("deck results.json cuda_nodes", quotes.deck_value("cuda_nodes")))
        qs.append(eq(f"{DOC_DEC} (all 2178 profiled nodes on CUDA)", 2178))
        report.add("cuda", f"cuda.t{threads}.nodes", f"CUDA profile nodes (threads={threads})", total, "nodes", total,
                   IDS["cuda"], ev.rel(directory) + f"/ort-tiny-t{threads}_*.json", qs)
        report.add("cuda", f"cuda.t{threads}.fallback", f"CUDA profile nodes not on CUDA (threads={threads})",
                   total - counts.get("CUDAExecutionProvider", 0), "nodes", total, IDS["cuda"],
                   ev.rel(directory) + f"/ort-tiny-t{threads}_*.json",
                   [eq(f"{DOC_DEC} (no CPU fallback)", 0)])
    cpu6 = warm_stats(ev.need(IDS["cpu"], "jetson", "warm-tiny-t6.jsonl"))["service"]["p50"]
    cuda1 = warm_stats(directory / "warm-tiny-t1.jsonl")["service"]["p50"]
    qs = [eq("deck results.json cuda_speedup", quotes.deck_value("cuda_speedup"), 1)] \
        if quotes.deck_value("cuda_speedup") is not None else []
    report.add("cuda", "cuda.speedup", "CUDA speedup, Jetson 6-thread CPU p50 / CUDA p50 (1 thread)", cpu6 / cuda1, "x", None,
               f"{IDS['cpu']} + {IDS['cuda']}", "warm-tiny-t6.jsonl, warm-tiny-t1.jsonl", qs,
               "the unrounded ratio; the deck prints it with one decimal")


C = ("xmin", "ymin", "xmax", "ymax")


def detections(path):
    return {r["observation_id"]: r["detections"] for r in read_rows(path)
            if r.get("event") == "result" and r.get("status", "OK") == "OK"}


def smoke_diff(left, right):
    """One-to-one greedy match within class by smallest box distance (as compare-detections.py)."""
    conf, coord, unmatched, observations = [], [], 0, 0
    for key in sorted(left):
        if key not in right:
            raise ValueError(f"observation {key} missing from the second trace")
        observations += 1
        x, y, used = left[key], right[key], set()
        for p in x:
            best = min((i for i in range(len(y)) if i not in used and y[i]["class_id"] == p["class_id"]),
                       key=lambda i: max(abs(p[c] - y[i][c]) for c in C), default=None)
            if best is None:
                unmatched += 1
                continue
            used.add(best)
            conf.append(abs(p["confidence"] - y[best]["confidence"]))
            coord.append(max(abs(p[c] - y[best][c]) for c in C))
        unmatched += len(y) - len(used)
    return {"conf": max(conf, default=0.0), "coord": max(coord, default=0.0), "unmatched": unmatched,
            "observations": observations, "detections": len(conf)}


def sec_xprov(report, ev, quotes):
    text = ev.need(IDS["xprov"], "max-diff.txt").read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"max confidence diff ([\d.eE+-]+) max coordinate diff ([\d.eE+-]+)", text)
    if not m:
        raise ValueError("max-diff.txt has no 'max confidence diff' line")
    saved = (float(m.group(1)), float(m.group(2)))
    xp = (quotes.report or {}).get("xprov")
    sources = [("Pi CPU vs Jetson remote (smoke, requester traces)", IDS["xprov"],
                ev.need(IDS["xprov"], "pi", "pi-local.jsonl"), ev.need(IDS["xprov"], "pi", "pi-remote.jsonl")),
               ("Jetson CPU vs Jetson CUDA (smoke-compare traces)", IDS["cuda"],
                ev.need(IDS["cuda"], "smoke-compare", "local-cpu.jsonl"),
                ev.need(IDS["cuda"], "smoke-compare", "local-cuda.jsonl"))]
    for label, run, left, right in sources:
        diff = smoke_diff(detections(left), detections(right))
        for key, name, index in (("conf", "max confidence difference", 0), ("coord", "max normalized coordinate difference", 1)):
            qs = [eq("max-diff.txt", saved[index])]
            if xp:
                qs.append(eq("report data.json xprov", xp["max_conf_diff" if key == "conf" else "max_coord_diff"]))
            qs.append(le(f"{DOC_DEC} (tolerance 1e-3)", 1e-3))
            report.add("xprov", f"xprov.{run[:11]}.{key}", f"{label}: {name}", diff[key], "", diff["detections"], run,
                       f"{ev.rel(left)} vs {ev.rel(right)}", qs,
                       f"{diff['observations']} observations, {diff['unmatched']} unmatched boxes")
    d = smoke_diff(detections(sources[0][2]), detections(sources[0][3]))
    report.add("xprov", "xprov.unmatched", "unmatched boxes, Pi CPU vs Jetson remote", d["unmatched"], "boxes",
               d["detections"], IDS["xprov"], "pi-local.jsonl vs pi-remote.jsonl", [eq("expected 0 (same box counts)", 0)])


# ---------------------------------------------------------------- clock windows

def resolve_clock_path(raw, base, root):
    text = str(raw).replace("\\", "/")
    if re.match(r"^[A-Za-z]:/", text) or text.startswith("/"):
        parts = text.split("/")
        if not any(p.lower() == "runs" for p in parts):
            raise MissingEvidence(f"cannot map the saved path {raw} under the evidence root")
        return run_layout.relocate(text, root, strict_root=True)      # the run's current folder, grouped or flat
    return base / text


def recompute_bound(client, reference, arguments):
    ns = SimpleNamespace(mode=arguments.get("mode", "local"), client=str(client), reference=str(reference),
                         comparison_ppm=arguments.get("comparison_ppm", 10.0), expect_source=arguments.get("expect_source"),
                         phases=arguments.get("phases"), timing_margin_ms=arguments.get("timing_margin_ms"))
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        code = clock_qualification.bound(ns)
    result = json.loads(buffer.getvalue())
    if "CLOCK_UNCERTAINTY_MS" not in result:
        raise ValueError(f"no usable clock samples for {client}")
    return result, code


def clock_window(report, ev, saved_path, accepted_only=True):
    saved = read_json(saved_path)
    arguments = saved["arguments"]
    base = saved_path.parent
    client = resolve_clock_path(arguments["client"], base, ev.root)
    reference = resolve_clock_path(arguments["reference"], base, ev.root)
    for path in (client, reference):
        if not path.exists():
            raise MissingEvidence(f"missing raw clock samples: {path}")
    result, _ = recompute_bound(client, reference, arguments)
    window = {"window": ev.rel(saved_path), "saved_ms": saved["CLOCK_UNCERTAINTY_MS"], "recomputed_ms": result["CLOCK_UNCERTAINTY_MS"],
              "saved_meets_5ms": saved["meets_5ms"], "recomputed_meets_5ms": result["meets_5ms"],
              "saved_total_s": saved["total_s"], "recomputed_total_s": result["total_s"],
              "samples": result["client"]["samples"], "result": result, "saved": saved}
    window["match"] = (window["saved_ms"] == window["recomputed_ms"] and window["saved_meets_5ms"] == window["recomputed_meets_5ms"]
                       and math.isclose(window["saved_total_s"], window["recomputed_total_s"], rel_tol=1e-9, abs_tol=1e-12))
    return window


def accepted_trials(root):
    """Trial directories that hold a requester summary (failed attempts keep raw data but no summary)."""
    return sorted(p for p in root.iterdir() if p.is_dir() and (p / "remote-summary.json").exists())


def clock_aggregate(report, ev, name, runs, windows, docs_n, docs_lo, docs_hi):
    qualified = sum(1 for w in windows if w["recomputed_meets_5ms"])
    bounds = [w["recomputed_ms"] for w in windows]
    mism = [w["window"] for w in windows if not w["match"]]
    run = ", ".join(runs)
    src = f"<trial>/clock-bound.json + pi/clock-pi.jsonl + jetson/clock-jetson.jsonl ({len(windows)} windows)"
    report.add("clock", f"clock.{name}.windows", f"{name}: clock windows recomputed", len(windows), "windows", len(windows), run,
               src, [eq(f"{DOC_PERF} / {DOC_DEC}", docs_n, 0)])
    report.add("clock", f"clock.{name}.qualified", f"{name}: windows qualified (drift-based bound <= 5 ms)", qualified,
               "windows", len(windows), run, src, [eq(f"{DOC_PERF} (all qualified)", docs_n, 0)])
    report.add("clock", f"clock.{name}.bound", f"{name}: bound range over windows", [min(bounds), max(bounds)], "ms",
               len(windows), run, src, [rng(f"{DOC_PERF} ({docs_lo} to {docs_hi} ms)", docs_lo, docs_hi, 0)])
    report.add("clock", f"clock.{name}.saved", f"{name}: recomputed bound equals the saved clock-bound.json, all windows",
               len(windows) - len(mism), "windows", len(windows), run, src,
               [eq("saved clock-bound.json", len(windows), 0)], ("mismatching windows: " + ", ".join(mism)) if mism else "")


def sec_clock(report, ev, quotes):
    # The dedicated qualification windows.
    run = ev.need(IDS["clock"])
    pairs = [("bound-qual2.json", "all phases (720 s)"), ("bound-qual2-during.json", "during phase only")]
    for filename, label in pairs:
        window = clock_window(report, ev, ev.need(IDS["clock"], filename))
        report.windows.append({k: v for k, v in window.items() if k not in ("result", "saved")})
        result, saved = window["result"], window["saved"]
        src = f"{IDS['clock']}/{filename}"
        qs = [eq("saved " + filename, saved["CLOCK_UNCERTAINTY_MS"], 0)]
        if filename == "bound-qual2.json":
            qs.append(eq(f"{DOC_DEC} / deck clock_bound (2 ms)", 2, 0))
            if quotes.deck_value("clock_bound") is not None:
                qs.append(eq("deck results.json", quotes.deck_value("clock_bound"), 0))
            if quotes.report and "clock" in quotes.report:
                qs.append(eq("report data.json", quotes.report["clock"]["CLOCK_UNCERTAINTY_MS"], 0))
        report.add("clock", f"clock.{filename}.bound", f"clock bound, {label}", result["CLOCK_UNCERTAINTY_MS"], "ms",
                   result["client"]["samples"], IDS["clock"], src, qs, "drift-based model; samples = Pi tracking samples")
        report.add("clock", f"clock.{filename}.qualified", f"qualified at 5 ms, {label}", result["meets_5ms"], "bool",
                   result["client"]["samples"], IDS["clock"], src, [exact("saved " + filename, saved["meets_5ms"])])
        if filename == "bound-qual2.json":
            data = (quotes.report or {}).get("clock", {})
            for key, field, dec, unit in (("total", "total_s", 12, "s"), ("drift rate", "drift_rate_ppm", 3, "ppm"),
                                          ("base", "base_s", 9, "s")):
                qs = [eq("saved " + filename, saved[field], None)]
                if field in data:
                    qs.append(eq("report data.json", data[field], dec))
                report.add("clock", f"clock.{filename}.{field}", f"{label}: {key}", result[field], unit, None,
                           IDS["clock"], src, qs)
            qs = [eq("saved " + filename, saved["client"]["window_s"], 3), eq("report data.json window_s (1 dp)", 720.0, 1)]
            report.add("clock", "clock.qual2.window", "all-phases window length", result["client"]["window_s"], "s",
                       result["client"]["samples"], IDS["clock"], src, qs)
            report.add("clock", "clock.qual2.samples", "tracking samples per board", result["client"]["samples"], "samples",
                       result["client"]["samples"], IDS["clock"], src, [eq("saved + report data.json", 145, 0)])
    # The first window (older collector format), recomputed under the drift model.
    older = ev.need(IDS["clock1"], "recomputation-drift-model.json")
    window = clock_window(report, ev, older)
    report.windows.append({k: v for k, v in window.items() if k not in ("result", "saved")})
    report.add("clock", "clock.qual1.drift", "first window (older collector) re-evaluated under the drift model",
               window["recomputed_ms"], "ms", window["samples"], IDS["clock1"], IDS["clock1"] + "/recomputation-drift-model.json",
               [eq("saved recomputation-drift-model.json", window["saved_ms"], 0)])
    report.add("clock", "clock.qual1.rejected", "half-span (4 ms) and full-span (7 to 16 ms) bound models", None, "", None,
               IDS["clock1"], "bound-qual1-*.json", [],
               "rejected models: the code that produced them was not retained, so they are not recomputed")
    # Every per-trial window, aggregated per run.
    load = [d / "x" for d in accepted_trials(ev.need(IDS["load"]))]
    groups = [("load pilot (ramp and sweep)", [IDS["load"]], 33, 1, 3),
              ("constrained link", [IDS["constrained"]], 12, 1, 2),
              ("paired 8/s and 16/s", IDS["paired"][:2], 24, 1, 2),
              ("paired heavier foreground", IDS["paired"][2:], 12, 1, 2)]
    del load
    for name, runs, n, lo, hi in groups:
        windows = []
        for run_name in runs:
            root = ev.need(run_name)
            if run_name.startswith("week1-paired"):
                dirs = sorted(p for p in root.glob("pair-*") if p.is_dir())
            else:
                dirs = accepted_trials(root)
            for directory in dirs:
                path = directory / "clock-bound.json"
                if not path.exists():
                    raise MissingEvidence(f"missing window summary: {path}")
                window = clock_window(report, ev, path)
                windows.append(window)
                report.windows.append({k: v for k, v in window.items() if k not in ("result", "saved")})
        clock_aggregate(report, ev, name, runs, windows, n, lo, hi)


# ---------------------------------------------------------------- load sweep and constrained link

def replay(trace):
    rows = read_rows(trace)
    run = profile_summary.one(rows, "profile_run")
    offers, outcomes, _ = profile_summary.check_replay(rows, run)
    ok = [r for r in outcomes if r["status"] == "OK"]
    elapsed = max(r["completed_ns"] for r in outcomes) - run["start_ns"]
    span = offers[-1]["release_ns"] - offers[0]["release_ns"]
    latency = [(r["completed_ns"] - r["release_ns"]) / 1e6 for r in ok]
    return {"offered": len(offers), "statuses": dict(Counter(r["status"] for r in outcomes)), "ok": len(ok),
            "offered_per_s": (len(offers) - 1) * 1e9 / span if span > 0 else None,
            "ok_per_s": len(ok) * 1e9 / elapsed if elapsed > 0 else None,
            "p50": pct(latency, 50) if latency else None, "p95": pct(latency, 95) if latency else None,
            "p99": pct(latency, 99) if latency else None, "workers": run.get("workers"), "run": run}


TRIAL = re.compile(r"^(b\d+)-(normal|constrained)-(p\d+)-w\d+(?:-a(\d+))?$")


def trials(ev, run_name, arm):
    """Accepted trials per (block, rate tag): the highest attempt that has a requester summary."""
    root = ev.need(run_name)
    chosen, notes = {}, []
    for directory in sorted(root.iterdir()):
        m = TRIAL.match(directory.name)
        if not (directory.is_dir() and m and m.group(2) == arm):
            continue
        key = (m.group(1), m.group(3))
        attempt = int(m.group(4) or 1)
        if not (directory / "remote-summary.json").exists():
            notes.append(f"{directory.name}: no requester summary, treated as a failed attempt and excluded")
            continue
        if key in chosen:
            notes.append(f"{directory.name} and {chosen[key][1].name} both have summaries; the later attempt is used")
        if key not in chosen or attempt > chosen[key][0]:
            chosen[key] = (attempt, directory)
    return {key: directory for key, (_, directory) in chosen.items()}, notes


def pooled(trial_list):
    ok = sum(t["ok"] for t in trial_list)
    offered = sum(t["offered"] for t in trial_list)
    failures = Counter()
    for t in trial_list:
        failures.update({k: v for k, v in t["statuses"].items() if k != "OK"})
    return {"n": len(trial_list), "offered_per_s": sum(t["offered_per_s"] for t in trial_list) / len(trial_list),
            "ok_per_s": sum(t["ok_per_s"] for t in trial_list) / len(trial_list), "success_pct": 100 * ok / offered,
            "ok": ok, "offered": offered, "failures": dict(failures),
            **{p: median([t[p] for t in trial_list]) for p in ("p50", "p95", "p99")}}


LOAD_TABLE = {  # offered, completed, success %, p50, p95, p99 as printed in docs/performance-profiling.md (sweep table)
    "p250": (4.00, 4.01, 100.0, 52.2, 58.8, 62.4), "p125": (8.00, 8.01, 100.0, 52.0, 58.1, 63.4),
    "p78": (12.82, 12.83, 100.0, 47.6, 56.7, 61.3), "p62": (16.13, 16.11, 99.9, 43.8, 54.5, 58.7),
    "p50": (20.00, 19.46, 97.3, 38.9, 50.1, 55.5), "p42": (23.81, 20.44, 85.8, 35.3, 52.0, 54.7),
    "p31": (32.26, 16.23, 50.3, 43.7, 54.0, 57.7)}
CONSTRAINED_TABLE = {  # normal ms (integers), constrained completed, success %, p50/p95/p99 ms, failures
    "p250": ((52, 59, 62), 3.54, 88.3, (197, 318, 322), {"RESOURCE_EXHAUSTED": 84}),
    "p125": ((52, 58, 63), 3.80, 47.7, (408, 616, 742), {"RESOURCE_EXHAUSTED": 693, "OVERFLOW": 60}),
    "p78": ((48, 57, 61), 3.90, 30.6, (503, 711, 790), {"RESOURCE_EXHAUSTED": 731, "OVERFLOW": 873}),
    "p62": ((44, 55, 59), 3.90, 24.3, (510, 713, 809), {"RESOURCE_EXHAUSTED": 714, "OVERFLOW": 1483})}


def sec_load(report, ev, quotes):
    run_name = IDS["load"]
    root = ev.need(run_name)
    report.notes.extend(trials(ev, run_name, "normal")[1])
    chosen, _ = trials(ev, run_name, "normal")
    by_tag = {}
    results = {}
    for key, directory in sorted(chosen.items()):
        results[directory.name] = replay(directory / "pi" / "remote.jsonl")
        by_tag.setdefault(key[1], []).append(results[directory.name])
    # ramp
    ramp = []
    for directory in sorted(root.glob("ramp-r*")):
        if (directory / "remote-summary.json").exists():
            ramp.append((directory.name, replay(directory / "pi" / "remote.jsonl")))
    ramp.sort(key=lambda item: item[1]["offered_per_s"])
    saved_ramp = read_json(ev.need(run_name, "capacity.json"))
    data_ramp = ((quotes.report or {}).get("load") or {}).get("ramp", [])
    doc_ramp = {23.81: {"refused": 24.5}, 32.26: {"ok": 16.2, "success": 50.2}, 47.62: {"ok": 23.5},
                62.5: {"ok": 29.0, "success": 46.3}}
    for index, (name, r) in enumerate(ramp):
        qs = []
        if index < len(data_ramp):
            qs.append(eq("report data.json ramp success_per_s", data_ramp[index]["success_per_s"], 2))
        qs.append(eq("saved capacity.json step", saved_ramp["steps"][index]["success_per_s"], 6)) \
            if index < len(saved_ramp["steps"]) else None
        quoted_doc = doc_ramp.get(round(r["offered_per_s"], 2), {})
        if "ok" in quoted_doc:
            qs.append(eq(f"{DOC_PERF} ramp text", quoted_doc["ok"], 1))
        report.add("load", f"load.ramp.{name}.ok", f"ramp at {r['offered_per_s']:.2f}/s offered: completed per second",
                   r["ok_per_s"], "req/s", r["offered"], run_name, f"{run_name}/{name}/pi/remote.jsonl",
                   [q for q in qs if q], f"statuses {r['statuses']}")
        success = 100 * r["ok"] / r["offered"]
        if "success" in quoted_doc or "refused" in quoted_doc:
            q = eq(f"{DOC_PERF} ramp text", quoted_doc["success"], 1) if "success" in quoted_doc \
                else eq(f"{DOC_PERF} ramp text (refused share)", quoted_doc["refused"], 1)
            value = success if "success" in quoted_doc else 100 - success
            report.add("load", f"load.ramp.{name}.success", f"ramp at {r['offered_per_s']:.2f}/s: "
                       f"{'success' if 'success' in quoted_doc else 'refused'} share", value, "%", r["offered"], run_name,
                       f"{run_name}/{name}/pi/remote.jsonl", [q])
    capacity = max(r["ok_per_s"] for _, r in ramp)
    qs = [eq("saved capacity.json", saved_ramp["capacity_successful_per_s"], 9)]
    if data_ramp:
        qs.append(eq("report data.json ramp_capacity", quotes.report["load"]["ramp_capacity"], 2))
    qs.append(eq(f"{DOC_PERF} (28.97 per second)", 28.97, 2))
    report.add("load", "load.ramp.capacity", "ramp capacity (maximum delivered, the overload ceiling, not the knee)", capacity,
               "req/s", len(ramp), run_name, f"{run_name}/ramp-r*/pi/remote.jsonl", qs)
    # sweep per rate
    sweep_rows = {}
    for tag, items in by_tag.items():
        sweep_rows[tag] = pooled(items)
    for tag in sorted(sweep_rows, key=lambda t: sweep_rows[t]["offered_per_s"]):
        r = sweep_rows[tag]
        table = LOAD_TABLE.get(tag)
        base = f"load.sweep.{tag}"
        label = f"sweep at {r['offered_per_s']:.2f}/s offered"
        src = f"{run_name}/b*-normal-{tag}-w4*/pi/remote.jsonl"
        for field, name, units, dec, index in (("offered_per_s", "offered rate", "req/s", 2, 0),
                                                ("ok_per_s", "completed per second", "req/s", 2, 1),
                                                ("success_pct", "success", "%", 1, 2), ("p50", "response p50", "ms", 1, 3),
                                                ("p95", "response p95", "ms", 1, 4), ("p99", "response p99", "ms", 1, 5)):
            qs = [eq(f"{DOC_PERF} sweep table", LOAD_TABLE[tag][index], dec)] if table else []
            report.add("load", f"{base}.{field}", f"{label}: {name}", r[field], units, r["offered"] if field != "p50" else r["n"],
                       run_name, src, qs, f"{r['n']} trials pooled" if field == "offered_per_s" else "")
    # per trial against the report data file
    data_sweep = {t["trial"]: t for t in ((quotes.report or {}).get("load") or {}).get("sweep", [])}
    bad = []
    for name, r in results.items():
        t = data_sweep.get(name)
        if t is None:
            continue
        good = (t["offered"] == r["offered"] and t["statuses"] == r["statuses"]
                and abs(t["success_per_s"] - r["ok_per_s"]) <= _tol(2) and abs(t["p50_ms"] - r["p50"]) <= _tol(1)
                and abs(t["p95_ms"] - r["p95"]) <= _tol(1))
        if not good:
            bad.append(name)
    if data_sweep:
        report.add("load", "load.sweep.per-trial", "per-trial offered, statuses, completed/s, p50, p95 vs report data.json",
                   len(results) - len(bad), "trials", len(results), run_name, f"{run_name}/*/pi/remote.jsonl",
                   [eq("report data.json load.sweep", len(data_sweep), 0)] if len(data_sweep) != len(results)
                   or bad else [eq("report data.json load.sweep", len(results), 0)],
                   ("mismatching trials: " + ", ".join(bad)) if bad else "")
    # knee: highest rate with success >= 99 %, then the first rate below it
    ordered = sorted(sweep_rows.values(), key=lambda r: r["offered_per_s"])
    clean = [r for r in ordered if r["success_pct"] >= 99.0]
    below = [r for r in ordered if r["success_pct"] < 99.0 and r["offered_per_s"] > clean[-1]["offered_per_s"]]
    bracket = [clean[-1]["offered_per_s"], below[0]["offered_per_s"]] if clean and below else None
    report.add("load", "load.knee", "knee bracket: last offered rate with success >= 99 %, first rate below it", bracket,
               "req/s", len(ordered), run_name, f"{run_name}/b*-normal-*", [
                   rng(f"{DOC_PERF} (knee between 16 and 20)", 16.13, 20.0, 2)] if bracket else [],
               "threshold of 99 % is this tool's definition; the docs state the bracket only")
    refused = sum(sum(v for k, v in t["statuses"].items() if k != "OK") for t in results.values())
    other = sum(sum(v for k, v in t["statuses"].items() if k not in ("OK", "RESOURCE_EXHAUSTED"))
                for t in list(results.values()) + [r for _, r in ramp])
    report.add("load", "load.failures.nonhelper", "failures other than helper RESOURCE_EXHAUSTED (sweep and ramp)", other,
               "requests", sum(t["offered"] for t in results.values()), run_name, f"{run_name}/*/pi/remote.jsonl",
               [eq(f"{DOC_PERF} (all failures were helper refusals)", 0)], f"{refused} sweep refusals")
    sec_constrained(report, ev, quotes, sweep_rows)


def sec_constrained(report, ev, quotes, normal):
    run_name = IDS["constrained"]
    chosen, notes = trials(ev, run_name, "constrained")
    report.notes.extend(notes)
    by_tag, results = {}, {}
    for key, directory in sorted(chosen.items()):
        results[directory.name] = replay(directory / "pi" / "remote.jsonl")
        by_tag.setdefault(key[1], []).append(results[directory.name])
    if len(results) != 12:
        report.missing("constrained", f"expected 12 accepted constrained trials, found {len(results)}")
    for tag in sorted(by_tag, key=lambda t: pooled(by_tag[t])["offered_per_s"]):
        r = pooled(by_tag[tag])
        q = CONSTRAINED_TABLE.get(tag)
        src = f"{run_name}/b*-constrained-{tag}-w4/pi/remote.jsonl"
        label = f"constrained at {r['offered_per_s']:.2f}/s offered"
        norm = normal.get(tag)
        rows = [("ok_per_s", "completed per second", "req/s", 2, q[1] if q else None, r["ok_per_s"]),
                ("success_pct", "success", "%", 1, q[2] if q else None, r["success_pct"])]
        for i, p in enumerate(("p50", "p95", "p99")):
            rows.append((p, f"response {p}", "ms", 0, q[3][i] if q else None, r[p]))
        for field, name, units, dec, quoted, value in rows:
            report.add("constrained", f"constrained.{tag}.{field}", f"{label}: {name}", value, units, r["offered"], run_name, src,
                       [eq(f"{DOC_PERF} constrained table", quoted, dec)] if quoted is not None else [])
        if q:
            report.add("constrained", f"constrained.{tag}.failures", f"{label}: failures over the 3 trials", r["failures"],
                       "requests", r["offered"], run_name, src, [exact(f"{DOC_PERF} constrained table", q[4])])
        if norm and q:
            for i, p in enumerate(("p50", "p95", "p99")):
                report.add("constrained", f"constrained.{tag}.normal.{p}", f"same rate on the normal link: response {p}",
                           norm[p], "ms", norm["offered"], IDS["load"], f"{IDS['load']}/b*-normal-{tag}-w4*/pi/remote.jsonl",
                           [eq(f"{DOC_PERF} constrained table (normal column)", q[0][i], 0)])
            report.add("constrained", f"constrained.{tag}.vs", f"{label}: completed per second, constrained / normal",
                       r["ok_per_s"] / norm["ok_per_s"], "ratio", None, f"{run_name} vs {IDS['load']}", src, [])
    # the helper saw only OK attempts
    statuses, worker, one_trial = Counter(), [], None
    for name in sorted(results):
        rows = read_rows(ev.need(run_name, name, "jetson", "helper.jsonl"))
        attempts = [r for r in rows if r.get("event") == "helper_attempt"]
        statuses.update(r["status"] for r in attempts)
        worker.extend((r["physical_done_ns"] - r["dispatch_ns"]) / 1e6 for r in attempts if "dispatch_ns" in r)
        if name == "b1-constrained-p250-w4":
            one_trial = Counter(r["status"] for r in attempts)
    report.add("constrained", "constrained.helper.statuses", "helper attempt statuses over all 12 trials", dict(statuses),
               "attempts", sum(statuses.values()), run_name, f"{run_name}/*/jetson/helper.jsonl",
               [exact(f"{DOC_PERF} (the helper trace shows only OK attempts)", {"OK": sum(statuses.values())})])
    if one_trial is not None:
        report.add("constrained", "constrained.helper.p250", "helper attempts in b1-constrained-p250-w4", dict(one_trial),
                   "attempts", sum(one_trial.values()), run_name, f"{run_name}/b1-constrained-p250-w4/jetson/helper.jsonl",
                   [exact(f"{DOC_PERF} (212 of 212)", {"OK": 212})])
    if worker:
        report.add("constrained", "constrained.helper.worker", "helper worker time p50 (dispatch to physical done)",
                   pct(worker, 50), "ms", len(worker), run_name, f"{run_name}/*/jetson/helper.jsonl",
                   [eq(f"{DOC_PERF} (about 47 ms)", 47, 0)], "docs say 'near 47 ms'")


# ---------------------------------------------------------------- paired foreground

PAIR = re.compile(r"^pair-normal-(steady|variable)-r(\d+)-(helper-only|shared)$")


def foreground_arm(arm):
    rows = read_rows(arm / "jetson" / "foreground.jsonl")
    run = profile_summary.one(rows, "profile_run")
    offers, outcomes, _ = profile_summary.check_replay(rows, run)
    misses = sum(1 for r in outcomes if r["status"] != "OK" or r["completed_ns"] >= r["release_ns"] + run["deadline_ns"])
    latency = [(r["completed_ns"] - r["release_ns"]) / 1e6 for r in outcomes if r["status"] == "OK"]
    return {"offered": len(offers), "misses": misses, "ok": len(latency), "outcomes": outcomes, "run": run,
            "p50": pct(latency, 50), "p95": pct(latency, 95), "p99": pct(latency, 99),
            "statuses": dict(Counter(r["status"] for r in outcomes))}


def pair_metrics(root, regime, rep):
    base = foreground_arm(root / f"pair-normal-{regime}-r{rep}-helper-only")
    arm = root / f"pair-normal-{regime}-r{rep}-shared"
    share = foreground_arm(arm)
    remote = replay(arm / "pi" / "remote.jsonl")
    remote_run = remote["run"]["run_id"]
    attempts = [r for r in read_rows(arm / "jetson" / "helper.jsonl") if r.get("event") == "helper_attempt"]
    stop = max(r["completed_ns"] for r in share["outcomes"])
    window = [r for r in attempts if r["enter_ns"] < stop and r["end_ns"] > share["run"]["start_ns"]]
    other = [r for r in window if r.get("run_id") != remote_run]
    borrowed = [r for r in window if "onnx_done_ns" in r and r["onnx_start_ns"] < stop and r["onnx_done_ns"] > share["run"]["start_ns"]]
    fg = [r for r in share["outcomes"] if "onnx_done_ns" in r]
    simultaneous = sum(any(b["onnx_start_ns"] < f["onnx_done_ns"] and b["onnx_done_ns"] > f["onnx_start_ns"] for f in fg)
                       for b in borrowed)
    helper_only = [r for r in read_rows(root / f"pair-normal-{regime}-r{rep}-helper-only" / "jetson" / "helper.jsonl")
                   if r.get("event") == "helper_attempt" and r["enter_ns"] < max(o["completed_ns"] for o in base["outcomes"])
                   and r["end_ns"] > base["run"]["start_ns"]]
    return {"base": base, "share": share, "remote": remote, "window": len(borrowed), "simultaneous": simultaneous,
            "foreign": len(other), "helper_only_borrowed": len(helper_only),
            "pp": 100 * (share["misses"] - base["misses"]) / share["offered"] if share["offered"] else None}


def strip(arm):
    return {k: v for k, v in arm.items() if k not in ("outcomes", "run")}


PAIRED_DOCS = {
    # run index -> regime -> quotes (docs/performance-profiling.md paired sections)
    0: {"steady": {"overlap": [97, 87, 90], "den": 240, "borrowed_ok": (726, 726), "p50": (47, 48), "p95": (64, 66), "p99": (68, 70)},
        "variable": {"overlap": [105, 97, 97], "den": 237, "borrowed_ok": (726, 726), "p50": (48, 48), "p95": (64, 65), "p99": (67, 72)}},
    1: {"steady": {"overlap": [175, 181, 181], "den": (482, 483), "borrowed_ok": (1457, 1458), "p50": (42, 42), "p95": (54, 55), "p99": (58, 61)},
        "variable": {"overlap": [193, 194, 192], "den": (474, 476), "borrowed_ok": (1452, 1458), "p50": (42, 43), "p95": (54, 55), "p99": (60, 62)}},
    2: {"steady": {"overlap": None, "den": None, "overlap_range": (73, 78), "den_range": (120, 120), "pct": (60.8, 65), "pct_dec": 1,
                   "fg": {"p50": ((34.2, 34.6), (33.0, 33.5)), "p95": ((44.0, 44.4), (47.1, 48.1)), "p99": ((46.1, 46.9), (51.9, 52.0))},
                   "borrowed_ok": (366, 366)},
        "variable": {"overlap": None, "den": None, "overlap_range": (77, 80), "den_range": (117, 117), "pct": (66, 68), "pct_dec": 0,
                    "fg": {"p50": ((36.1, 37.1), (34.8, 35.1)), "p95": ((54.9, 59.3), (57.3, 60.5)), "p99": ((70.4, 74.9), (66.9, 72.9))},
                    "borrowed_ok": (366, 366)}}}
PCT_8_16 = {0: (36, 44, 0), 1: (36.3, 40.9, 1)}        # decisions/perf docs: overlap percentages at 8/s and 16/s


def sec_paired(report, ev, quotes):
    all_ok, pct_ab = 0, []
    for index, run_name in enumerate(IDS["paired"]):
        root = ev.need(run_name)
        metrics = {}
        for regime in ("steady", "variable"):
            for rep in (1, 2, 3):
                metrics[(regime, rep)] = pair_metrics(root, regime, rep)
        # integrity: nothing foreign in the window, helper-only arms had no borrowed activity
        foreign = sum(m["foreign"] for m in metrics.values())
        quiet = sum(m["helper_only_borrowed"] for m in metrics.values())
        src = f"{run_name}/pair-*/jetson/foreground.jsonl, helper.jsonl, pi/remote.jsonl"
        report.add("paired", f"paired.{index}.integrity", "borrowed activity of another run in a shared window / in a helper-only window",
                   [foreign, quiet], "attempts", 12, run_name, src, [lst("pair summary guards (must be 0)", [0, 0], 0)])
        # agreement with the saved pair summaries
        saved_bad = []
        for (regime, rep), m in metrics.items():
            saved = read_json(ev.need(run_name, "pairs", f"pair-normal-{regime}-r{rep}.json"))
            same = (saved["baseline"]["foreground_misses"] == m["base"]["misses"] and saved["shared"]["foreground_misses"] == m["share"]["misses"]
                    and saved["borrowed_onnx_executions_in_foreground_window"] == m["window"]
                    and saved["borrowed_onnx_executions_simultaneous_with_foreground_onnx"] == m["simultaneous"]
                    and abs(saved["foreground_miss_change_percentage_points"] - m["pp"]) < 1e-9
                    and all(saved[a]["successful_response_ns"][p] / 1e6 == m[b][p] for a, b in (("baseline", "base"), ("shared", "share"))
                            for p in ("p50", "p95", "p99"))
                    and saved["shared_remote"]["statuses"] == m["remote"]["statuses"])
            if not same:
                saved_bad.append(f"{regime}-r{rep}")
        report.add("paired", f"paired.{index}.saved", "recomputed misses, pp, overlap and latency percentiles equal the saved pairs/*.json",
                   12 - len(saved_bad), "pairs", 12, run_name, f"{run_name}/pairs/*.json",
                   [eq("saved pairs/*.json", 12, 0)], ("mismatching pairs: " + ", ".join(saved_bad)) if saved_bad else "")
        arms = [m[a] for m in metrics.values() for a in ("base", "share")]
        misses = max(a["misses"] for a in arms)
        total = sum(a["offered"] for a in arms)
        if index < 2:
            all_ok += sum(a["ok"] for a in arms)
            report.add("paired", f"paired.{index}.misses", "foreground deadline misses, worst arm of 12 (300 offers each)", misses,
                       "misses", total, run_name, src, [eq(f"{DOC_PERF} (0 of 300 in every arm)", 0, 0)])
            report.add("paired", f"paired.{index}.pp", "shared minus helper-only miss change, worst pair", max(abs(m["pp"]) for m in metrics.values()),
                       "pp", total, run_name, src, [eq(f"{DOC_PERF} (0.0 pp per repeat and pooled)", 0.0, 1)])
        for regime in ("steady", "variable"):
            reps = [metrics[(regime, r)] for r in (1, 2, 3)]
            doc = PAIRED_DOCS[index][regime]
            label = f"{run_name[-7:-1]} {regime}"
            bmiss = [m["base"]["misses"] for m in reps]
            smiss = [m["share"]["misses"] for m in reps]
            if index == 2:
                quoted = {"steady": ([0, 0, 0], [0, 0, 0]), "variable": ([7, 8, 8], [8, 9, 7])}[regime]
                report.add("paired", f"paired.{index}.{regime}.misses.base", f"{label}: misses per repeat, helper-only (of 300)",
                           bmiss, "misses", 900, run_name, src, [lst(f"{DOC_PERF} heavier-foreground table", quoted[0], 0)])
                report.add("paired", f"paired.{index}.{regime}.misses.shared", f"{label}: misses per repeat, shared (of 300)",
                           smiss, "misses", 900, run_name, src, [lst(f"{DOC_PERF} heavier-foreground table", quoted[1], 0)])
                pooled_pp = 100 * (sum(smiss) - sum(bmiss)) / 900
                report.add("paired", f"paired.{index}.{regime}.pp", f"{label}: pooled miss change", pooled_pp, "pp", 900, run_name, src,
                           [eq(f"{DOC_PERF} (+0.00 steady, +0.11 variable)", 0.0 if regime == "steady" else 0.11, 2)])
                report.add("paired", f"paired.{index}.{regime}.pp.rep", f"{label}: miss change per repeat", [m["pp"] for m in reps], "pp", 900,
                           run_name, src, [lst(f"{DOC_PERF} (+0.33, +0.33, -0.33)", [0, 0, 0] if regime == "steady" else [0.33, 0.33, -0.33], 2)])
                for p, (qb, qs) in doc["fg"].items():
                    report.add("paired", f"paired.{index}.{regime}.fg.{p}.base", f"{label}: foreground {p}, helper-only",
                               [m["base"][p] for m in reps], "ms", 900, run_name, src, [rng(f"{DOC_PERF} latency paragraph", qb[0], qb[1], 1)])
                    report.add("paired", f"paired.{index}.{regime}.fg.{p}.shared", f"{label}: foreground {p}, shared",
                               [m["share"][p] for m in reps], "ms", 900, run_name, src, [rng(f"{DOC_PERF} latency paragraph", qs[0], qs[1], 1)])
                report.add("paired", f"paired.{index}.{regime}.overlap", f"{label}: borrowed ONNX overlapping foreground ONNX",
                           [m["simultaneous"] for m in reps], "executions", sum(m["window"] for m in reps), run_name, src,
                           [rng(f"{DOC_PERF} ({doc['overlap_range'][0]}-{doc['overlap_range'][1]})", *doc["overlap_range"], 0)])
                report.add("paired", f"paired.{index}.{regime}.den", f"{label}: borrowed executions inside the foreground window",
                           [m["window"] for m in reps], "executions", None, run_name, src,
                           [rng(f"{DOC_PERF} (of {doc['den_range'][0]})", *doc["den_range"], 0)])
                report.add("paired", f"paired.{index}.{regime}.overlap-pct", f"{label}: overlap share",
                           [100 * m["simultaneous"] / m["window"] for m in reps], "%", None, run_name, src,
                           [rng(f"{DOC_PERF} / {DOC_DEC} ({doc['pct'][0]}-{doc['pct'][1]} percent)", *doc["pct"], doc["pct_dec"])])
            else:
                report.add("paired", f"paired.{index}.{regime}.overlap", f"{label}: borrowed ONNX overlapping foreground ONNX per repeat",
                           [m["simultaneous"] for m in reps], "executions", sum(m["window"] for m in reps), run_name, src,
                           [lst(f"{DOC_PERF} paired table", doc["overlap"], 0)])
                den = doc["den"] if isinstance(doc["den"], tuple) else (doc["den"], doc["den"])
                report.add("paired", f"paired.{index}.{regime}.den", f"{label}: borrowed executions inside the foreground window",
                           [m["window"] for m in reps], "executions", None, run_name, src, [rng(f"{DOC_PERF} paired table", *den, 0)])
                report.add("paired", f"paired.{index}.{regime}.fgp95", f"{label}: foreground p95 helper-only vs shared (mean of 3)",
                           [sum(m[a][ "p95"] for m in reps) / 3 for a in ("base", "share")], "ms", 900, run_name, src, [])
            r = [m["remote"] for m in reps]
            ok = sum(x["ok"] for x in r)
            offered = sum(x["offered"] for x in r)
            report.add("paired", f"paired.{index}.{regime}.borrowed-ok", f"{label}: borrowed requests OK",
                       [ok, offered], "requests", offered, run_name, src, [lst(f"{DOC_PERF} borrowed outcomes", doc["borrowed_ok"], 0)])
            for p in ("p50", "p95", "p99"):
                if index == 2:
                    break
                lo, hi = doc[p]
                report.add("paired", f"paired.{index}.{regime}.borrowed.{p}", f"{label}: borrowed latency {p}", [x[p] for x in r], "ms",
                           offered, run_name, src, [rng(f"{DOC_PERF} borrowed latency", lo, hi, 0)] if index < 2 else [])
        if index == 2:
            values = [100 * m["simultaneous"] / m["window"] for m in metrics.values()]
            report.add("paired", "paired.2.overlap-pct", "014355 both regimes: overlap share", values, "%", None, run_name, src,
                       [rng(f"{DOC_DEC} (60.8-68 percent)", 60.8, 68, 0)])
            for p, (lo, hi) in (("p50", (44, 48)), ("p95", (55, 59))):
                values = [m["remote"][p] for m in metrics.values()]
                report.add("paired", f"paired.{index}.borrowed.{p}", f"{run_name[-7:-1]} both regimes: borrowed latency {p}", values, "ms",
                           sum(m["remote"]["offered"] for m in metrics.values()), run_name, src,
                           [rng(f"{DOC_PERF} (borrowed latency p50 / p95: 44-48 / 55-59 ms)", lo, hi, 0)])
        if index < 2:
            pcts = [100 * m["simultaneous"] / m["window"] for m in metrics.values()]
            pct_ab.extend(pcts)
            report.add("paired", f"paired.{index}.overlap-pct", "overlap share over all 6 pairs", pcts, "%", None, run_name, src,
                       [rng(f"{DOC_PERF} ({PCT_8_16[index][0]}-{PCT_8_16[index][1]} percent)", *PCT_8_16[index])])
            shared95 = [m["share"]["p95"] for m in metrics.values()]
            lo, hi = ((57, 60) if index == 0 else (52, 53))
            report.add("paired", f"paired.{index}.fg.p95.shared", "foreground p95, shared arm (6 pairs)", shared95, "ms", 1800, run_name, src,
                       [rng(f"{DOC_PERF} ({lo}-{hi} ms)", lo, hi, 0)])
            report.add("paired", f"paired.{index}.fg.p95.base", "foreground p95, helper-only arm (mean of 6 pairs)",
                       sum(m["base"]["p95"] for m in metrics.values()) / 6, "ms", 1800, run_name, src,
                       [eq(f"{DOC_PERF} (51 ms)", 51, 0)])
    report.add("paired", "paired.overlap-pct.ab", "overlap share over both borrowed rates, 12 pairs", pct_ab, "%", None,
               "; ".join(IDS["paired"][:2]), "pair-*/jetson/helper.jsonl, foreground.jsonl", [rng(f"{DOC_DEC} (36-44 percent)", 36, 44, 0)])
    report.add("paired", "paired.ok", "foreground offers answered OK, runs 8/s and 16/s (12 pairs, 24 arms each x 300)", all_ok,
               "offers", 7200, "; ".join(IDS["paired"][:2]), "pair-*/jetson/foreground.jsonl", [eq(f"{DOC_PERF} (7200)", 7200, 0)])


# ---------------------------------------------------------------- Week 2 board acceptance

def recheck(sdir):
    """Re-run the Week 2 trace checker in memory (read-only) on a scenario's raw traces."""
    from . import trace_check
    pi, jet = sdir / "pi.jsonl", sdir / "jetson.jsonl"
    if not (pi.exists() and jet.exists() and (sdir / "expect.json").exists()):
        return None
    proxy = trace_check.load(sdir / "proxy.jsonl") if (sdir / "proxy.jsonl").exists() else None
    return trace_check.check(trace_check.load(pi), trace_check.load(jet), proxy, read_json(sdir / "expect.json"))


def pure_b01(root, results):
    """acceptance.compare_b01 writes b01-compare.json into its run directory, so run it on a temporary copy of
    the two scenario traces and leave the evidence untouched."""
    import shutil
    import tempfile
    from . import acceptance
    ran = {r["scenario"]: r for r in results}
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("F0a", "F0b"):
            if name in ran:
                target = Path(tmp) / ran[name]["dir"].replace("\\", "/")
                target.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(root / ran[name]["dir"].replace("\\", "/") / "pi.jsonl", target / "pi.jsonl")
        return acceptance.compare_b01(Path(tmp), results)


def sec_week2(report, ev, quotes):
    per_scenario, ids, wire, executions, first_three = {}, set(), set(), 0, 0
    for index, run_name in enumerate(IDS["week2"]):
        root = ev.need(run_name)
        summary = read_json(ev.need(run_name, "summary.json"))
        passed = disagree = 0
        unchecked = []
        for entry in summary["scenarios"]:
            sdir = root / entry["dir"].replace("\\", "/")
            check = read_json(ev.need(run_name, entry["dir"].replace("\\", "/"), "check.json"))
            ok = bool(check["pass"] and not check["violations"] and all(e.get("ok") for e in check["expectations"]))
            fresh = None
            try:
                fresh = recheck(sdir)
            except (OSError, ValueError, KeyError) as error:
                unchecked.append(f"{entry['id']} ({type(error).__name__})")
            if fresh is None:
                unchecked.append(f"{entry['id']} (traces absent)") if not any(entry["id"] in u for u in unchecked) else None
            elif bool(fresh["pass"]) != ok:
                disagree += 1
            passed += ok
            executions += 1
            ids.add(entry["id"])
            wire.add(entry["wire_run_id"])
            first_three += index < 3
            per_scenario.setdefault(entry["scenario"], []).append((run_name, ok, entry["id"]))
            if bool(entry["pass"]) != ok:
                disagree += 1
        n = len(summary["scenarios"])
        quoted = {0: 15, 1: 24, 2: 4}.get(index)
        report.add("week2", f"week2.{index}.runs", f"scenario runs passing the checker output ({run_name[-7:-1]})", passed, "runs", n,
                   run_name, f"{run_name}/scenarios/*/check.json", [eq("saved summary.json counts.pass", summary["counts"]["pass"], 0)] +
                   ([eq(f"{DOC_DEC}", quoted, 0)] if quoted else []), f"summary.json says pass={summary['pass']}; of {n} runs")
        report.add("week2", f"week2.{index}.consistency", f"saved check.json, summary.json and re-run of the checker agree ({run_name[-7:-1]})",
                   disagree, "disagreements", n, run_name, f"{run_name}/scenarios/*", [eq("expected 0", 0, 0)],
                   ("checker not re-run for: " + ", ".join(unchecked)) if unchecked else "all scenarios re-checked in memory")
        report.add("week2", f"week2.{index}.scenarios", f"distinct scenarios in the run ({run_name[-7:-1]})",
                   len({e["scenario"] for e in summary["scenarios"]}), "scenarios", n, run_name, f"{run_name}/summary.json",
                   [eq(f"{DOC_DEC}", {0: 13, 1: 18, 2: 2}[index], 0)] if index < 3 else [])
        if index == 0:
            from . import acceptance
            saved = read_json(ev.need(run_name, "b01-compare.json"))
            b01 = pure_b01(root, summary["scenarios"])
            report.add("week2", "week2.b01", "B01 Pi-local vs Jetson-remote detections, max absolute difference", b01.get("max_abs_diff"),
                       "", b01.get("pairs"), run_name, f"{run_name}/scenarios/F0a-B01-r1/pi.jsonl vs F0b-B01-r1/pi.jsonl",
                       [eq("saved b01-compare.json", saved["max_abs_diff"], None), eq(f"{DOC_DEC} (within 2.5e-4, 2 s.f.)", 2.5e-4, 5),
                        le("specification tolerance 1e-3", 1e-3)])
        facts = read_json(ev.need(run_name, "preflight.json"))["facts"]
        probe = {0: (5.4, 3.1, 49.141, 49.1), 3: (None, None, 47.57, 47.6)}.get(index)
        qs = lambda dec, val: [eq(f"{DOC_DEC}", val, dec)] if val is not None else []  # noqa: E731
        raw_note = "saved statistic; raw probe samples were not kept, so it is read, not recomputed"
        report.add("week2", f"week2.{index}.reconnect", f"preflight reconnect p99 ({run_name[-7:-1]})", facts["reconnect"]["p99_ms"], "ms",
                   facts["reconnect"]["n"], run_name, f"{run_name}/preflight.json", qs(1, probe[0] if probe else None), raw_note)
        report.add("week2", f"week2.{index}.overshoot", f"preflight handoff overshoot p99 ({run_name[-7:-1]})",
                   facts["handoff_overshoot"]["p99_ms"], "ms", facts["handoff_overshoot"]["n"], run_name, f"{run_name}/preflight.json",
                   qs(1, probe[1] if probe else None), raw_note)
        report.add("week2", f"week2.{index}.service", f"preflight CUDA service p50 ({run_name[-7:-1]})", float(facts["service_ms_p50"]), "ms",
                   int(facts["service_samples"]), run_name, f"{run_name}/preflight.json",
                   ([eq(f"{DOC_DEC}", probe[3], 1)] if probe else []), raw_note)
    scenarios = sorted(per_scenario)
    for name in scenarios:
        rows = per_scenario[name]
        report.add("week2", f"week2.scenario.{name}", f"scenario {name}: checker pass over its runs", sum(1 for r in rows if r[1]),
                   "runs", len(rows), "; ".join(sorted({r[0][-7:-1] for r in rows})), "scenarios/*/check.json",
                   [eq(f"{DOC_DEC} (all passed)", len(rows), 0)])
    report.add("week2", "week2.cumulative.scenarios", "distinct scenarios passed on the boards", len(scenarios), "scenarios", executions,
               "; ".join(IDS["week2"]), "summary.json of the four runs", [eq(f"{DOC_DEC} (31 catalog scenarios)", 31, 0)])
    report.add("week2", "week2.cumulative.runs", "scenario runs in the first three board runs (the 43-run schedule)", first_three, "runs",
               executions, "; ".join(IDS["week2"][:3]), "summary.json of the first three runs", [eq(f"{DOC_DEC} (43-run schedule)", 43, 0)])
    report.add("week2", "week2.cumulative.ids", "distinct wire run IDs over all four runs", len(wire), "runs", executions,
               "; ".join(IDS["week2"]), "summary.json wire_run_id", [eq("one per execution", executions, 0)],
               f"scenario labels such as F11-B07-r1 are numbered per invocation, so only {len(ids)} labels are distinct; "
               "the repeat suffix does not identify a run across invocations")
    report.add("week2", "week2.cumulative.executions", "scenario executions including the 12 reruns", executions, "runs", executions,
               "; ".join(IDS["week2"]), "summary.json of the four runs", [eq("15 + 24 + 4 + 12", 55, 0)])


# ---------------------------------------------------------------- driver

def render_markdown(report, root, started, notes):
    counts = report.counts()
    lines = [f"# Reproduction from saved evidence", "", f"Evidence root: `{root}`", f"Generated: {started}", "",
             "Summary: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())), ""]
    group = None
    for row in report.rows:
        if row["group"] != group:
            group = row["group"]
            lines += ["", f"## {group}", "", "| claim | recomputed | units | n | run ID | source | quoted | status |",
                      "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        quoted = "<br>".join(f"{q['src']}: {q['value']}{'' if q['ok'] else ' (X)'}" for q in row["quoted"]) or "-"
        claim = row["claim"] + (f" ({row['note']})" if row["note"] else "")
        cells = [claim, show(row["value"]), row["units"], "" if row["n"] is None else str(row["n"]), row["run_id"],
                 row["source"], quoted, row["status"]]
        lines.append("| " + " | ".join(c.replace("|", "/") for c in cells) + " |")
    if notes:
        lines += ["", "## Notes", ""] + [f"- {n}" for n in notes]
    return "\n".join(lines) + "\n"


def render_console(report, width=34):
    out = []
    head = f"{'status':9} {'claim':{width + 20}} {'recomputed':24} {'units':8} {'n':>6}  quoted"
    out.append(head)
    for row in report.rows:
        quoted = "; ".join(f"{q['src'][:22]}={q['value']}{'' if q['ok'] else '!'}" for q in row["quoted"])[:70]
        out.append(f"{row['status']:9} {row['claim'][:width + 19]:{width + 20}} {show(row['value'])[:24]:24} "
                   f"{row['units'][:8]:8} {'' if row['n'] is None else row['n']:>6}  {quoted}")
    return "\n".join(out)


def inside_evidence(root, out_dir):
    """True when `out_dir` is the root, a group folder, or an existing run directory or a place inside one."""
    try:
        out_dir.relative_to(root)
    except ValueError:
        return False
    if out_dir == root:
        return True
    layout = run_layout.load(root)
    rel = out_dir.relative_to(root).as_posix()
    if layout and (run_layout.group_matches(layout, rel) or run_layout.is_container(layout, rel)):
        return True                                    # a group folder, even one with no run in it yet
    group, name, _ = run_layout.split(root, out_dir)
    return (root / group / name).exists()


def default_root():
    here = Path(__file__).resolve().parents[1]
    sibling = here.parent / "fleetmesh" / "runs"
    return sibling if sibling.exists() else here / "runs"


def load_optional(path, default):
    path = Path(path) if path else default
    if path and path.exists():
        return read_json(path), path
    return None, path


def run(evidence_root, report_data=None, deck_data=None):
    ev = Evidence(evidence_root)
    report = Report()
    quotes = Quotes(report_data, deck_data)
    if not ev.root.is_dir():
        report.missing("evidence", f"evidence root does not exist: {ev.root}")
        return report
    for group, function in (("warm", sec_warm), ("cuda", sec_cuda), ("xprov", sec_xprov), ("clock", sec_clock),
                            ("load", sec_load), ("paired", sec_paired), ("week2", sec_week2)):
        guarded(report, group, function, report, ev, quotes)
    if report_data is None:
        report.notes.append("report data.json not found: quotes were taken from the saved run summaries and the embedded docs figures only")
    if deck_data is None:
        report.notes.append("deck results.json not found: deck quotes were not compared")
    return report


def main(argv=None):
    here = Path(__file__).resolve().parents[1]
    sibling = here.parent / "fleetmesh-wt-presentation"
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--evidence-root", type=Path, default=None, help="directory holding the run directories (default: main checkout runs/)")
    parser.add_argument("--out-dir", type=Path, default=None,
                        help="where to write reproduction.json and .md (default runs/reproduction/reproduce-<UTC>)")
    parser.add_argument("--report-data", type=Path, default=None, help="report/data.json to compare against (auto-detected when present)")
    parser.add_argument("--deck-data", type=Path, default=None, help="deck data/results.json to compare against (auto-detected when present)")
    args = parser.parse_args(argv)
    root = (args.evidence_root or default_root()).resolve()
    started = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = (args.out_dir or run_layout.new_run_path(here / "runs", "reproduce", stamp=started)).resolve()
    if inside_evidence(root, out_dir):
        print(f"refusing to write inside the evidence root: {out_dir}", file=sys.stderr)
        return 2
    report_data, report_path = load_optional(args.report_data, sibling / "report" / "data.json")
    deck_data, deck_path = load_optional(args.deck_data, sibling / "presentation" / "deck" / "data" / "results.json")
    report = run(root, report_data, deck_data)
    print(render_console(report))
    counts = report.counts()
    print("\n" + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    for note in report.notes:
        print("note:", note)
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {"tool_version": TOOL_VERSION, "generated_utc": started, "evidence_root": str(root),
               "report_data": str(report_path) if report_data else None, "deck_data": str(deck_path) if deck_data else None,
               "summary": counts, "claims": report.rows, "clock_windows": report.windows, "notes": report.notes}
    (out_dir / "reproduction.json").write_text(json.dumps(payload, indent=1, default=str), encoding="utf-8")
    (out_dir / "reproduction.md").write_text(render_markdown(report, root, started, report.notes), encoding="utf-8")
    print(f"wrote {out_dir / 'reproduction.json'} and reproduction.md")
    return 1 if counts.get("MISMATCH") or counts.get("MISSING") else 0


if __name__ == "__main__":
    sys.exit(main())
