"""Clock qualification diagnostics for paired Pi and Jetson runs.

Stdlib only, so it can run on a board without the FleetMesh environment.

    python3 clock_qualification.py collect --out pi.jsonl --interval 5 --duration 600 --phase during
    python3 clock_qualification.py bound --mode local --client pi.jsonl --reference jetson.jsonl

``collect`` appends one JSON record per sample with wall and monotonic anchors, boot
and chronyd identity, and raw ``chronyc -c`` tracking, sources and sourcestats output.
``bound`` applies the documented per-sample bound E = |System time| + root dispersion +
root delay / 2, adds a drift and sampling allowance, and checks source continuity.
"""
import argparse
import json
import math
import subprocess
import sys
import time


def _run(cmd):
    t0 = time.monotonic_ns()
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        text = out.stdout.strip() if out.returncode == 0 else "ERR rc=%d %s" % (out.returncode, out.stderr.strip())
    except (OSError, subprocess.TimeoutExpired) as exc:
        text = "ERR %s" % exc
    return text, time.monotonic_ns() - t0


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
    return {
        "ref_id": f[0], "ref_name": f[1], "stratum": int(f[2]), "ref_time": float(f[3]),
        "system_time_s": float(f[4]), "last_offset_s": float(f[5]), "rms_offset_s": float(f[6]),
        "freq_ppm": float(f[7]), "resid_freq_ppm": float(f[8]), "skew_ppm": float(f[9]),
        "root_delay_s": float(f[10]), "root_dispersion_s": float(f[11]),
        "update_interval_s": float(f[12]), "leap": f[13],
    }


def sample(phase, label):
    wall0 = time.time_ns()
    mono0 = time.monotonic_ns()
    tracking, d1 = _run(["chronyc", "-c", "tracking"])
    sources, d2 = _run(["chronyc", "-c", "sources"])
    sourcestats, d3 = _run(["chronyc", "-c", "sourcestats"])
    # Anchor again after the calls so the sample spans [mono0, mono1].
    wall1 = time.time_ns()
    mono1 = time.monotonic_ns()
    pid, _ = _run(["systemctl", "show", "chrony", "-p", "MainPID", "--value"])
    started, _ = _run(["systemctl", "show", "chrony", "-p", "ActiveEnterTimestampMonotonic", "--value"])
    return {
        "label": label, "phase": phase, "host": _read("/etc/hostname"),
        "boot_id": _read("/proc/sys/kernel/random/boot_id"),
        "wall_ns_start": wall0, "mono_ns_start": mono0, "wall_ns_end": wall1, "mono_ns_end": mono1,
        "call_ns": {"tracking": d1, "sources": d2, "sourcestats": d3},
        "chronyd_pid": pid, "chrony_active_enter_mono_us": started,
        "tracking_csv": tracking, "sources_csv": sources.splitlines(), "sourcestats_csv": sourcestats.splitlines(),
    }


def collect(args):
    deadline = time.monotonic() + args.duration if args.duration else None
    next_tick = time.monotonic()
    with open(args.out, "a") as out:
        while True:
            phase = (_read(args.phase_file) if args.phase_file else "") or args.phase
            out.write(json.dumps(sample(phase, args.label)) + "\n")
            out.flush()
            next_tick += args.interval
            if deadline is not None and next_tick > deadline:
                break
            time.sleep(max(0.0, next_tick - time.monotonic()))
            if args.stop_file and _read(args.stop_file):
                break


def load(path):
    rows = []
    with open(path) as handle:
        for line in handle:
            rec = json.loads(line)
            rec["t"] = parse_tracking(rec["tracking_csv"]) if not rec["tracking_csv"].startswith("ERR") else None
            rows.append(rec)
    return rows


def host_summary(rows, phases, expect_ref, expect_source):
    usable, problems = [], []
    for rec in rows:
        if phases and rec["phase"] not in phases:
            continue
        if rec["t"] is None:
            problems.append("unreadable tracking at mono %d" % rec["mono_ns_start"])
            continue
        usable.append(rec)
    if not usable:
        return None
    mono = [r["mono_ns_start"] for r in usable]
    gaps = [(b - a) / 1e9 for a, b in zip(mono, mono[1:])] or [0.0]
    for key in ("boot_id", "chronyd_pid", "chrony_active_enter_mono_us"):
        if len({r[key] for r in usable}) > 1:
            problems.append("%s changed (reboot or daemon restart)" % key)
    for prev, cur in zip(usable, usable[1:]):
        wall_d = (cur["wall_ns_start"] - prev["wall_ns_start"]) / 1e6
        mono_d = (cur["mono_ns_start"] - prev["mono_ns_start"]) / 1e6
        # Slewing at the chrony maximum of 83333 ppm is far above ordinary corrections;
        # a wall-versus-monotonic discrepancy above 50 ms per interval means a step.
        if abs(wall_d - mono_d) > 50.0:
            problems.append("wall clock stepped %.3f ms near mono %d" % (wall_d - mono_d, cur["mono_ns_start"]))
    refs = {r["t"]["ref_id"] for r in usable}
    if len(refs) > 1:
        problems.append("reference ID changed: %s" % sorted(refs))
    if expect_ref and refs != {expect_ref}:
        problems.append("reference ID %s differs from expected %s" % (sorted(refs), expect_ref))
    if any(r["t"]["leap"] != "Normal" for r in usable):
        problems.append("leap status not Normal")
    if expect_source:
        for r in usable:
            sel = [l.split(",") for l in r["sources_csv"] if l.split(",")[1:2] == ["*"]]
            if not sel or sel[0][2] != expect_source:
                problems.append("expected source %s not selected at mono %d" % (expect_source, r["mono_ns_start"]))
                break
    e_terms = [abs(r["t"]["system_time_s"]) + r["t"]["root_dispersion_s"] + r["t"]["root_delay_s"] / 2 for r in usable]
    return {
        "samples": len(usable), "window_s": (mono[-1] - mono[0]) / 1e9, "worst_gap_s": max(gaps),
        "max_E_s": max(e_terms), "max_abs_system_time_s": max(abs(r["t"]["system_time_s"]) for r in usable),
        "max_root_dispersion_s": max(r["t"]["root_dispersion_s"] for r in usable),
        "max_root_delay_s": max(r["t"]["root_delay_s"] for r in usable),
        "max_skew_ppm": max(r["t"]["skew_ppm"] for r in usable),
        "max_call_s": max(sum(r["call_ns"].values()) for r in usable) / 1e9,
        "max_tracking_call_s": max(r["call_ns"]["tracking"] for r in usable) / 1e9,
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
    drift = gap * args.drift_ppm * 1e-6
    # The tracking reply is an instant inside the tracking call, which starts at the wall anchor.
    # tracking-half-span: anchor at the call midpoint, so each host adds half its call span.
    # full-span: add the whole collection (all three chronyc calls) per host, most conservative.
    if args.sampling_model == "full-span":
        sampling = client["max_call_s"] + ref["max_call_s"]
    else:
        sampling = (client["max_tracking_call_s"] + ref["max_tracking_call_s"]) / 2
    total_s = base + drift + sampling
    bound_ms = max(1, math.ceil(total_s * 1000 - 1e-9))
    problems = ["client: " + p for p in client["problems"]] + ["reference: " + p for p in ref["problems"]]
    result = {
        "mode": args.mode, "client": client, "reference": ref,
        "base_s": base, "drift_ppm": args.drift_ppm, "drift_allowance_s": drift,
        "sampling_model": args.sampling_model, "sampling_allowance_s": sampling, "total_s": total_s, "CLOCK_UNCERTAINTY_MS": bound_ms,
        "meets_5ms": bound_ms <= 5 and not problems, "continuity_problems": problems,
    }
    if args.timing_margin_ms:
        result["meets_10pct_of_margin"] = bound_ms <= 0.1 * args.timing_margin_ms and not problems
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
    c.add_argument("--label", default="")
    b = sub.add_parser("bound")
    b.add_argument("--mode", choices=["local", "common"], default="local")
    b.add_argument("--client", required=True, help="JSONL from the Pi (the client)")
    b.add_argument("--reference", required=True, help="JSONL from the Jetson (local reference or second client)")
    b.add_argument("--drift-ppm", type=float, default=10.0, help="conservative relative drift rate")
    b.add_argument("--expect-source", help="numerical address the client must select")
    b.add_argument("--timing-margin-ms", type=float, help="smallest cross-host timing margin for the 10 percent check")
    b.add_argument("--sampling-model", choices=["tracking-half-span", "full-span"], default="tracking-half-span")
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
