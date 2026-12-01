"""Week 3 policy runs: the workstation loopback harness (and, in T4, the resumable board driver).

    python -m fleetmesh.policy_runs workstation [--only P0,P4d] [--skip-unit] [--skip-calibration] [--seconds N]

Per arm, separate processes run on `Host` objects (the Week 2 `LocalHost` and `SshHost`): a fake device (workstation
only), the helper with its guard, the foreground stream and the requester, all sharing one start anchor. The arm's
traces go through the Week 2 checker plus `policy_check`, and every treatment arm in a calibration pair is paired
with its own helper-only control (`evaluation.pair`). Layer label for everything produced here: "workstation
loopback, fake-service model, harness exercised, not a result". Nothing is selected, budgeted or frozen.
"""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from . import evaluation, policy_check, policy_scenarios as ps, trace_check
from .faults import deterministic_request_id
from .acceptance import (OPENLY, ROOT, Env, LocalHost, build_workspace, git, new_rundir, offers_sha256,
                         run_unit, schedule_bytes, sha256_file, write_common, wire_run_id)

LAYER = "workstation loopback, fake-service model, harness exercised, not a result"
START_LEAD_MS = 4000          # shared start anchor lead on loopback (process start and imports)
NOT_RUN = {"C4": "not run: pending OD2 (no approved calibration split, scoring file or thresholds)",
           "split": "not run: pending OD2 (sizes, seeds and exclusions)",
           "held_out": "not run: no held-out data, settings frozen nowhere (pending OD4)"}


# Running one arm ----------------------------------------------------------------------------------------------


class ArmRun:
    """One arm attempt: stage files, start the processes, wait with hard timeouts, fetch, check."""

    def __init__(self, env, arm, subdir, *, state_port=None, run_hex=None, anchor_fn=None, hooks=None):
        self.env, self.arm = env, arm
        self.hooks = hooks or {}            # optional callables: before(), anchored(anchor_ns), end()
        self.id = arm["id"]
        self.sdir = env.rundir / subdir / self.id
        self.pi, self.jet = env.make_pi(self.sdir), env.make_jet(self.sdir)
        self.run_hex = run_hex or wire_run_id(env.name, self.id)
        self.ports = {"helper": env.port("helper"), "state": state_port or env.port("state"),
                      "device": env.port("device")}
        self.procs, self.owners, self.rcs = {}, {}, {}
        self.anchor_fn = anchor_fn or self._local_anchor
        self.config = copy.deepcopy(env.base_config)
        self.config["requester"].update(arm["requester"]["config"])
        self.config["helper"].update(arm["helper"]["config"])
        self.policy = copy.deepcopy(arm.get("policy_base") or env.policy_base)      # a condition arm brings its own base
        for section, values in arm["policy_config"].items():
            self.policy[section].update(values)
        self.policy["foreground"]["state_port"] = self.ports["state"]
        self.uses_device = env.fake_device
        self.fg = arm["foreground"]
        self.timeout_s = env.arm_timeout_s
        # E4 only: the Pi fault proxy, a helper fault plan and the flag that allows them (inert in every E3 arm)
        self.fault = arm.get("fault") or {}
        self.proxy_script = self.fault.get("proxy_script")
        self.has_helper_plan = bool(self.fault.get("helper_faults"))
        self.faulty = bool(self.proxy_script or self.has_helper_plan)
        self.transport = ("fault-proxy" if self.proxy_script else "loopback" if env.bind.startswith("127.") else "direct")
        if self.proxy_script:
            self.ports["proxy"] = env.port("proxy")

    # ---- commands
    def _local_anchor(self):
        return time.time_ns() + self.env.start_lead_ms * 1_000_000

    def helper_argv(self):
        e, a = self.env, self.arm
        argv = [e.python_jet, "-m", "fleetmesh", "--root", e.jet_root, "helper", "--site", "workstation"
                if e.python_jet == sys.executable else "jetson", "--revision", e.revision,
                "--config", self.jet.path("config.json"), "--run-id", self.run_hex,
                "--closed-runs-file", self.jet.path("closed-runs.txt"), "--bind", e.bind, "--pi-ip", e.pi_ip,
                "--port", str(self.ports["helper"]), "--detector", e.detector, "--transport-path", self.transport,
                "--stop-file", self.jet.path("stop-helper"),
                "--drain-timeout-ms", "15000", "--guard", a["guard"], "--policy-config", self.jet.path("policy.json")]
        if self.faulty and e.detector != "fake":
            argv.append("--allow-fault-injection")
        if self.has_helper_plan:
            argv += ["--fault-plan", self.jet.path("helper-plan.json")]
        if e.detector == "fake":
            argv += ["--allow-fault-injection", "--fake-service-ms", str(a["helper"]["service_ms"]),
                     "--fake-jitter-ms", str(a["helper"]["jitter_ms"])]
            if self.uses_device:
                argv += ["--fake-device", f"127.0.0.1:{self.ports['device']}"]
        return argv

    def foreground_argv(self, anchor):
        e, fg = self.env, self.fg
        argv = [e.python_jet, "-m", "fleetmesh.foreground", "--site", "workstation"
                if e.python_jet == sys.executable else "jetson", "--revision", e.revision,
                "--config", self.jet.path("config.json"), "--policy-config", self.jet.path("policy.json"),
                "--run-id", self.run_hex, "--root", e.jet_root, "--detector", e.detector,
                "--start-at-unix-ns", str(anchor), "--drain-timeout-ms", "10000"]
        if fg.get("pause_publish_ms"):
            argv += ["--pause-publish-ms", fg["pause_publish_ms"], "--allow-fault-injection"]
        for provider in getattr(e, "fg_providers", None) or ():
            argv += ["--provider", provider]
        if getattr(e, "fg_warmup", None):
            argv += ["--warmup", str(e.fg_warmup)]
        if "script" in fg:
            argv += ["--script", self.jet.path("fg-script.json"), "--script-hold-ms", str(fg["hold_ms"])]
        else:
            argv += ["--dataset", e.dataset["manifest"], "--schedule", self.jet.path("fg-schedule.json")]
        if e.detector == "fake":
            argv += ["--allow-fault-injection", "--fake-service-ms", str(ps.FAKE["foreground_ms"]),
                     "--fake-jitter-ms", str(ps.FAKE["jitter_ms"])]
            if self.uses_device:
                argv += ["--fake-device", f"127.0.0.1:{self.ports['device']}"]
        return argv

    def requester_sequence(self):
        """The arm's explicit offered observation IDs (one per offer), or None for the calibration cycle."""
        return self.arm["requester"].get("observation_ids")

    def requester_dataset(self):
        """The dataset the requester reads: the held-out manifest for an arm with an explicit offered sequence, else
        the deployment dataset (calibration images 1 to 3, unchanged)."""
        held_out = getattr(self.env, "requester_dataset", None)
        return held_out if self.requester_sequence() and held_out else self.env.dataset

    def client_endpoint(self):
        """(host, port) the requester dials: the helper, or the Pi fault proxy (listening on 127.0.0.1) in an E4 proxy arm."""
        if self.proxy_script:
            return "127.0.0.1", self.ports["proxy"]
        return self.env.target_ip, self.ports["helper"]

    def proxy_argv(self):
        e = self.env
        return [e.python_pi, "-m", "fleetmesh.fault_proxy", "--listen-port", str(self.ports["proxy"]), "--upstream-host",
                e.target_ip, "--upstream-port", str(self.ports["helper"]), "--source", e.pi_ip, "--script",
                self.pi.path("proxy-script.json"), "--run-id", self.run_hex, "--ready-file", self.pi.path("proxy-ready"),
                "--stop-file", self.pi.path("stop-proxy"), "--allow-fault-injection"]

    def helper_plan_bytes(self):
        """A fault entry for every offer, selected by the request ID the requester will derive from the wire run ID
        and the schedule index (so the plan is generated per attempt, after the attempt's run ID is known)."""
        spec = self.fault["helper_faults"]
        faults = [{"hook": spec["hook"], "select": {"request_id": deterministic_request_id(self.run_hex, i)},
                   "delay_ms": spec["delay_ms"]} for i in range(len(self.arm["requester"]["offsets_ms"]))]
        return json.dumps({"faults": faults}).encode()

    def requester_argv(self, anchor):
        e, a = self.env, self.arm
        argv = [e.python_pi, "-m", "fleetmesh", "--root", e.pi_root, "requester", "--site", "workstation"
                if e.python_pi == sys.executable else "pi", "--revision", e.revision,
                "--config", self.pi.path("config.json"), "--policy", a["policy"],
                "--policy-config", self.pi.path("policy.json"), "--dataset", self.requester_dataset()["manifest"],
                "--schedule", self.pi.path("schedule.json"), "--run-id", self.run_hex,
                "--target-ip", self.client_endpoint()[0], "--port", str(self.client_endpoint()[1]), "--detector", e.detector,
                "--transport-path", self.transport,
                "--start-at-unix-ns", str(anchor), "--drain-timeout-ms", "30000"]
        if self.faulty and e.detector != "fake":
            argv.append("--allow-fault-injection")
        if e.detector == "fake":
            argv += ["--allow-fault-injection", "--fake-service-ms", str(a["requester"]["local_service_ms"])]
        return argv

    # ---- processes
    def stage(self):
        a = self.arm
        config_bytes = json.dumps(self.config, indent=1).encode()
        policy_bytes = json.dumps(self.policy, indent=1).encode()
        for host in (self.pi, self.jet):
            host.put("config.json", config_bytes)
            host.put("policy.json", policy_bytes)
        self.schedule_sha = {}
        if a["policy"] is not None:
            requester_schedule = schedule_bytes(
                self.env, a["requester"]["offsets_ms"], observation_ids=self.requester_sequence(),
                dataset=self.requester_dataset())
            self.pi.put("schedule.json", requester_schedule)
            self.schedule_sha["requester"] = hashlib.sha256(requester_schedule).hexdigest()
        if self.fg and "script" in self.fg:
            self.jet.put("fg-script.json", json.dumps(self.fg["script"]))
        elif self.fg:
            offsets = self.fg.get("offsets_ms") or [n * self.fg["period_ms"] for n in range(self.fg["jobs"])]
            fg_schedule = schedule_bytes(
                self.env, offsets, {k: self.fg[k] for k in ("regime", "period_ms", "jitter_ms", "seed") if k in self.fg},
                observation_ids=self.fg.get("observation_ids"))
            self.jet.put("fg-schedule.json", fg_schedule)
            self.schedule_sha["foreground"] = hashlib.sha256(fg_schedule).hexdigest()
        if self.has_helper_plan:
            self.jet.put("helper-plan.json", self.helper_plan_bytes())
        if self.proxy_script:
            self.pi.put("proxy-script.json", json.dumps(self.proxy_script))
        self.sdir.mkdir(parents=True, exist_ok=True)
        (self.sdir / "arm-manifest.json").write_text(json.dumps(self.arm_manifest(config_bytes, policy_bytes), indent=1))
        (self.sdir / "config.json").write_bytes(config_bytes)
        (self.sdir / "policy.json").write_bytes(policy_bytes)
        expect = dict(a["expect"])
        if a["policy"] is not None:
            expect.setdefault("offers", len(a["requester"]["offsets_ms"]))
        if self.fg and "jobs" in self.fg:
            expect.setdefault("foreground_jobs", self.fg["jobs"])
        (self.sdir / "expect.json").write_text(json.dumps(expect, indent=1))
        self.expect = expect

    def arm_manifest(self, config_bytes, policy_bytes):
        """What this attempt offers and runs, with provenance: policy and runtime digests, the requester dataset
        digest, the offered sequence (image ID and JPEG sha256 per offer, its digest and the block rotation rule)
        and the foreground schedule digest and inputs. Written before the processes start."""
        a, sha = self.arm, lambda b: hashlib.sha256(b).hexdigest()
        out = {"arm": a["id"], "spec": a.get("spec"), "policy": a["policy"], "guard": a["guard"],
               "policy_config_sha256": sha(policy_bytes), "runtime_config_sha256": sha(config_bytes),
               **(a.get("provenance") or {})}
        seq = self.requester_sequence()
        if a["policy"] is not None and seq:
            data = self.requester_dataset()
            by_id = {o["id"]: o["sha256"] for o in data["observations"]}
            offsets = a["requester"]["offsets_ms"]
            out["requester"] = {
                "dataset_sha256": data["sha256"], "schedule_sha256": self.schedule_sha.get("requester"), "offers": len(seq), "distinct_images": len(set(seq)),
                "sequence_sha256": offers_sha256(offsets, seq),
                "offered": [{"index": i, "observation_id": oid, "jpeg_sha256": by_id[oid]} for i, oid in enumerate(seq)]}
        if self.fg and "offsets_ms" in self.fg:
            out["foreground"] = {"regime": self.fg.get("regime"), "jobs": len(self.fg["offsets_ms"]),
                                 "offsets_sha256": sha(json.dumps(self.fg["offsets_ms"]).encode()),
                                 "inputs": ("deployment dataset observation IDs " + str(sorted(set(self.fg["observation_ids"]))))
                                 if self.fg.get("observation_ids") else
                                 "deployment dataset observations with ID at most 3 (calibration images)",
                                 "schedule_sha256": self.schedule_sha.get("foreground"),
                                 "dataset_sha256": self.env.dataset["sha256"]}
        return out

    def spawn(self, name, host, argv, out, err):
        self.env.log("pi" if host is self.pi else "jetson", argv)
        self.procs[name] = host.popen(argv, out, err)
        self.owners[name] = (host, out)

    def wait_for(self, host, rel, needle, proc_name):
        deadline = time.monotonic() + self.env.ready_timeout
        while time.monotonic() < deadline:
            data = host.get(rel)
            if data is not None and (needle is None or needle in data):
                return
            if self.procs[proc_name].poll() is not None:
                raise RuntimeError(f"{proc_name} exited early (rc {self.procs[proc_name].returncode})")
            time.sleep(0.1)
        raise RuntimeError(f"{proc_name} not ready within {self.env.ready_timeout}s")

    def wait_proc(self, name, deadline):
        proc = self.procs[name]
        try:
            self.rcs[name] = proc.wait(timeout=max(1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            host, out = self.owners[name]
            host.kill(proc, out)
            self.rcs[name] = "timeout"
            raise RuntimeError(f"{name} exceeded the hard timeout ({self.timeout_s}s)")

    def terminate_all(self):
        for name, proc in self.procs.items():
            if proc.poll() is None:
                host, out = self.owners[name]
                host.kill(proc, out)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    def run(self):
        """Start, run and stop one arm. Returns an error string or None. Always cleans up and fetches traces."""
        error = None
        deadline = time.monotonic() + self.timeout_s
        try:
            self.stage()
            if "before" in self.hooks:
                self.hooks["before"]()
            if self.uses_device:
                self.spawn("device", self.jet, [self.env.python_jet, "-m", "fleetmesh.fake_device", "--port",
                                                 str(self.ports["device"])], "device.out", "device.err")
                self.wait_for(self.jet, "device.out", b"listening", "device")
            self.spawn("helper", self.jet, self.helper_argv(), "jetson.jsonl", "jetson.err")
            self.wait_for(self.jet, "jetson.jsonl", b'"run_start"', "helper")
            if self.proxy_script:
                self.spawn("proxy", self.pi, self.proxy_argv(), "proxy.jsonl", "proxy.err")
                self.wait_for(self.pi, "proxy-ready", None, "proxy")
            anchor = self.anchor_fn()
            if "anchored" in self.hooks:
                self.hooks["anchored"](anchor)
            if self.fg:
                self.spawn("foreground", self.jet, self.foreground_argv(anchor), "foreground.jsonl", "foreground.err")
            if self.arm["policy"] is not None:
                self.spawn("requester", self.pi, self.requester_argv(anchor), "pi.jsonl", "pi.err")
                self.wait_proc("requester", deadline)
            if self.fg:
                self.wait_proc("foreground", deadline)
            if self.proxy_script:
                self.pi.put("stop-proxy", b"stop")
                self.wait_proc("proxy", deadline)
            self.jet.put("stop-helper", b"stop")
            self.wait_proc("helper", deadline)
        except Exception as exc:                       # keep what exists; the arm is reported as failed
            error = f"{type(exc).__name__}: {exc}"
        finally:
            self.terminate_all()
            if "end" in self.hooks:
                try:
                    self.hooks["end"]()
                except Exception as exc:
                    error = error or f"end hook failed: {type(exc).__name__}: {exc}"
            self.fetch()
        for name in ("requester", "foreground", "helper"):
            if name in self.rcs and self.rcs[name] not in (0,) and error is None:
                error = f"{name} exited with {self.rcs[name]}"
        return error

    def fetch(self):
        for host, names in ((self.pi, ("pi.jsonl", "pi.err", "proxy.jsonl", "proxy.err")),
                            (self.jet, ("jetson.jsonl", "jetson.err", "foreground.jsonl", "foreground.err",
                                        "device.out", "device.err"))):
            if host.kind == "local":
                continue
            for rel in names:
                try:
                    data = host.get(rel)
                    if data is not None:
                        (self.sdir / rel).write_bytes(data)
                except OSError:
                    pass

    # ---- checks and summaries
    def trace(self, name):
        path = self.sdir / name
        return trace_check.load(path) if path.exists() else None

    def proxy_used(self):
        """A proxy arm is void if no connection ever reached the proxy."""
        path = self.sdir / "proxy.jsonl"
        return path.exists() and any(json.loads(line).get("event_type") == "fault"
                                     for line in path.read_text().splitlines() if line)

    def check(self):
        """Run the checker; returns {'pass', 'violations', 'policy_violations', 'detail'}."""
        out = self.sdir / "check.json"
        pi, jetson, fg = self.trace("pi.jsonl"), self.trace("jetson.jsonl"), self.trace("foreground.jsonl")
        if jetson is None:
            return {"pass": False, "violations": 1, "policy_violations": 0, "detail": "no helper trace"}
        if self.arm["policy"] is not None:
            argv = [sys.executable, "-m", "fleetmesh.policy_check", "--pi", str(self.sdir / "pi.jsonl"),
                    "--jetson", str(self.sdir / "jetson.jsonl"), "--expect", str(self.sdir / "expect.json"),
                    "--out", str(out)]
            if fg is not None:
                argv += ["--foreground", str(self.sdir / "foreground.jsonl")]
            if self.proxy_script:
                if not self.proxy_used():
                    (self.sdir / "check.txt").write_text("FAIL: no connection reached the fault proxy" + chr(10))
                    return {"pass": False, "violations": 1, "policy_violations": 0,
                            "detail": ["no connection reached the fault proxy (the arm bypassed it)"]}
                argv += ["--proxy", str(self.sdir / "proxy.jsonl")]
            self.env.log("workstation", argv)
            done = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, **OPENLY})
            (self.sdir / "check.txt").write_text(done.stdout + done.stderr)
            report = json.loads(out.read_text()) if out.exists() else {"pass": False, "violations": ["checker crashed"]}
            return {"pass": done.returncode == 0, "violations": len(report["violations"]),
                    "policy_violations": len(report.get("policy_violations", [])),
                    "detail": [v["message"] for v in report["violations"] + report.get("policy_violations", [])][:5]
                    + [e for e in report.get("expectations", []) if not e["ok"]][:5]}
        report = check_control(jetson, fg, self.expect)
        out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        self.env.log("workstation", ["check_control", str(self.sdir)])
        return {"pass": report["pass"], "violations": len(report["violations"]), "policy_violations": 0,
                "detail": report["violations"][:5]}


def check_control(jetson, foreground, expect):
    """A helper-only control: the helper trace is well formed, the foreground invariants hold, and no borrowed
    admission or dispatch exists (the pairing rule in `evaluation.pair` checks the foreground window itself)."""
    report = trace_check.Report()
    start = trace_check.check_common(report, jetson, "jetson", "jetson")
    if start:
        trace_check.check_helper(report, jetson, start)
    violations = [dict(v) for v in report.violations]
    if foreground is not None:
        violations += policy_check.check_policy(None, None, foreground, expect)
    if any(e.get("event_type") in ("admission", "dispatch") for e in jetson):
        violations.append({"rule": "control_idle", "message": "helper-only control has admission or dispatch events"})
    return {"pass": not violations, "violations": violations, "kind": "helper-only control"}


def run_arm(env, arm, subdir, **kw):
    """Run, check and summarize one arm. Returns a result dict (never raises)."""
    runner = ArmRun(env, arm, subdir, **kw)
    started = time.monotonic()
    error = runner.run()
    checked = runner.check() if error is None or (runner.sdir / "jetson.jsonl").exists() else {
        "pass": False, "violations": 0, "policy_violations": 0, "detail": "no traces"}
    result = {"id": arm["id"], "policy": arm["policy"], "guard": arm["guard"], "dir": f"{subdir}/{arm['id']}",
              "pass": error is None and checked["pass"], "error": error, "checker": checked,
              "seconds": round(time.monotonic() - started, 1), "run_id": runner.run_hex, "rcs": runner.rcs}
    summary = {}
    pi, jetson, fg = runner.trace("pi.jsonl"), runner.trace("jetson.jsonl"), runner.trace("foreground.jsonl")
    if pi and jetson:
        summary["requester"] = evaluation.summarize_requester(pi, jetson)
    if fg and runner.fg and "jobs" in runner.fg:
        summary["foreground"] = evaluation.foreground_summary(fg, runner.fg["jobs"])
    (runner.sdir / "summary.json").write_text(json.dumps(summary, indent=1, sort_keys=True))
    result["summary"] = summary
    result["_runner"] = runner
    return result


# Calibration pairs --------------------------------------------------------------------------------------------


def run_pair(env, treatment, control, subdir, index, policy):
    """One treatment/control pair. Order alternates with `index` (control first on even indices). The two arms
    share the foreground schedule, the policy file and the state port; only the arm's own run ID differs."""
    state_port = env.port("state")
    order = [control, treatment] if index % 2 == 0 else [treatment, control]
    results = {}
    for item in order:
        print(f"[{item['id']}] running", flush=True)
        res = run_arm(env, item, subdir, state_port=state_port)
        print(f"[{item['id']}] {'pass' if res['pass'] else 'FAIL'} ({res['seconds']}s)", flush=True)
        results["control" if item is control else "treatment"] = res
    pair, problem = None, None
    try:
        arms = {k: {"foreground": results[k]["_runner"].trace("foreground.jsonl"),
                    "jetson": results[k]["_runner"].trace("jetson.jsonl")} for k in results}
        pair = evaluation.pair(arms["treatment"], arms["control"], policy=policy,
                               scheduled_jobs=treatment["foreground"]["jobs"], seed=0)
    except (ValueError, TypeError, KeyError) as exc:
        problem = f"{type(exc).__name__}: {exc}"
    return results, pair, problem


def refusal_reasons(jetson):
    """Every helper admission refusal reason with its count (not only FIXED_ALLOWANCE)."""
    reasons = {}
    for e in jetson:
        if e.get("event_type") == "admission" and e.get("failure_reason"):
            reasons[e["failure_reason"]] = reasons.get(e["failure_reason"], 0) + 1
    return reasons


def point_record(point, results, pair):
    treatment = results["treatment"]["summary"]["requester"]
    jetson = results["treatment"]["_runner"].trace("jetson.jsonl")
    seconds = results["treatment"]["_runner"].arm["seconds"]
    reasons = refusal_reasons(jetson)
    refused = reasons.get("FIXED_ALLOWANCE", 0)
    service = sum(e.get("service_ns", 0) for e in jetson if e.get("event_type") == "work_end")
    offered = treatment["offered"]
    return {"point": point["point"], "repeat": 1, "reference": point["reference"],
            "allowance_ms": point["allowance_ms"], "layer": LAYER, "offered": offered,
            "timely_valid_rate": treatment["timely_valid_rate"], "timely_useful_rate": None,
            "fixed_allowance_refusal_rate": evaluation.pct(refused, offered),
            "fallback_rate": treatment["fallback_rate"], "borrowed_service_per_s_ms": service / 1e6 / seconds,
            "delta_pp": pair["delta_pp"], "p95_delta_ms": pair["p95_delta_ms"], "p99_delta_ms": pair["p99_delta_ms"],
            "min_slack_ns": pair["min_slack_ns"], "foreground_miss_rate": pair["treatment"]["miss_rate"],
            "control_miss_rate": pair["control"]["miss_rate"], "success_latency_ns": treatment["success_latency_ns"],
            "clock_bound_ms": None, "helper_refusals": reasons}


def run_c1(env, rundir, seconds):
    out = rundir / "calibration" / "b3-sweep"
    rows, results_all = [], []
    for index, point in enumerate(ps.sweep_points()):
        treatment, control = ps.sweep_arms(point, seconds)
        results, pair, problem = run_pair(env, treatment, control, "calibration/b3-sweep", index, "B3")
        results_all += [{k: v for k, v in r.items() if not k.startswith("_")} for r in results.values()]
        if pair is not None and all(r["pass"] for r in results.values()):
            rows.append(point_record(point, results, pair))
            (out / treatment["id"] / "pair.json").write_text(json.dumps(pair, indent=1, sort_keys=True))
        else:
            results_all.append({"id": treatment["id"], "pass": False, "pairing_problem": problem})
    table = evaluation.sweep(rows)
    table["layer"] = LAYER
    (out).mkdir(parents=True, exist_ok=True)
    evaluation.dump(table, out / "sweep.json")
    (out / "sweep.csv").write_text(evaluation.sweep_csv(table))
    (out / "sweep.txt").write_text(evaluation.sweep_text(table, f"B3 allowance sweep: {LAYER}"))
    (out / "README.md").write_text(f"# C1 B3 sweep ({LAYER})\n\nPoints: {len(rows)} of {len(ps.sweep_points())}. "
                                   "Nothing is selected, budgeted or frozen. See `sweep.txt`.\n")
    ok = len(rows) == len(ps.sweep_points()) and all(r.get("pass") for r in results_all)
    return {"pass": ok, "points": len(rows), "arms": results_all, "layer": LAYER}


def run_c2(env, rundir, seconds, linked):
    out = rundir / "calibration" / "b4-guard-check"
    rows, results_all = [], []
    for index, (policy, treatment, control) in enumerate(ps.guard_check_arms(seconds)):
        results, pair, problem = run_pair(env, treatment, control, "calibration/b4-guard-check", index, policy)
        results_all += [{k: v for k, v in r.items() if not k.startswith("_")} for r in results.values()]
        if pair is None:
            results_all.append({"id": treatment["id"], "pass": False, "pairing_problem": problem})
            continue
        jetson = results["treatment"]["_runner"].trace("jetson.jsonl")
        reasons = refusal_reasons(jetson)
        requester = results["treatment"]["summary"]["requester"]
        rows.append({"policy": policy, "layer": LAYER, "delta_pp": pair["delta_pp"], "p95_delta_ms": pair["p95_delta_ms"],
                     "p99_delta_ms": pair["p99_delta_ms"], "min_slack_ns": pair["min_slack_ns"],
                     "helper_refusals": reasons, "fallback_rate": requester["fallback_rate"],
                     "treatment_miss_rate": pair["treatment"]["miss_rate"],
                     "control_miss_rate": pair["control"]["miss_rate"]})
    table = {"layer": LAYER, "rows": rows, "noise_floor": "the B0 row (no borrowing) is the noise floor of the paired delta",
             "linked_scenarios": linked}
    out.mkdir(parents=True, exist_ok=True)
    evaluation.dump(table, out / "guard-check.json")
    lines = [f"B4 guard check: {LAYER}", ""]
    for r in rows:
        lines.append(f"{r['policy']}: miss delta {evaluation.fmt(r['delta_pp'])} pp, p95 {evaluation.fmt(r['p95_delta_ms'])} ms, "
                     f"p99 {evaluation.fmt(r['p99_delta_ms'])} ms, min slack T/C {r['min_slack_ns']['treatment']}/"
                     f"{r['min_slack_ns']['control']} ns, helper refusals {r['helper_refusals']}")
    lines.append(f"Linked evidence: {linked}")
    (out / "guard-check.txt").write_text("\n".join(lines) + "\n")
    ok = len(rows) == 2 and all(r.get("pass", True) for r in results_all)
    return {"pass": ok, "rows": len(rows), "arms": results_all, "layer": LAYER}


# Workstation driver -------------------------------------------------------------------------------------------


def make_workstation_env(rundir, short, workspace, args):
    env = Env(name=rundir.name, rundir=rundir, make_pi=LocalHost, make_jet=LocalHost, base_config=ps.FIXTURE_RUNTIME,
              revision=short, detector="fake", dataset=workspace, pi_root=workspace["root"],
              jet_root=workspace["root"], ready_timeout=60, run_timeout=180)
    env.policy_base = ps.FIXTURE_POLICY
    env.fake_device = True
    env.start_lead_ms = START_LEAD_MS
    env.arm_timeout_s = args.arm_timeout_s
    return env


def write_readme(rundir, summary, scenario_results):
    lines = [f"# Week 3 workstation run ({rundir.name})", "",
             f"Layer: **{LAYER}**. Result: **{'PASS' if summary['pass'] else 'FAIL'}**.", "",
             "All fixture values are test-only (`status: test-provisional`), not approved settings. The fake device "
             "serializes foreground and borrowed work on purpose and the detections are fake, so the C1 curve and "
             "the C2 guard check below show only that the harness and guard mechanics were exercised. They are "
             "never a tradeoff, a guard result or a held-out result.", "",
             "Not run (pending owner decisions, not passed):"]
    lines += [f"- {k}: {v}" for k, v in NOT_RUN.items()]
    lines += ["", "| Scenario | Policy | Guard | Result | Violations (Week 2 / Week 3) | Evidence |", "| --- | --- | --- | --- | --- | --- |"]
    for r in scenario_results:
        c = r["checker"]
        lines.append(f"| {r['id']} | {r['policy']} | {r['guard']} | {'pass' if r['pass'] else 'FAIL'} | "
                     f"{c['violations']} / {c['policy_violations']} | `{r['dir']}/` |")
    for key in ("c1", "c2"):
        if key in summary:
            lines.append(f"\n{key.upper()}: {'pass' if summary[key]['pass'] else 'FAIL'} (`calibration/`), labelled {LAYER}.")
    if summary.get("unit"):
        lines.append(f"\nUnit tests: {summary['unit']}; pip build check: {summary.get('pip_build')}.")
    (rundir / "README.md").write_text("\n".join(lines) + "\n")


def cmd_workstation(args):
    short = git("rev-parse", "--short", "HEAD") or "unknown"
    rundir = new_rundir(args.runs_dir, "week3-workstation", short, getattr(args, "group", None))
    workspace = build_workspace(rundir / "workspace")
    env = make_workstation_env(rundir, short, workspace, args)
    sha = write_common(rundir, env, {
        "workspace/dataset.json": workspace["sha256"],
        "policy_base.json": hashlib.sha256(json.dumps(ps.FIXTURE_POLICY, indent=1).encode()).hexdigest(),
        "src/policy_scenarios.py": sha256_file(ROOT / "src" / "policy_scenarios.py")})
    extra = {}
    if not args.skip_unit:
        extra.update(run_unit(rundir))
    scenarios = ps.build_scenarios(args.seconds)
    if args.only:
        wanted = {part.strip() for part in args.only.split(",")}
        scenarios = [s for s in scenarios if s["id"] in wanted]
    results = []
    for arm in scenarios:
        print(f"[{arm['id']}] running", flush=True)
        res = run_arm(env, arm, "scenarios")
        print(f"[{arm['id']}] {'pass' if res['pass'] else 'FAIL'} ({res['seconds']}s)", flush=True)
        results.append(res)
    clean = [{k: v for k, v in r.items() if not k.startswith("_")} for r in results]
    summary = {"run": rundir.name, "layer": LAYER, "revision": sha, "scenarios": clean, "not_run": NOT_RUN,
               "unit": extra.get("unittest"), "pip_build": extra.get("pip_build"),
               "settings_status": "test-provisional (fixture values, nothing frozen)"}
    if not args.skip_calibration:
        linked = {r["id"]: ("pass" if r["pass"] else "FAIL") for r in results if r["id"] in ("P4s", "P4d")}
        summary["c1"] = run_c1(env, rundir, args.sweep_seconds)
        summary["c2"] = run_c2(env, rundir, args.sweep_seconds, linked)
    summary["pass"] = (all(r["pass"] for r in clean) and all(summary[k]["pass"] for k in ("c1", "c2") if k in summary)
                       and all(v.get("pass", True) for v in extra.values() if isinstance(v, dict)))
    (rundir / "summary.json").write_text(json.dumps(summary, indent=1))
    (rundir / "commands.txt").write_text("\n".join(env.commands) + "\n")
    write_readme(rundir, summary, clean)
    print(f"{rundir}: {'PASS' if summary['pass'] else 'FAIL'}")
    return 0 if summary["pass"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    parser.add_argument("--group", help="group folder for the new run (default: by the run ID prefix; needs a grouped runs/)")
    commands = parser.add_subparsers(dest="command", required=True)
    ws = commands.add_parser("workstation", help="loopback scenarios, C1 sweep and C2 guard check (fake-service model)")
    ws.add_argument("--only", help="comma-separated scenario IDs")
    ws.add_argument("--skip-unit", action="store_true")
    ws.add_argument("--skip-calibration", action="store_true")
    ws.add_argument("--seconds", type=int, default=ps.DEFAULT_SECONDS, help="scenario duration")
    ws.add_argument("--sweep-seconds", type=int, default=ps.SWEEP_SECONDS, help="C1 and C2 window")
    ws.add_argument("--arm-timeout-s", type=int, default=240, help="hard timeout per arm")
    ws.set_defaults(action=cmd_workstation)
    boards = commands.add_parser("boards", help="resumable board driver (or its loopback stand-in); see policy_boards.py")
    boards.add_argument("--deployment", type=Path, help="private deployment file in its deploy directory under runs/")
    boards.add_argument("--plan", type=Path, help="private plan file in its plan directory under runs/ (arms, stages and settings)")
    boards.add_argument("--resume", type=Path, help="continue an earlier run: its run ID or directory (an old flat path is mapped and printed)")
    boards.add_argument("--budget-min", type=float, required=True, help="board time available now, in minutes")
    boards.add_argument("--stages", help="comma-separated stage IDs (default: every stage in the plan)")
    boards.add_argument("--extra-attempt", help="comma-separated arm names the owner allows one more attempt (-a2, then -a3 in a later session)")
    boards.add_argument("--dry-run", action="store_true", help="validate and print the arm list; start nothing")
    boards.set_defaults(action=lambda a: __import__("fleetmesh.policy_boards", fromlist=["x"]).cmd_boards(a))
    args = parser.parse_args(argv)
    return args.action(args)


if __name__ == "__main__":
    sys.exit(main())
