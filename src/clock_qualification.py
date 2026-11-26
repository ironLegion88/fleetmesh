"""Clock qualification diagnostics for paired Pi and Jetson runs.

Stdlib only, so it can run on a board without the FleetMesh environment.

    python3 clock_qualification.py collect --out pi.jsonl --interval 5 --duration 600 --phase during
    python3 clock_qualification.py bound --mode local --client pi.jsonl --reference jetson.jsonl

``collect`` keeps one persistent ``chronyc -c`` process and sends ``tracking`` to it once
per interval. Wall and monotonic anchors are taken on the board immediately before the
request is written and after the reply line is read, so each sample records the whole
request-to-reply span. Sources, sourcestats and chronyd identity are gathered on a slower
cadence by separate spawns and are never inside a charged span. ``bound`` applies the
documented per-sample bound E = |System time| + root dispersion + root delay / 2 and adds
a drift allowance. The tracking spans are collector latency: they are reported, not gated.

Bound model (owner decision 2026-11-27, drift-based):
    bound = max client E + max reference |System time|
            + rate * max(worst sample gap, worst source age) + rate * max sample span
rounded up to whole milliseconds, minimum 1 ms. For each host, rate is the largest
(|Frequency| + Skew) among its tracking samples, in ppm. Frequency is the correction
chrony is applying and Skew is the uncertainty of that estimate, so together they bound
how fast the clock would walk if the correction stopped holding. The relative rate is the
sum over the two hosts. A fixed 10 ppm comparison and the half-span and full-span
sampling comparisons are reported next to the result.
"""
import argparse
import json
import math
import subprocess
import sys
import time

# Wall-versus-monotonic disagreement between consecutive samples above this means a step.
# Chrony slews at tens of ppm in practice (about 0.15 ms per 5 s), and the recorded
# disagreement is a few microseconds, so 1 ms separates a step from slewing.
STEP_THRESHOLD_MS = 1.0


def _run(cmd):
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        return out.stdout.strip() if out.returncode == 0 else "ERR rc=%d %s" % (out.returncode, out.stderr.strip())
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "ERR %s" % exc


def _read(path):
    try:
        with open(path) as handle:
            return handle.read().strip()
    except OSError:
        return ""


def parse_tracking(line):
    """Parse ``chronyc -c tracking`` (chrony 4.x). Returns seconds and ppm as floats."""
    f = line.split(",")
    if len(f) < 14:
        return None
    try:
        return {
            "ref_id": f[0], "ref_name": f[1], "stratum": int(f[2]), "ref_time": float(f[3]),
            "system_time_s": float(f[4]), "last_offset_s": float(f[5]), "rms_offset_s": float(f[6]),
            "freq_ppm": float(f[7]), "resid_freq_ppm": float(f[8]), "skew_ppm": float(f[9]),
            "root_delay_s": float(f[10]), "root_dispersion_s": float(f[11]),
            "update_interval_s": float(f[12]), "leap": f[13],
        }
    except ValueError:
        return None


class Reader:
    """Persistent chronyc session: one spawn, then one request and one reply line per sample."""

    def __init__(self):
        self.proc = subprocess.Popen(["chronyc", "-c"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     text=True, bufsize=1)

    def tracking(self):
        wall0, mono0 = time.time_ns(), time.monotonic_ns()
        self.proc.stdin.write("tracking\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline().strip()
        mono1, wall1 = time.monotonic_ns(), time.time_ns()
        return line, wall0, mono0, wall1, mono1

    def close(self):
        try:
            self.proc.stdin.close()
            self.proc.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            self.proc.kill()


def tracking_record(reader, phase, label, boot_id, host):
    line, wall0, mono0, wall1, mono1 = reader.tracking()
    return {
        "kind": "tracking", "label": label, "phase": phase, "host": host, "boot_id": boot_id,
        "wall_ns_start": wall0, "mono_ns_start": mono0, "wall_ns_end": wall1, "mono_ns_end": mono1,
        "span_ns": mono1 - mono0, "tracking_csv": line,
    }


def slow_record(phase, label, boot_id):
    return {
        "kind": "slow", "label": label, "phase": phase, "boot_id": boot_id,
        "wall_ns": time.time_ns(), "mono_ns": time.monotonic_ns(),
        "chronyd_pid": _run(["systemctl", "show", "chrony", "-p", "MainPID", "--value"]),
        "chrony_active_enter_mono_us": _run(["systemctl", "show", "chrony", "-p", "ActiveEnterTimestampMonotonic", "--value"]),
        "sources_csv": _run(["chronyc", "-c", "sources"]).splitlines(),
        "sourcestats_csv": _run(["chronyc", "-c", "sourcestats"]).splitlines(),
    }


def collect(args):
    host = _read("/etc/hostname")
    boot_id = _read("/proc/sys/kernel/random/boot_id")
    reader = Reader()
    start = time.monotonic()
    deadline = start + args.duration if args.duration else None
    next_tick, count = start, 0
    try:
        with open(args.out, "a") as out:
            while True:
                phase = (_read(args.phase_file) if args.phase_file else "") or args.phase
                out.write(json.dumps(tracking_record(reader, phase, args.label, boot_id, host)) + "\n")
                if count % args.slow_every == 0:
                    # Runs after the charged exchange. The next tick absorbs the time it takes.
                    out.write(json.dumps(slow_record(phase, args.label, boot_id)) + "\n")
                out.flush()
                count += 1
                next_tick += args.interval
                if deadline is not None and next_tick > deadline:
                    break
                time.sleep(max(0.0, next_tick - time.monotonic()))
                if args.stop_file and _read(args.stop_file):
                    break
    finally:
        reader.close()


def load(path):
    rows = []
    with open(path) as handle:
        for line in handle:
            rec = json.loads(line)
            if "kind" not in rec:
                # Records from the first three-call collector (run week1-clock-20261126T201632Z).
                slow = dict(rec, kind="slow", wall_ns=rec["wall_ns_start"], mono_ns=rec["mono_ns_start"])
                rec = dict(rec, kind="tracking", span_ns=rec["call_ns"]["tracking"])
                rows.append(slow)
            if rec["kind"] == "tracking":
                rec["t"] = parse_tracking(rec["tracking_csv"])
            rows.append(rec)
    return rows


def _pct(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


def host_summary(rows, phases, expect_ref, expect_source):
    keep = [r for r in rows if not phases or r["phase"] in phases]
    usable = [r for r in keep if r["kind"] == "tracking" and r["t"] is not None]
    slow = [r for r in keep if r["kind"] == "slow"]
    problems = ["unreadable tracking at mono %d" % r["mono_ns_start"]
                for r in keep if r["kind"] == "tracking" and r["t"] is None]
    if not usable:
        return None
    mono = [r["mono_ns_start"] for r in usable]
    gaps = [(b - a) / 1e9 for a, b in zip(mono, mono[1:])] or [0.0]
    for key in ("boot_id", "chronyd_pid", "chrony_active_enter_mono_us"):
        if len({r.get(key) for r in keep if key in r}) > 1:
            problems.append("%s changed (reboot or daemon restart)" % key)
    for prev, cur in zip(usable, usable[1:]):
        wall_d = (cur["wall_ns_start"] - prev["wall_ns_start"]) / 1e6
        mono_d = (cur["mono_ns_start"] - prev["mono_ns_start"]) / 1e6
        if abs(wall_d - mono_d) > STEP_THRESHOLD_MS:
            problems.append("wall clock stepped %.3f ms near mono %d" % (wall_d - mono_d, cur["mono_ns_start"]))
    refs = {r["t"]["ref_id"] for r in usable}
    if len(refs) > 1:
        problems.append("reference ID changed: %s" % sorted(refs))
    if expect_ref and refs != {expect_ref}:
        problems.append("reference ID %s differs from expected %s" % (sorted(refs), expect_ref))
    if any(r["t"]["leap"] != "Normal" for r in usable):
        problems.append("leap status not Normal")
    if expect_source:
        if not slow:
            problems.append("no sources snapshot to confirm the selected source")
        for r in slow:
            sel = [l.split(",") for l in r["sources_csv"] if l.split(",")[1:2] == ["*"]]
            if not sel or sel[0][2] != expect_source:
                problems.append("expected source %s not selected at mono %d" % (expect_source, r["mono_ns"]))
                break
    # Age of the data behind each sample: wall anchor minus chrony's reference time.
    ages = [r["wall_ns_start"] / 1e9 - r["t"]["ref_time"] for r in usable]
    lastrx = []
    for r in slow:
        for l in r["sources_csv"]:
            f = l.split(",")
            if len(f) > 6 and f[6].lstrip("-").isdigit():
                lastrx.append(int(f[6]))
    spans = [r["span_ns"] / 1e9 for r in usable]
    e_terms = [abs(r["t"]["system_time_s"]) + r["t"]["root_dispersion_s"] + r["t"]["root_delay_s"] / 2 for r in usable]
    return {
        "samples": len(usable), "slow_snapshots": len(slow), "window_s": (mono[-1] - mono[0]) / 1e9,
        "worst_gap_s": max(gaps), "max_E_s": max(e_terms),
        "max_abs_system_time_s": max(abs(r["t"]["system_time_s"]) for r in usable),
        "max_root_dispersion_s": max(r["t"]["root_dispersion_s"] for r in usable),
        "max_root_delay_s": max(r["t"]["root_delay_s"] for r in usable),
        "max_skew_ppm": max(r["t"]["skew_ppm"] for r in usable),
        "max_abs_frequency_ppm": max(abs(r["t"]["freq_ppm"]) for r in usable),
        "rate_ppm": max(abs(r["t"]["freq_ppm"]) + r["t"]["skew_ppm"] for r in usable),
        "max_reference_age_s": max(ages), "max_source_lastrx_s": max(lastrx) if lastrx else None,
        "max_step_check_ms": max([abs((c["wall_ns_start"] - p["wall_ns_start"]) - (c["mono_ns_start"] - p["mono_ns_start"])) / 1e6
                                  for p, c in zip(usable, usable[1:])] or [0.0]),
        "max_source_age_s": max(max(ages), max(lastrx) if lastrx else 0.0),
        "collector_latency_s": {"p50": _pct(spans, 0.5), "p95": _pct(spans, 0.95), "max": max(spans)},
        "problems": problems,
    }


def bound(args):
    phases = set(args.phases.split(",")) if args.phases else None
    client = host_summary(load(args.client), phases, None, args.expect_source)
    ref = host_summary(load(args.reference), phases, "7F7F0101" if args.mode == "local" else None, None)
    if client is None or ref is None:
        print(json.dumps({"qualified": False, "reason": "no usable samples"}))
        return 1
    if args.mode == "local":
        base = client["max_E_s"] + ref["max_abs_system_time_s"]
    else:
        base = client["max_E_s"] + ref["max_E_s"]
    gap = max(client["worst_gap_s"], ref["worst_gap_s"])
    # Age basis: the client's source age. A local reference has no source of its own, and
    # common mode includes both hosts.
    age = max(client["max_source_age_s"], ref["max_source_age_s"] if args.mode == "common" else 0.0)
    basis_s = max(gap, age)
    span_s = max(client["collector_latency_s"]["max"], ref["collector_latency_s"]["max"])
    rate_ppm = client["rate_ppm"] + ref["rate_ppm"]
    drift = rate_ppm * 1e-6 * (basis_s + span_s)
    total_s = base + drift

    def ms(seconds):
        return max(1, math.ceil(seconds * 1000 - 1e-9))

    bound_ms = ms(total_s)
    spans_sum = client["collector_latency_s"]["max"] + ref["collector_latency_s"]["max"]
    ten_drift = args.comparison_ppm * 1e-6 * basis_s
    comparisons_ms = {
        "fixed_%gppm_drift_model" % args.comparison_ppm: ms(base + args.comparison_ppm * 1e-6 * (basis_s + span_s)),
        "half_span_with_fixed_drift": ms(base + ten_drift + spans_sum / 2),
        "full_span_with_fixed_drift": ms(base + ten_drift + spans_sum),
    }
    problems = ["client: " + p for p in client["problems"]] + ["reference: " + p for p in ref["problems"]]
    result = {
        "arguments": {"mode": args.mode, "client": args.client, "reference": args.reference,
                      "comparison_ppm": args.comparison_ppm, "expect_source": args.expect_source,
                      "phases": args.phases, "timing_margin_ms": args.timing_margin_ms},
        "client": client, "reference": ref,
        "base_s": base, "drift_rate_ppm": rate_ppm, "drift_basis_s": basis_s,
        "worst_gap_s": gap, "worst_source_age_s": age, "max_sample_span_s": span_s,
        "drift_allowance_s": drift, "bound_model": "drift-based",
        "comparisons_ms": comparisons_ms, "collector_latency_reported_separately": True,
        "total_s": total_s, "CLOCK_UNCERTAINTY_MS": bound_ms,
        "meets_5ms": bound_ms <= 5 and not problems, "continuity_problems": problems,
    }
    if args.timing_margin_ms:
        result["meets_10pct_of_margin"] = bound_ms <= 0.1 * args.timing_margin_ms and not problems
    else:
        result["meets_10pct_of_margin"] = "not evaluated: smallest cross-host timing margin not yet known"
    print(json.dumps(result, indent=2))
    return 0 if not problems else 2


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--out", required=True)
    c.add_argument("--interval", type=float, default=5.0)
    c.add_argument("--duration", type=float, default=0.0, help="seconds; 0 runs until --stop-file is non-empty")
    c.add_argument("--phase", default="during", help="before, during or after")
    c.add_argument("--phase-file", help="file whose content overrides --phase on each sample")
    c.add_argument("--stop-file")
    c.add_argument("--slow-every", type=int, default=6, help="samples between sources and identity snapshots")
    c.add_argument("--label", default="")
    b = sub.add_parser("bound")
    b.add_argument("--mode", choices=["local", "common"], default="local")
    b.add_argument("--client", required=True, help="JSONL from the Pi (the client)")
    b.add_argument("--reference", required=True, help="JSONL from the Jetson (local reference or second client)")
    b.add_argument("--comparison-ppm", type=float, default=10.0, help="fixed drift rate for the comparison figures only")
    b.add_argument("--expect-source", help="numerical address the client must select")
    b.add_argument("--timing-margin-ms", type=float, help="smallest cross-host timing margin for the 10 percent check")
    b.add_argument("--phases", help="comma-separated phases to include, for example before,during,after")
    args = parser.parse_args(argv)
    if args.cmd == "collect":
        if not args.duration and not args.stop_file:
            parser.error("collect needs --duration or --stop-file")
        collect(args)
        return 0
    return bound(args)


if __name__ == "__main__":
    sys.exit(main())
