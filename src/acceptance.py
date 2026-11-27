"""Week 2 acceptance drivers: the workstation suite and the two-board suite.

    python -m fleetmesh.acceptance workstation [--detector fake|tiny] [--only F1,F2] [--skip-unit]
    python -m fleetmesh.acceptance boards --deployment runs/<private file>.json [--only B01,B07]

Both run the same scenario catalog (`acceptance_scenarios`). A scenario starts the helper, an optional fault
proxy and a requester or probe as separate processes on `Host` objects (local processes on the workstation, ssh
on the boards), stops the helper through its stop file, fetches the raw traces and runs the trace checker. Every
invocation writes a new run directory under `runs/` with the commands, revision, config, digests, raw traces
and a summary, and keeps failed attempts. The board driver is written but its ssh path has not been exercised
against hardware; `kind: "stand-in"` deployments run it on loopback for orchestration checks only.
"""

import argparse
from collections import Counter
import copy
from datetime import datetime, timezone
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
import socket
import statistics
import subprocess
import sys
import time

from .acceptance_scenarios import BASE_CONFIG, BOARD_REPEATS, CATALOG, SCENARIOS, W_ONLY
from .dedup_probe import request_uuid
from .faults import deterministic_request_id

SCALED = re.compile(r"(_ms|^ms)$")
ROOT = Path(__file__).resolve().parent.parent
OPENLY = {"PYTHONUTF8": "1"}


def scaled(value, factor, key=None):
    """Multiply every duration (keys `ms`, `*_ms`, `offsets_ms`) in a scenario by `factor` (board profiles)."""
    if factor == 1:
        return value
    if isinstance(value, dict):
        return {k: (v if k == "expect" else scaled(v, factor, k)) for k, v in value.items()}
    if isinstance(value, list):
        return [scaled(v, factor, key) for v in value]
    if isinstance(value, (int, float)) and not isinstance(value, bool) and key and SCALED.search(key):
        return round(value * factor)
    if key == "offsets_ms":
        return round(value * factor)
    return value


def wire_run_id(name, scenario_id, suffix=""):
    return hashlib.sha256(f"{name}:{scenario_id}{suffix}".encode()).hexdigest()[:32]


def resolve_plan(items, run_hex, helper_side):
    """Turn catalog fault entries into a fault-plan JSON: helper faults select by request ID, Pi faults by index."""
    faults = []
    for item in items:
        entry = {"hook": item["hook"]}
        if helper_side:
            at = item["at"]
            rid = (deterministic_request_id(run_hex, at["offer"]) if "offer" in at
                   else request_uuid(run_hex, at["probe"]).hex)
            entry["select"] = {"request_id": rid}
        else:
            entry["select"] = {"schedule_index": item["schedule_index"]}
        if item["hook"] != "fail_execution":
            entry["delay_ms"] = item["delay_ms"]
        faults.append(entry)
    return {"faults": faults}


# Hosts -------------------------------------------------------------------------------------------


class LocalHost:
    """Processes on this machine; `workdir` is the scenario directory."""

    kind = "local"

    def __init__(self, workdir):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)

    def path(self, rel):
        return str(self.workdir / rel)

    def put(self, rel, data):
        (self.workdir / rel).write_bytes(data if isinstance(data, bytes) else data.encode())

    def get(self, rel):
        target = self.workdir / rel
        return target.read_bytes() if target.exists() else None

    def popen(self, argv, out, err):
        with (self.workdir / out).open("wb") as stdout, (self.workdir / err).open("wb") as stderr:
            return subprocess.Popen(argv, stdout=stdout, stderr=stderr, env={**os.environ, **OPENLY},
                                    cwd=str(self.workdir))

    def run(self, argv, timeout=60):
        done = subprocess.run(argv, capture_output=True, timeout=timeout, cwd=str(self.workdir))
        return done.returncode, done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")


class SshHost:
    """Processes over ssh with no root. `target` is user@host; `workdir` a remote directory for this run."""

    kind = "ssh"

    def __init__(self, target, workdir, key=None, extra=()):
        self.target, self.workdir = target, workdir
        self.base = ["ssh", "-o", "BatchMode=yes", *(["-i", key] if key else []), *extra, target]

    def path(self, rel):
        return posixpath.join(self.workdir, rel)

    def _sh(self, script, data=None, timeout=60):
        return subprocess.run([*self.base, script], input=data, capture_output=True, timeout=timeout)

    def put(self, rel, data):
        target = self.path(rel)
        done = self._sh(f"mkdir -p {shlex.quote(posixpath.dirname(target))} && cat > {shlex.quote(target)}",
                        data if isinstance(data, bytes) else data.encode())
        if done.returncode:
            raise RuntimeError(f"put {target} failed: {done.stderr.decode(errors='replace')[-200:]}")

    def get(self, rel):
        done = self._sh(f"cat {shlex.quote(self.path(rel))}")
        return done.stdout if done.returncode == 0 else None

    def popen(self, argv, out, err):
        script = (f"mkdir -p {shlex.quote(self.workdir)} && cd {shlex.quote(self.workdir)} && "
                  f"PYTHONUTF8=1 exec {shlex.join(argv)} > {shlex.quote(out)} 2> {shlex.quote(err)}")
        return subprocess.Popen([*self.base, script])

    def run(self, argv, timeout=60):
        done = self._sh(f"cd {shlex.quote(self.workdir)} 2>/dev/null; {shlex.join(argv)}", timeout=timeout)
        return done.returncode, done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")


# Environment -------------------------------------------------------------------------------------


class Env:
    """Everything a scenario run needs: hosts, interpreters, profile, dataset, ports and the command log."""

    def __init__(self, *, name, rundir, make_pi, make_jet, base_config, revision, detector, python_pi=None,
                 python_jet=None, scale=1.0, bind="127.0.0.1", pi_ip="127.0.0.1", target_ip="127.0.0.1",
                 ports=None, dataset, pi_root, jet_root, manifest_sha=None, ready_timeout=60, run_timeout=180):
        self.name, self.rundir, self.make_pi, self.make_jet = name, Path(rundir), make_pi, make_jet
        self.base_config, self.revision, self.detector, self.scale = base_config, revision, detector, scale
        self.python_pi, self.python_jet = python_pi or sys.executable, python_jet or sys.executable
        self.bind, self.pi_ip, self.target_ip = bind, pi_ip, target_ip
        self.ports, self.dataset, self.pi_root, self.jet_root = ports, dataset, pi_root, jet_root
        self.manifest_sha, self.ready_timeout, self.run_timeout = manifest_sha, ready_timeout, run_timeout
        self.commands = []

    def port(self, which):
        if self.ports:
            return self.ports[which]
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def log(self, host_name, argv):
        self.commands.append(f"[{host_name}] {shlex.join(str(a) for a in argv)}")


def build_workspace(directory):
    """A tiny pinned dataset (three noisy 40x40 JPEGs and one 200x200 over-pixel JPEG) for loopback runs."""
    import random

    from PIL import Image

    root = Path(directory)
    (root / "val2017").mkdir(parents=True, exist_ok=True)
    (root / "annotations").mkdir(exist_ok=True)
    images, files = [], []
    for n in range(1, 5):
        rng = random.Random(n)
        image = Image.new("RGB", (40, 40) if n < 4 else (200, 200), (n * 40, n * 20, n * 10))
        if n < 4:
            image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(1600)])
        buffer = BytesIO()
        image.save(buffer, "JPEG", quality=95)
        data = buffer.getvalue()
        (root / "val2017" / f"{n}.jpg").write_bytes(data)
        images.append({"id": n, "file_name": f"{n}.jpg"})
        files.append({"id": n, "path": f"val2017/{n}.jpg", "sha256": hashlib.sha256(data).hexdigest()})
    annotation = json.dumps({"images": images}).encode()
    (root / "annotations" / "a.json").write_bytes(annotation)
    manifest = json.dumps({"annotation": {"path": "annotations/a.json",
                                          "sha256": hashlib.sha256(annotation).hexdigest()},
                           "image_base_url": "", "images": files}).encode()
    (root / "dataset.json").write_bytes(manifest)
    return {"root": str(root), "manifest": str(root / "dataset.json"), "sha256": hashlib.sha256(manifest).hexdigest(),
            "observations": [{"id": f["id"], "sha256": f["sha256"]} for f in files]}


def schedule_bytes(env, offsets_ms):
    obs = [o for o in env.dataset["observations"] if o["id"] <= 3] or env.dataset["observations"]
    jobs = [{"index": i, "offset_ns": off * 1_000_000, "observation_id": obs[i % len(obs)]["id"],
             "jpeg_sha256": obs[i % len(obs)]["sha256"]} for i, off in enumerate(offsets_ms)]
    return json.dumps({"version": 1, "dataset_sha256": env.dataset["sha256"], "seed": 0, "regime": "steady",
                       "period_ms": 1, "jitter_ms": 0, "jobs": jobs}, indent=1).encode()


# Scenario execution ------------------------------------------------------------------------------


class Scenario:
    """One scenario attempt: files to stage, commands to run, and the processes started."""

    def __init__(self, sc, env, suffix="", run_hex=None):
        self.sc, self.env = scaled(sc, env.scale), env
        self.id = sc["id"] + suffix
        self.sdir = env.rundir / "scenarios" / self.id
        self.run_hex = run_hex or wire_run_id(env.name, self.id)
        self.pi, self.jet = env.make_pi(self.sdir), env.make_jet(self.sdir)
        self.helper_port, self.proxy_port = env.port("helper"), env.port("proxy")
        self.procs, self.rcs = {}, {}
        config = copy.deepcopy(env.base_config)
        for section in ("requester", "helper"):
            config[section].update(self.sc.get(section, {}))
        self.config_bytes = json.dumps(config, indent=1).encode()
        self.max_jpeg = config["shared"]["max_jpeg_bytes"]
        fake = env.detector == "fake"
        self.faulty = fake or bool(self.sc.get("helper_faults") or self.sc.get("pi_faults") or self.sc.get("proxy"))
        self.transport = "fault-proxy" if self.sc.get("proxy") else "loopback" if env.bind.startswith("127.") else "direct"

    # commands
    def helper_argv(self, run_hex=None, plan=True):
        e, sc = self.env, self.sc
        argv = [e.python_jet, "-m", "fleetmesh", "--root", e.jet_root, "helper", "--site", "workstation"
                if e.python_jet == sys.executable else "jetson", "--revision", e.revision,
                "--config", self.jet.path("config.json"), "--run-id", run_hex or self.run_hex,
                "--closed-runs-file", self.jet.path("closed-runs.txt"), "--bind", e.bind, "--pi-ip", e.pi_ip,
                "--port", str(self.helper_port), "--detector", e.detector, "--transport-path", self.transport,
                "--stop-file", self.jet.path("stop-helper"), "--drain-timeout-ms", "15000"]
        if self.faulty:
            argv.append("--allow-fault-injection")
        if e.detector == "fake" and sc.get("service_ms"):
            argv += ["--fake-service-ms", str(sc["service_ms"])]
        if plan and sc.get("helper_faults"):
            argv += ["--fault-plan", self.jet.path("helper-plan.json")]
        return argv

    def proxy_argv(self):
        e = self.env
        return [e.python_pi, "-m", "fleetmesh.fault_proxy", "--listen-port", str(self.proxy_port), "--upstream-host",
                e.target_ip, "--upstream-port", str(self.helper_port), "--source", e.pi_ip, "--script",
                self.pi.path("proxy-script.json"), "--run-id", self.run_hex, "--ready-file",
                self.pi.path("proxy-ready"), "--stop-file", self.pi.path("stop-proxy"), "--allow-fault-injection"]

    def client_argv(self, run_hex=None, probe_steps=False):
        e, sc = self.env, self.sc
        port = self.proxy_port if sc.get("proxy") else self.helper_port
        site = "workstation" if e.python_pi == sys.executable else "pi"
        if sc["kind"] in ("probe", "restart") or probe_steps:
            argv = [e.python_pi, "-m", "fleetmesh.dedup_probe", "--root", e.pi_root, "--dataset", e.dataset["manifest"],
                    "--script", self.pi.path("probe-steps.json"), "--run-id", run_hex or self.run_hex,
                    "--revision", e.revision, "--target-ip", e.target_ip, "--port", str(port),
                    "--max-jpeg-bytes", str(self.max_jpeg), "--transport-path", self.transport,
                    "--allow-fault-injection"]
            if e.manifest_sha:
                argv += ["--manifest-sha256", e.manifest_sha]
            return argv
        argv = [e.python_pi, "-m", "fleetmesh", "--root", e.pi_root, "requester", "--site", site,
                "--revision", e.revision, "--config", self.pi.path("config.json"), "--mode", sc["mode"],
                "--dataset", e.dataset["manifest"], "--schedule", self.pi.path("schedule.json"),
                "--run-id", run_hex or self.run_hex, "--target-ip", e.target_ip, "--port", str(port),
                "--detector", e.detector, "--transport-path", self.transport, "--start-delay-ms",
                str(sc.get("start_delay_ms", 400)), "--drain-timeout-ms", "30000"]
        if self.faulty:
            argv.append("--allow-fault-injection")
        if e.detector == "fake" and sc.get("local_service_ms"):
            argv += ["--fake-service-ms", str(sc["local_service_ms"])]
        if sc.get("pi_faults"):
            argv += ["--fault-plan", self.pi.path("pi-plan.json")]
        return argv

    # staging and processes
    def stage(self):
        sc = self.sc
        for host in (self.pi, self.jet):
            host.put("config.json", self.config_bytes)
        if sc.get("helper_faults"):
            self.jet.put("helper-plan.json", json.dumps(resolve_plan(sc["helper_faults"], self.run_hex, True)))
        if sc.get("pi_faults"):
            self.pi.put("pi-plan.json", json.dumps(resolve_plan(sc["pi_faults"], self.run_hex, False)))
        if sc.get("proxy"):
            self.pi.put("proxy-script.json", json.dumps(sc["proxy"]))
        if sc["kind"] == "requester":
            self.pi.put("schedule.json", schedule_bytes(self.env, sc["offsets_ms"]))
        if sc["kind"] in ("probe", "restart"):
            steps = sc.get("steps") or [{"label": "a1", "request": "r1", "attempt": 1, "at_ms": 0,
                                         "timeout_ms": 1000, "observation": 1}]
            self.pi.put("probe-steps.json", json.dumps({"steps": steps}))
        (self.sdir / "config.json").write_bytes(self.config_bytes)
        (self.sdir / "expect.json").write_text(json.dumps(sc.get("expect", {}), indent=1))

    def spawn(self, name, host, argv, out, err):
        self.env.log("pi" if host is self.pi else "jetson", argv)
        self.procs[name] = host.popen(argv, out, err)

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

    def start_helper(self, jetson_out="jetson.jsonl", **kw):
        self.spawn("helper", self.jet, self.helper_argv(**kw), jetson_out, jetson_out.replace(".jsonl", ".err"))
        self.wait_for(self.jet, jetson_out, b'"run_start"', "helper")

    def stop_helper(self):
        self.jet.put("stop-helper", b"stop")
        self.rcs["helper"] = self.procs["helper"].wait(timeout=60)
        if self.jet.kind == "local":
            (self.sdir / "stop-helper").unlink(missing_ok=True)
        else:
            self.jet.run(["rm", "-f", self.jet.path("stop-helper")])

    def run_client(self, out="pi.jsonl", **kw):
        self.spawn("client", self.pi, self.client_argv(**kw), out, out.replace(".jsonl", ".err"))
        self.rcs["client"] = self.procs["client"].wait(timeout=self.env.run_timeout)

    def fetch(self, host, rel):
        data = host.get(rel)
        if data is not None and host.kind != "local":
            (self.sdir / rel).write_bytes(data)

    def run_standard(self):
        self.start_helper()
        if self.sc.get("proxy"):
            self.spawn("proxy", self.pi, self.proxy_argv(), "proxy.jsonl", "proxy.err")
            self.wait_for(self.pi, "proxy-ready", None, "proxy")
        try:
            self.run_client()
        finally:
            if self.sc.get("proxy"):
                self.pi.put("stop-proxy", b"stop")
                self.rcs["proxy"] = self.procs["proxy"].wait(timeout=30)
            self.stop_helper()
        for host, names in ((self.pi, ("pi.jsonl", "pi.err", "proxy.jsonl", "proxy.err")),
                            (self.jet, ("jetson.jsonl", "jetson.err"))):
            for rel in names:
                self.fetch(host, rel)

    def check(self, jetson="jetson.jsonl", pi="pi.jsonl", out="check.json"):
        argv = [sys.executable, "-m", "fleetmesh.trace_check", "--pi", str(self.sdir / pi), "--jetson",
                str(self.sdir / jetson), "--expect", str(self.sdir / "expect.json"), "--out", str(self.sdir / out)]
        if self.sc.get("proxy"):
            argv += ["--proxy", str(self.sdir / "proxy.jsonl")]
        self.env.log("workstation", argv)
        done = subprocess.run(argv, capture_output=True, text=True, env={**os.environ, **OPENLY})
        (self.sdir / out.replace(".json", ".txt")).write_text(done.stdout + done.stderr)
        return done.returncode == 0


def run_restart(scn):
    """F18: the helper runs, a restart with the same run ID is refused, and the old run gets RUN_NOT_ACTIVE."""
    scn.run_standard()
    ok = scn.check()
    old_run, new_run = scn.run_hex, wire_run_id(scn.env.name, scn.id, "-restart")
    scn.spawn("restart", scn.jet, scn.helper_argv(old_run, plan=False), "restart-same.jsonl", "restart-same.err")
    scn.rcs["restart-same"] = scn.procs["restart"].wait(timeout=60)
    scn.start_helper(jetson_out="jetson-new.jsonl", run_hex=new_run, plan=False)
    try:
        scn.run_client(out="pi-oldrun.jsonl", run_hex=old_run, probe_steps=True)
    finally:
        scn.stop_helper()
    for host, rel in ((scn.pi, "pi-oldrun.jsonl"), (scn.jet, "jetson-new.jsonl"), (scn.jet, "restart-same.err")):
        scn.fetch(host, rel)
    rows = [json.loads(line) for line in (scn.sdir / "pi-oldrun.jsonl").read_text().splitlines() if line]
    ends = [r for r in rows if r["event_type"] == "rpc_end"]
    refused = scn.rcs["restart-same"] != 0
    old_run_refused = len(ends) == 1 and ends[0].get("failure_reason") == "RUN_NOT_ACTIVE"
    (scn.sdir / "restart.json").write_text(json.dumps({
        "same_run_restart_returncode": scn.rcs["restart-same"], "same_run_restart_refused": refused,
        "old_run_after_new_helper": [r.get("failure_reason") for r in ends], "old_run_refused": old_run_refused,
        "new_run": new_run}, indent=1))
    return ok and refused and old_run_refused


def run_scenario(sc, env, suffix=""):
    """Run one scenario attempt; always returns a result dict (failures keep their directory)."""
    started = time.monotonic()
    scn = Scenario(sc, env, suffix)
    result = {"id": scn.id, "scenario": sc["id"], "covers": sc["covers"], "spec": sc["spec"], "board": sc.get("board"),
              "wire_run_id": scn.run_hex, "dir": str(scn.sdir.relative_to(env.rundir))}
    try:
        scn.stage()
        passed = run_restart(scn) if sc["kind"] == "restart" else (scn.run_standard() or scn.check())
        if sc["kind"] != "restart":
            passed = passed and all(rc == 0 for rc in scn.rcs.values())
        else:
            passed = passed and scn.rcs.get("client") == 0 and scn.rcs.get("helper") == 0
        result["pass"] = bool(passed)
    except Exception as exc:       # keep the attempt and keep going
        result.update({"pass": False, "error": f"{type(exc).__name__}: {exc}"})
    finally:
        for proc in scn.procs.values():
            if proc.poll() is None:
                proc.kill()
    result["returncodes"] = scn.rcs
    check = scn.sdir / "check.json"
    if check.exists():
        data = json.loads(check.read_text())
        result["checker"] = {"pass": data["pass"], "violations": len(data["violations"]),
                             "unobserved_send": data["counts"].get("unobserved_send", 0),
                             "failed_expectations": [e for e in data["expectations"] if not e["ok"]]}
    result["seconds"] = round(time.monotonic() - started, 1)
    return result


# Run directories ---------------------------------------------------------------------------------


def git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True, cwd=str(ROOT))
    return done.stdout.strip()


def revision_info():
    sha = git("rev-parse", "HEAD")
    dirty = git("status", "--short", "--", "src", "tests", "configs", "docs", "pyproject.toml", "setup.py")
    return sha, dirty


def versions():
    import importlib.metadata as md

    def find(name):
        try:
            return md.version(name)
        except md.PackageNotFoundError:
            return None

    return {name: find(name) for name in ("grpcio", "grpcio-tools", "protobuf", "numpy", "onnxruntime", "pillow")} | {
        "python": sys.version.split()[0]}


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def new_rundir(runs_dir, prefix, short):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    rundir = Path(runs_dir) / f"{prefix}-{short}-{stamp}"
    rundir.mkdir(parents=True)          # a new directory for every attempt; never reused
    return rundir


def write_common(rundir, env, extra_digests=None):
    sha, dirty = revision_info()
    (rundir / "revision.txt").write_text(
        f"revision {sha}\nbranch {git('rev-parse', '--abbrev-ref', 'HEAD')}\n"
        f"worktree {'dirty' if dirty else 'clean'} (src, tests, configs, docs)\n{dirty}\n"
        f"versions {json.dumps(versions(), sort_keys=True)}\n")
    digests = {"src/inference.proto": sha256_file(ROOT / "src" / "inference.proto"),
               "src/acceptance_scenarios.py": sha256_file(ROOT / "src" / "acceptance_scenarios.py"),
               "base_config.json": hashlib.sha256(json.dumps(env.base_config, indent=1).encode()).hexdigest()}
    for path in sorted((ROOT / "src").glob("*.py")):
        digests[f"src/{path.name}"] = sha256_file(path)
    digests.update(extra_digests or {})
    (rundir / "digests.txt").write_text("".join(f"{v}  {k}\n" for k, v in sorted(digests.items())))
    return sha


def run_unit(rundir):
    """The pip build check and the unit tests; returns a summary dict."""
    unit = rundir / "unit"
    unit.mkdir()
    out = {}
    wheel = unit / "wheel"
    build = subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps", "--no-build-isolation",
                            "-w", str(wheel)], capture_output=True, text=True, cwd=str(ROOT))
    (unit / "pip-build.txt").write_text(build.stdout + build.stderr)
    names = []
    if build.returncode == 0:
        import zipfile
        with zipfile.ZipFile(next(wheel.glob("*.whl"))) as archive:
            names = archive.namelist()
    out["pip_build"] = {"pass": build.returncode == 0 and any(n.endswith("inference_pb2.py") for n in names)
                        and any(n.endswith("inference_pb2_grpc.py") for n in names), "returncode": build.returncode}
    test = subprocess.run([sys.executable, "-m", "unittest", "discover", "tests", "-v"], capture_output=True, text=True,
                          cwd=str(ROOT), env={**os.environ, **OPENLY})
    (unit / "unittest.txt").write_text(test.stdout + test.stderr)
    ran = re.search(r"Ran (\d+) tests?", test.stderr)
    out["unittest"] = {"pass": test.returncode == 0, "tests": int(ran.group(1)) if ran else None,
                       "returncode": test.returncode}
    return out


def readme(rundir, title, summary, extra=()):
    lines = [f"# {title}", "", f"Run directory: `{rundir.name}`. Revision: see `revision.txt`. Commands: `commands.txt`. "
             "Digests: `digests.txt`. Summary: `summary.json`.", "",
             "All profile values are test-only (`status: test-provisional`), not approved settings. "
             f"Result: **{'PASS' if summary['pass'] else 'FAIL'}**.", ""]
    lines += list(extra)
    lines += ["", "| Scenario | Matrix rows | Spec rows | Board | Result | Checker | Evidence |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in summary["scenarios"]:
        chk = r.get("checker")
        lines.append(f"| {r['id']} | {'; '.join(r['covers'])} | {', '.join(r['spec'])} | {r.get('board') or ''} | "
                     f"{'pass' if r['pass'] else 'FAIL'} | "
                     f"{'-' if not chk else str(chk['violations']) + ' violations, ' + str(chk['unobserved_send']) + ' unobserved_send'} "
                     f"| `{r['dir']}/` |")
    if summary.get("w_only"):
        lines += ["", "Layer W only (no loopback run), evidence is the unit test:"]
        lines += [f"- {k}: `{v}`" for k, v in summary["w_only"].items()]
    return "\n".join(lines) + "\n"


def finish(rundir, env, prefix_title, results, extra_summary, extra_readme=()):
    passed = all(r["pass"] for r in results) and all(v.get("pass", True) for v in extra_summary.values()
                                                     if isinstance(v, dict))
    summary = {"run": rundir.name, "pass": passed, "scenarios": results, **extra_summary,
               "counts": dict(Counter("pass" if r["pass"] else "fail" for r in results))}
    (rundir / "summary.json").write_text(json.dumps(summary, indent=1))
    (rundir / "commands.txt").write_text("\n".join(env.commands) + "\n")
    (rundir / "README.md").write_text(readme(rundir, prefix_title, summary, extra_readme))
    return summary


# Workstation driver ------------------------------------------------------------------------------


def only_filter(items, only, key):
    if not only:
        return items
    wanted = {part.strip() for part in only.split(",")}
    return [item for item in items if item[key] in wanted]


def cmd_workstation(args):
    short = git("rev-parse", "--short", "HEAD") or "unknown"
    rundir = new_rundir(args.runs_dir, "week2-workstation", short)
    workspace = build_workspace(rundir / "workspace")
    root = str(Path(args.root).resolve())
    env = Env(name=rundir.name, rundir=rundir, make_pi=LocalHost, make_jet=LocalHost, base_config=BASE_CONFIG,
              revision=short, detector=args.detector, dataset=workspace, pi_root=workspace["root"]
              if args.detector == "fake" else root, jet_root=workspace["root"] if args.detector == "fake" else root)
    if args.detector == "tiny":
        from .artifacts import model_paths
        env.manifest_sha = model_paths("tiny", root)[1].hex()
    sha = write_common(rundir, env, {"workspace/dataset.json": workspace["sha256"]})
    extra = {}
    if not args.skip_unit:
        extra.update(run_unit(rundir))
    results = []
    for sc in only_filter(SCENARIOS, args.only, "id"):
        print(f"[{sc['id']}] running", flush=True)
        results.append(run_scenario(sc, env))
        print(f"[{sc['id']}] {'pass' if results[-1]['pass'] else 'FAIL'} ({results[-1]['seconds']}s)", flush=True)
    extra["w_only"] = W_ONLY
    extra["layer"] = "workstation (L loopback, fake detector)" if args.detector == "fake" else "workstation (tiny detector)"
    extra["revision"] = sha
    summary = finish(rundir, env, f"Week 2 workstation acceptance run ({short})", results, extra,
                     [f"Layer: workstation loopback, detector `{args.detector}`. Revision `{sha}`. "
                      "Schedules use seed 0 (fixed, in each `schedule.json`); wire run IDs derive from the run name.",
                      f"Unit tests: {extra.get('unittest')}; pip build check: {extra.get('pip_build')}.",
                      "Layer W exact-boundary evidence is in `unit/unittest.txt`. The S0 findings are in "
                      "`runs/week2-s0-20261126T233726Z/`."])
    print(f"{rundir}: {'PASS' if summary['pass'] else 'FAIL'}")
    return 0 if summary["pass"] else 1


# Board driver ------------------------------------------------------------------------------------


def evaluate_preflight(facts, deployment):
    """Pure check of collected preflight facts; returns a list of failure strings (empty means go)."""
    problems, want = [], deployment
    for node in ("pi", "jetson"):
        if facts.get(f"{node}_revision") != want["revision"]:
            problems.append(f"{node}: revision {facts.get(f'{node}_revision')} != {want['revision']}")
    if facts.get("pi_proto_sha256") != facts.get("jetson_proto_sha256") or not facts.get("pi_proto_sha256"):
        problems.append("proto_sha256 differs between the boards")
    for name in ("grpcio", "grpcio-tools", "protobuf"):
        if want.get("pins", {}).get(name) and not (
                facts.get(f"pi_{name}") == facts.get(f"jetson_{name}") == want["pins"][name]):
            problems.append(f"{name} differs from the approved pin")
    providers = facts.get("session_providers") or []
    if not providers or providers[0] != "CUDAExecutionProvider":
        problems.append(f"Jetson session providers {providers} do not start with CUDAExecutionProvider")
    if want.get("power_mode") not in (facts.get("power_mode") or ""):
        problems.append(f"power mode {facts.get('power_mode')!r} is not the approved {want.get('power_mode')!r}")
    if str(want["port"]) not in (facts.get("firewall_readback") or ""):
        problems.append("firewall readback does not show the helper port")
    p99 = facts.get("reconnect_p99_ms")
    if p99 is None or p99 > want["connect_allowance_ms"]:
        problems.append(f"run-channel reconnect p99 {p99} ms exceeds CONNECT_ALLOWANCE_MS "
                        f"{want['connect_allowance_ms']}: stop and return to the owner")
    return problems


def cmd_reconnect_probe(args):
    import grpc

    from .rpc import open_channel
    times = []
    for _ in range(args.n):
        start = time.monotonic()
        channel = open_channel(args.target_ip, args.port, 1000, args.backoff_ms)
        try:
            grpc.channel_ready_future(channel).result(timeout=5)
            times.append((time.monotonic() - start) * 1000)
        finally:
            channel.close()
    times.sort()
    print(json.dumps({"n": len(times), "p50_ms": statistics.median(times) if times else None,
                      "p99_ms": times[min(len(times) - 1, int(0.99 * len(times)))] if times else None}))
    return 0 if len(times) == args.n else 1


def load_deployment(path, runs_dir):
    path = Path(path).resolve()
    if Path(runs_dir).resolve() not in path.parents:
        raise ValueError("the deployment file must live under runs/ (board access details stay private)")
    deployment = json.loads(path.read_text())
    needed = {"kind", "revision", "port", "connect_allowance_ms", "config", "scale", "dataset"}
    if needed - set(deployment):
        raise ValueError(f"deployment lacks {sorted(needed - set(deployment))}")
    return deployment


def collect_facts(env, deployment, rundir):
    """Run the preflight probes over the hosts. A stand-in deployment records only what loopback can know."""
    facts = {}
    sha, _ = revision_info()
    if deployment["kind"] == "stand-in":
        facts.update(pi_revision=deployment["revision"], jetson_revision=deployment["revision"],
                     pi_proto_sha256=sha256_file(ROOT / "src" / "inference.proto"), stand_in=True)
        facts["jetson_proto_sha256"] = facts["pi_proto_sha256"]
        return facts
    pi, jet = env.make_pi(rundir / "preflight"), env.make_jet(rundir / "preflight")
    snippet = ("import hashlib,importlib.metadata as m,pathlib,fleetmesh,json;"
               "p=pathlib.Path(fleetmesh.__file__).with_name('inference.proto');"
               "print(json.dumps({'proto':hashlib.sha256(p.read_bytes()).hexdigest(),"
               "'grpcio':m.version('grpcio'),'grpcio-tools':m.version('grpcio-tools'),'protobuf':m.version('protobuf')}))")
    for node, host, python in (("pi", pi, env.python_pi), ("jetson", jet, env.python_jet)):
        rc, out, _ = host.run(["git", "-C", deployment[node]["repo"], "rev-parse", "HEAD"])
        facts[f"{node}_revision"] = out.strip() if rc == 0 else None
        rc, out, _ = host.run([python, "-c", snippet])
        if rc == 0:
            data = json.loads(out)
            facts[f"{node}_proto_sha256"] = data.pop("proto")
            facts.update({f"{node}_{k}": v for k, v in data.items()})
    _, out, _ = jet.run(deployment["power_query"].split())
    facts["power_mode"] = out.strip()
    _, out, _ = jet.run(deployment["firewall_readback"].split())
    facts["firewall_readback"] = out
    _, out, _ = pi.run(["ip", "-br", "addr"])
    facts["link_profile"] = out
    return facts


def cmd_boards(args):
    deployment = load_deployment(args.deployment, args.runs_dir)
    stand_in = deployment["kind"] == "stand-in"
    short = deployment["revision"][:7]
    rundir = new_rundir(args.runs_dir, "week2-standin" if stand_in else "week2-direct", short)
    detector = "fake" if stand_in else "tiny"
    if stand_in:
        workspace = build_workspace(rundir / "workspace")
        make_pi = make_jet = LocalHost
        kw = dict(pi_root=workspace["root"], jet_root=workspace["root"], dataset=workspace,
                  base_config=BASE_CONFIG, python_pi=sys.executable, python_jet=sys.executable)
    else:
        def maker(node):
            cfg = deployment[node]
            return lambda sdir: SshHost(cfg["target"], posixpath.join(cfg["workdir"], rundir.name, sdir.name),
                                        cfg.get("key"))
        make_pi, make_jet = maker("pi"), maker("jetson")
        kw = dict(pi_root=deployment["pi"]["root"], jet_root=deployment["jetson"]["root"],
                  dataset=deployment["dataset"], base_config=json.loads(Path(deployment["config"]).read_text()),
                  python_pi=deployment["pi"]["python"], python_jet=deployment["jetson"]["python"],
                  manifest_sha=deployment.get("manifest_sha256"))
    env = Env(name=rundir.name, rundir=rundir, make_pi=make_pi, make_jet=make_jet, revision=deployment["revision"],
              detector=detector, scale=deployment["scale"], ports={"helper": deployment["port"],
                                                                    "proxy": deployment.get("proxy_port", deployment["port"] + 1)}
              if not stand_in else None, bind=deployment.get("bind", "127.0.0.1"),
              pi_ip=deployment.get("pi_ip", "127.0.0.1"), target_ip=deployment.get("target_ip", "127.0.0.1"),
              ready_timeout=deployment.get("ready_timeout_s", 600), run_timeout=deployment.get("run_timeout_s", 600), **kw)
    write_common(rundir, env)
    facts = collect_facts(env, deployment, rundir)
    problems = [] if stand_in else evaluate_preflight(facts, deployment)
    (rundir / "preflight.json").write_text(json.dumps({"facts": facts, "problems": problems}, indent=1))
    if problems:
        extra = {"preflight": {"pass": False, "problems": problems}}
        finish(rundir, env, "Week 2 board run stopped at preflight", [], extra)
        print("preflight failed:\n  " + "\n  ".join(problems))
        return 3
    want = {part.strip() for part in args.only.split(",")} if args.only else None
    repeats = {**BOARD_REPEATS, **deployment.get("repeats", {})}
    results = []
    for sc in SCENARIOS:
        if want and sc["board"] not in want:
            continue
        for n in range(1, repeats[sc["board"]] + 1):
            suffix = f"-{sc['board']}-r{n}"
            print(f"[{sc['id']}{suffix}] running", flush=True)
            results.append(run_scenario(sc, env, suffix))
    summary = finish(rundir, env, f"Week 2 {'stand-in' if stand_in else 'board'} run ({short})", results,
                     {"preflight": {"pass": True, "stand_in": stand_in}, "repeats": repeats,
                      "layer": "loopback stand-in (orchestration only)" if stand_in else "boards"})
    print(f"{rundir}: {'PASS' if summary['pass'] else 'FAIL'}")
    return 0 if summary["pass"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    commands = parser.add_subparsers(dest="command", required=True)
    ws = commands.add_parser("workstation", help="unit tests plus every loopback scenario and the checker")
    ws.add_argument("--detector", choices=("fake", "tiny"), default="fake")
    ws.add_argument("--root", type=Path, default=Path("artifacts"), help="model and dataset root for --detector tiny")
    ws.add_argument("--only", help="comma-separated scenario IDs")
    ws.add_argument("--skip-unit", action="store_true")
    ws.set_defaults(action=cmd_workstation)
    boards = commands.add_parser("boards", help="two-board suite over ssh (deployment file under runs/)")
    boards.add_argument("--deployment", type=Path, required=True)
    boards.add_argument("--only", help="comma-separated board IDs, e.g. B01,B07")
    boards.set_defaults(action=cmd_boards)
    probe = commands.add_parser("reconnect-probe", help="run-channel reconnect timing (board preflight, runs on the Pi)")
    probe.add_argument("--target-ip", required=True)
    probe.add_argument("--port", type=int, required=True)
    probe.add_argument("--n", type=int, default=20)
    probe.add_argument("--backoff-ms", type=int, default=20)
    probe.set_defaults(action=cmd_reconnect_probe)
    args = parser.parse_args(argv)
    return args.action(args)


if __name__ == "__main__":
    sys.exit(main())
