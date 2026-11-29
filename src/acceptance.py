"""Week 2 acceptance drivers: the workstation suite and the two-board suite.

    python -m fleetmesh.acceptance workstation [--detector fake|tiny] [--only F1,F2] [--skip-unit]
    python -m fleetmesh.acceptance boards --deployment runs/<group>/<item>-deploy-<rev>-<UTC>/deployment.json [--core | --full | --only B01,F21]
    python -m fleetmesh.acceptance reconnect-probe|overshoot-probe ...      (board preflight probes, run on the Pi)

Both run the same scenario catalog (`acceptance_scenarios`). A scenario starts the helper, an optional fault
proxy and a requester or probe as separate processes on `Host` objects (local processes on the workstation, ssh
on the boards), stops the helper through its stop file, fetches the raw traces and runs the trace checker. Every
invocation writes a new run directory in its group under `runs/` (`runtime/workstation/`, `runtime/boards/`,
`runtime/standin/`; see `run_layout`) with the commands, revision, config, digests, raw traces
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
import math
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

from . import run_layout
from .acceptance_scenarios import BASE_CONFIG, BOARD_REPEATS, CATALOG, CORE_IDS, SCENARIOS, W_ONLY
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


def request_ids(sc, run_hex):
    """Wire request IDs (hex) the helper will see for a scenario: offers by index, probe steps by name."""
    if sc["kind"] == "requester":
        return [deterministic_request_id(run_hex, i) for i in range(len(sc["offsets_ms"]))]
    names = list(dict.fromkeys(step["request"] for step in sc.get("steps", [])))
    return [request_uuid(run_hex, name).hex for name in names]


def derive_late_send(sc, deadline_ms, measured_ms):
    """F21: return `sc` with `before_send_delay` derived so the late send lands between two boundaries.

    The proxy holds the request `d` ms, so the helper sees it `d` after the Pi's send, with service `s` (the larger
    of the target `service_ms` and the measured service) and then `before_send_delay` `b`. The send lands at
    `d + s + b` after the offer. It must be at least `margin` after the Pi deadline `D` (so the Pi has already given
    up: an unobserved send) and at least `margin` before the helper waiter deadline `w = d + D`. The centre is
    `b = D - d/2 - s`, which leaves d/2 on each side; the setup raises when that is below the margin, so a wrong
    premise fails loudly instead of passing for another reason."""
    margin, d = sc["late_send"]["margin_ms"], sc["proxy"]["default"]["ms"]
    service = max(sc.get("service_ms") or 0, measured_ms or 0)
    before = round(deadline_ms - d / 2 - service)
    send = d + service + before
    problems = []
    if before < 0:
        problems.append(f"before_send_delay {before} ms is negative")
    if send - deadline_ms < margin:
        problems.append(f"the send lands {send - deadline_ms} ms after the Pi deadline, below the {margin} ms margin")
    if d + deadline_ms - send < margin:
        problems.append(f"the send lands {d + deadline_ms - send} ms before the helper waiter deadline, below the "
                        f"{margin} ms margin")
    if problems:
        raise ValueError(f"F21 timing premise fails (D={deadline_ms}, d={d}, service={service}): " + "; ".join(problems))
    out = copy.deepcopy(sc)
    for fault in out["helper_faults"]:
        if fault["hook"] == "before_send_delay":
            fault["delay_ms"] = before
    out["late_send"] = {**sc["late_send"], "before_send_delay_ms": before, "send_after_deadline_ms": send - deadline_ms,
                        "send_before_w_ms": d + deadline_ms - send, "service_ms_used": service}
    return out


def pad_service(plan, sc, run_hex, pad_ms):
    """Add `pad_ms` of after_inference_delay to every request of the scenario (merged with existing stretches).

    The catalog's timing premises assume the fake detector's `service_ms`. A real detector ignores it, so on boards
    the helper's measured service is topped up to `service_ms` with the fault hook instead."""
    faults = [dict(item) for item in plan["faults"]]
    for rid in request_ids(sc, run_hex):
        existing = next((f for f in faults if f["hook"] == "after_inference_delay" and f["select"] == {"request_id": rid}), None)
        if existing:
            existing["delay_ms"] += pad_ms
        else:
            faults.append({"hook": "after_inference_delay", "select": {"request_id": rid}, "delay_ms": pad_ms})
    return {"faults": faults}


def make_overpixel_jpeg(max_pixels):
    """A solid-color JPEG whose header exceeds `max_pixels` (the F19 over-pixel input; not part of the dataset)."""
    from PIL import Image

    side = math.isqrt(max_pixels) + 8
    buffer = BytesIO()
    Image.new("RGB", (side, side), (90, 140, 60)).save(buffer, "JPEG", quality=50)
    return buffer.getvalue()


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

    def kill(self, proc, out):
        if proc.poll() is None:
            proc.kill()


class SshHost:
    """Processes over ssh with no root. `target` is user@host; `workdir` a remote directory for this run."""

    kind = "ssh"

    def __init__(self, target, workdir, key=None, extra=()):
        self.target, self.workdir = target, workdir
        self.base = ["ssh", "-o", "BatchMode=yes", *(["-i", key] if key else []), *extra, target]

    def path(self, rel):
        return posixpath.join(self.workdir, rel)

    def _sh(self, script, data=None, timeout=60):
        extra = {"stdin": subprocess.DEVNULL} if data is None else {}      # never read the driver's own stdin
        return subprocess.run([*self.base, script], input=data, capture_output=True, timeout=timeout, **extra)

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
        # the remote shell records its PID, then execs the command, so the PID file names the real process
        script = (f"mkdir -p {shlex.quote(self.workdir)} && cd {shlex.quote(self.workdir)} && "
                  f"echo $$ > {shlex.quote(out + '.pid')} && "
                  f"PYTHONUTF8=1 exec {shlex.join(argv)} > {shlex.quote(out)} 2> {shlex.quote(err)}")
        return subprocess.Popen([*self.base, script])

    def kill_script(self, out):
        pid = shlex.quote(self.path(out + ".pid"))
        return (f"p=$(cat {pid} 2>/dev/null); if [ -n \"$p\" ]; then kill -TERM -- -$p 2>/dev/null; "
                f"kill -TERM $p 2>/dev/null; sleep 1; kill -KILL -- -$p 2>/dev/null; kill -KILL $p 2>/dev/null; fi; true")

    def kill(self, proc, out):
        """Killing the local ssh client would orphan the remote process: signal it (and its group) by PID file."""
        try:
            self._sh(self.kill_script(out), timeout=30)
        except (subprocess.TimeoutExpired, OSError):
            pass
        if proc.poll() is None:
            proc.kill()

    def run(self, argv, timeout=60):
        done = self._sh(f"cd {shlex.quote(self.workdir)} 2>/dev/null; {shlex.join(argv)}", timeout=timeout)
        return done.returncode, done.stdout.decode(errors="replace"), done.stderr.decode(errors="replace")


# Environment -------------------------------------------------------------------------------------


class Env:
    """Everything a scenario run needs: hosts, interpreters, profile, dataset, ports and the command log."""

    def __init__(self, *, name, rundir, make_pi, make_jet, base_config, revision, detector, python_pi=None,
                 python_jet=None, scale=1.0, bind="127.0.0.1", pi_ip="127.0.0.1", target_ip="127.0.0.1",
                 ports=None, dataset, pi_root, jet_root, manifest_sha=None, ready_timeout=60, run_timeout=180,
                 measured_service_ms=None, warmup_calls=0, requester_dataset=None):
        self.name, self.rundir, self.make_pi, self.make_jet = name, Path(rundir), make_pi, make_jet
        self.base_config, self.revision, self.detector, self.scale = base_config, revision, detector, scale
        self.python_pi, self.python_jet = python_pi or sys.executable, python_jet or sys.executable
        self.bind, self.pi_ip, self.target_ip = bind, pi_ip, target_ip
        self.ports, self.dataset, self.pi_root, self.jet_root = ports, dataset, pi_root, jet_root
        self.manifest_sha, self.ready_timeout, self.run_timeout = manifest_sha, ready_timeout, run_timeout
        self.measured_service_ms, self.warmup_calls = measured_service_ms, warmup_calls
        self.requester_dataset = requester_dataset      # held-out manifest for requester schedules (None: `dataset`)
        self.overpixel = make_overpixel_jpeg(base_config["shared"]["max_pixels"])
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


def offers_sha256(offsets_ms, observation_ids):
    """Digest of an offered sequence (index, offset in ms, observation ID per offer): the `sequence_sha256` of the
    frozen design's `offers-block-<k>.json` files."""
    return hashlib.sha256(json.dumps([{"index": i, "offset_ms": off, "observation_id": oid}
                                      for i, (off, oid) in enumerate(zip(offsets_ms, observation_ids))]).encode()).hexdigest()


def schedule_bytes(env, offsets_ms, meta=None, *, observation_ids=None, dataset=None):
    """A schedule file. `meta` (regime, period_ms, jitter_ms, seed) records how a foreground schedule was drawn.

    Without `observation_ids` the jobs cycle through the deployment dataset's observations with ID at most 3 (the
    calibration probe and foreground images; every observation when there are none), exactly as before. With
    `observation_ids` (one ID per offset, in job order) the jobs use those observations from `dataset` (default
    `env.dataset`), whose digest becomes the schedule's `dataset_sha256`; an ID the dataset does not list is refused."""
    dataset = dataset if dataset is not None else env.dataset
    if observation_ids is None:
        obs = [o for o in dataset["observations"] if o["id"] <= 3] or dataset["observations"]
        picked = [obs[i % len(obs)] for i in range(len(offsets_ms))]
    else:
        if len(observation_ids) != len(offsets_ms):
            raise ValueError(f"{len(observation_ids)} observation IDs for {len(offsets_ms)} offsets")
        by_id = {o["id"]: o for o in dataset["observations"]}
        missing = sorted({i for i in observation_ids if i not in by_id})
        if missing:
            raise ValueError(f"observation IDs not in the dataset manifest: {missing[:5]}")
        picked = [by_id[i] for i in observation_ids]
    jobs = [{"index": i, "offset_ns": off * 1_000_000, "observation_id": picked[i]["id"],
             "jpeg_sha256": picked[i]["sha256"]} for i, off in enumerate(offsets_ms)]
    return json.dumps({"version": 1, "dataset_sha256": dataset["sha256"], "seed": 0, "regime": "steady",
                       "period_ms": 1, "jitter_ms": 0, **(meta or {}), "jobs": jobs}, indent=1).encode()


def build_requester_workspace(root, ids):
    """A loopback stand-in for the held-out dataset: one small noisy JPEG per ID in `ids` under `root/val2017/`, an
    annotation file and a COCO-format manifest, in the shape the verified held-out fetch writes. Synthetic pixels
    (the stand-in never scores): orchestration only. Returns the deployment `requester_dataset` entry."""
    import random

    from PIL import Image

    root = Path(root)
    (root / "val2017").mkdir(parents=True, exist_ok=True)
    (root / "annotations").mkdir(exist_ok=True)
    images, files = [], []
    for image_id in sorted(set(ids)):
        rng = random.Random(image_id)
        image = Image.new("RGB", (40, 40))
        image.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(1600)])
        buffer = BytesIO()
        image.save(buffer, "JPEG", quality=95)
        data = buffer.getvalue()
        name = f"{image_id:012d}.jpg"
        (root / "val2017" / name).write_bytes(data)
        images.append({"id": image_id, "file_name": name, "width": 40, "height": 40})
        files.append({"id": image_id, "path": f"val2017/{name}", "sha256": hashlib.sha256(data).hexdigest()})
    annotation = json.dumps({"images": images}).encode()
    (root / "annotations" / "heldout-standin.json").write_bytes(annotation)
    annotation_sha = hashlib.sha256(annotation).hexdigest()
    manifest = json.dumps({"annotation": {"path": "annotations/heldout-standin.json", "sha256": annotation_sha},
                           "image_base_url": "", "images": files}).encode()
    (root / "heldout-dataset.json").write_bytes(manifest)
    return {"manifest": str(root / "heldout-dataset.json"), "sha256": hashlib.sha256(manifest).hexdigest(),
            "count": len(files), "annotation_sha256": annotation_sha, "synthetic": True,
            "observations": [{"id": f["id"], "sha256": f["sha256"]} for f in files]}


# Scenario execution ------------------------------------------------------------------------------


class Scenario:
    """One scenario attempt: files to stage, commands to run, and the processes started."""

    def __init__(self, sc, env, suffix="", run_hex=None):
        self.sc, self.env = scaled(sc, env.scale), env
        if self.sc.get("late_send"):
            deadline = {**env.base_config["requester"], **self.sc.get("requester", {})}["deadline_ms"]
            self.sc = derive_late_send(self.sc, deadline, env.measured_service_ms)
        self.id = sc["id"] + suffix
        self.sdir = env.rundir / "scenarios" / self.id
        self.run_hex = run_hex or wire_run_id(env.name, self.id)
        self.pi, self.jet = env.make_pi(self.sdir), env.make_jet(self.sdir)
        self.helper_port, self.proxy_port = env.port("helper"), env.port("proxy")
        self.procs, self.rcs, self.owners = {}, {}, {}
        config = copy.deepcopy(env.base_config)
        for section in ("requester", "helper"):
            config[section].update(self.sc.get(section, {}))
        self.config_bytes = json.dumps(config, indent=1).encode()
        self.max_jpeg = config["shared"]["max_jpeg_bytes"]
        fake = env.detector == "fake"
        # a real detector ignores `service_ms`: top the measured service up to it with the fault hook
        target = self.sc.get("service_ms") or 0
        self.pad_ms = 0 if fake or env.measured_service_ms is None else max(0, round(target - env.measured_service_ms))
        self.has_helper_plan = bool(self.sc.get("helper_faults")) or self.pad_ms > 0
        self.faulty = fake or self.has_helper_plan or bool(self.sc.get("pi_faults") or self.sc.get("proxy"))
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
        if e.detector != "fake" and e.warmup_calls:
            argv += ["--warmup", str(e.warmup_calls), "--warmup-dataset", e.dataset["manifest"]]
        if plan and self.has_helper_plan:
            argv += ["--fault-plan", self.jet.path("helper-plan.json")]
        return argv

    def helper_plan(self):
        plan = resolve_plan(self.sc.get("helper_faults", []), self.run_hex, True)
        return pad_service(plan, self.sc, self.run_hex, self.pad_ms) if self.pad_ms else plan

    def client_endpoint(self):
        """(host, port) the client dials. With a proxy the proxy runs on the client's host and listens only on
        127.0.0.1, so the client must dial it there; the proxy forwards to the helper at its real address."""
        if self.sc.get("proxy"):
            return "127.0.0.1", self.proxy_port
        return self.env.target_ip, self.helper_port

    def proxy_argv(self):
        e = self.env
        return [e.python_pi, "-m", "fleetmesh.fault_proxy", "--listen-port", str(self.proxy_port), "--upstream-host",
                e.target_ip, "--upstream-port", str(self.helper_port), "--source", e.pi_ip, "--script",
                self.pi.path("proxy-script.json"), "--run-id", self.run_hex, "--ready-file",
                self.pi.path("proxy-ready"), "--stop-file", self.pi.path("stop-proxy"), "--allow-fault-injection"]

    def client_argv(self, run_hex=None, probe_steps=False):
        e, sc = self.env, self.sc
        host, port = self.client_endpoint()
        site = "workstation" if e.python_pi == sys.executable else "pi"
        if sc["kind"] in ("probe", "restart") or probe_steps:
            argv = [e.python_pi, "-m", "fleetmesh.dedup_probe", "--root", e.pi_root, "--dataset", e.dataset["manifest"],
                    "--script", self.pi.path("probe-steps.json"), "--run-id", run_hex or self.run_hex,
                    "--revision", e.revision, "--site", site, "--target-ip", host, "--port", str(port),
                    "--max-jpeg-bytes", str(self.max_jpeg), "--transport-path", self.transport,
                    "--allow-fault-injection", "--extra-image", f"4={self.pi.path('overpixel.jpg')}"]
            if e.manifest_sha:
                argv += ["--manifest-sha256", e.manifest_sha]
            return argv
        argv = [e.python_pi, "-m", "fleetmesh", "--root", e.pi_root, "requester", "--site", site,
                "--revision", e.revision, "--config", self.pi.path("config.json"), "--mode", sc["mode"],
                "--dataset", e.dataset["manifest"], "--schedule", self.pi.path("schedule.json"),
                "--run-id", run_hex or self.run_hex, "--target-ip", host, "--port", str(port),
                "--detector", e.detector, "--transport-path", self.transport, "--start-delay-ms",
                str(sc.get("start_delay_ms", 400)), "--drain-timeout-ms", "30000"]
        if self.faulty:
            argv.append("--allow-fault-injection")
        if e.detector == "fake" and sc.get("local_service_ms"):
            argv += ["--fake-service-ms", str(sc["local_service_ms"])]
        if e.detector != "fake" and e.warmup_calls:
            argv += ["--warmup", str(e.warmup_calls)]
        if sc.get("pi_faults"):
            argv += ["--fault-plan", self.pi.path("pi-plan.json")]
        return argv

    # staging and processes
    def stage(self):
        sc = self.sc
        for host in (self.pi, self.jet):
            host.put("config.json", self.config_bytes)
        if self.has_helper_plan:
            self.jet.put("helper-plan.json", json.dumps(self.helper_plan()))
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
            self.pi.put("overpixel.jpg", self.env.overpixel)
        self.sdir.mkdir(parents=True, exist_ok=True)      # remote hosts keep their files on the board
        (self.sdir / "config.json").write_bytes(self.config_bytes)
        (self.sdir / "expect.json").write_text(json.dumps(sc.get("expect", {}), indent=1))
        if sc.get("late_send"):
            (self.sdir / "late-send.json").write_text(json.dumps(sc["late_send"], indent=1))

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
        self.fetch_traces()

    def fetch_traces(self):
        """Fetch every trace and error file that exists (also for failed scenarios)."""
        for host, names in ((self.pi, ("pi.jsonl", "pi.err", "proxy.jsonl", "proxy.err", "pi-oldrun.jsonl",
                                       "pi-oldrun.err")),
                            (self.jet, ("jetson.jsonl", "jetson.err", "jetson-new.jsonl", "jetson-new.err",
                                        "restart-same.jsonl", "restart-same.err"))):
            for rel in names:
                try:
                    self.fetch(host, rel)
                except (OSError, subprocess.SubprocessError):      # a hung or failed fetch must not stop the summary
                    pass

    def terminate_all(self):
        """Kill every process still running, on its own host (remote ones by PID file, not just the ssh client)."""
        for name, proc in self.procs.items():
            if proc.poll() is None:
                host, out = self.owners[name]
                host.kill(proc, out)

    def proxy_used(self):
        """A proxy scenario is void if no connection ever reached the proxy (the client bypassed it)."""
        path = self.sdir / "proxy.jsonl"
        if not path.exists():
            return False
        return any(json.loads(line).get("event_type") == "fault" for line in path.read_text().splitlines() if line)

    def check(self, jetson="jetson.jsonl", pi="pi.jsonl", out="check.json"):
        if self.sc.get("proxy") and not self.proxy_used():
            (self.sdir / out.replace(".json", ".txt")).write_text("FAIL: no connection reached the fault proxy"+chr(10))
            return False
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
    scn.fetch_traces()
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
    try:
        scn = Scenario(sc, env, suffix)
    except ValueError as exc:       # a timing premise that does not hold (F21 margins): fail before starting anything
        return {"id": sc["id"] + suffix, "scenario": sc["id"], "covers": sc["covers"], "spec": sc["spec"],
                "board": sc.get("board"), "pass": False, "error": f"{type(exc).__name__}: {exc}", "returncodes": {},
                "seconds": round(time.monotonic() - started, 1)}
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
        scn.terminate_all()
        scn.fetch_traces()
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


def new_rundir(runs_dir, prefix, short, group=None):
    """A new directory for every attempt, never reused: in the prefix's group when `runs_dir` has a layout marker,
    flat otherwise (see `run_layout`)."""
    return run_layout.new_run_dir(runs_dir, prefix, short, group)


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
    if summary.get("not_run"):
        lines += ["", "Not run (no evidence from this run; do not read as passed): " + ", ".join(summary["not_run"])]
    if summary.get("b01_comparison"):
        lines += ["", f"B01 comparison (Pi local vs remote, atol {COMPARE_ATOL}): {summary['b01_comparison']['status']}"]
    if summary.get("w_only"):
        lines += ["", "Layer W only (no loopback run), evidence is the unit test:"]
        lines += [f"- {k}: `{v}`" for k, v in summary["w_only"].items()]
    return "\n".join(lines) + "\n"


def finish(rundir, env, prefix_title, results, extra_summary, extra_readme=()):
    passed = all(r["pass"] for r in results) and all(v.get("pass", True) for v in extra_summary.values()
                                                     if isinstance(v, dict))
    ran = {r["scenario"] for r in results}
    summary = {"run": rundir.name, "pass": passed, "scenarios": results, **extra_summary,
               "counts": dict(Counter("pass" if r["pass"] else "fail" for r in results)),
               # unrun scenarios are "not run", never "passed"
               "not_run": [sc["id"] for sc in SCENARIOS if sc["id"] not in ran]}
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
    rundir = new_rundir(args.runs_dir, "week2-workstation", short, getattr(args, "group", None))
    workspace = build_workspace(rundir / "workspace")
    root = str(Path(args.root).resolve())
    env = Env(name=rundir.name, rundir=rundir, make_pi=LocalHost, make_jet=LocalHost, base_config=BASE_CONFIG,
              revision=short, detector=args.detector, dataset=workspace, pi_root=workspace["root"]
              if args.detector == "fake" else root, jet_root=workspace["root"] if args.detector == "fake" else root)
    if args.detector == "tiny":
        from .artifacts import model_paths
        env.manifest_sha = model_paths("tiny", root)[1].hex()
    sha = write_common(rundir, env, {"workspace/dataset.json": workspace["sha256"],
                                     "test-input/overpixel.jpg": hashlib.sha256(env.overpixel).hexdigest()})
    (rundir / "overpixel.jpg").write_bytes(env.overpixel)
    extra = {}
    if args.detector == "tiny":
        env.warmup_calls = 3
        probe = run_helper_probe(env, rundir)
        env.measured_service_ms = probe.get("service_ms_p50")
        extra["service_probe"] = probe
    if not args.skip_unit:
        extra.update(run_unit(rundir))
    results = []
    for sc in only_filter(SCENARIOS, args.only, "id"):
        print(f"[{sc['id']}] running", flush=True)
        results.append(run_scenario(sc, env))
        print(f"[{sc['id']}] {'pass' if results[-1]['pass'] else 'FAIL'} ({results[-1]['seconds']}s)", flush=True)
    extra["w_only"] = W_ONLY
    extra["b01_comparison"] = compare_b01(rundir, results)
    extra["layer"] = "workstation (L loopback, fake detector)" if args.detector == "fake" else "workstation (tiny detector)"
    extra["revision"] = sha
    summary = finish(rundir, env, f"Week 2 workstation acceptance run ({short})", results, extra,
                     [f"Layer: workstation loopback, detector `{args.detector}`. Revision `{sha}`. "
                      "Schedules use seed 0 (fixed, in each `schedule.json`); wire run IDs derive from the run name.",
                      f"Unit tests: {extra.get('unittest')}; pip build check: {extra.get('pip_build')}.",
                      "Layer W exact-boundary evidence is in `unit/unittest.txt`. The S0 findings are in "
                      "`week2-s0-20261126T233726Z`."])
    print(f"{rundir}: {'PASS' if summary['pass'] else 'FAIL'}")
    return 0 if summary["pass"] else 1


# Board driver ------------------------------------------------------------------------------------


COMPARE_ATOL = 1e-3         # B01: the specification's matched-smoke tolerance (Pi CPU vs Jetson CUDA outputs)


PROBE_REQUESTS = 5          # sequential probe requests behind the measured service time (all must be served)
PROBE_TIMEOUT_MS = 5000     # below the helper's `max_rpc_remaining_ms` (10000), which refuses anything at the cap
RECONNECT_PROBE_N = 100     # the approved P1 gate (`reconnect-probe --n 100 --backoff-ms 20`)


def percentile(values, q):
    """Nearest-rank percentile (q in 0..1) of a nonempty list."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))]


def evaluate_preflight(facts, deployment, profile=None):
    """Pure check of collected preflight facts; returns a list of failure strings (empty means go).

    `profile` is the loaded profile (for the handoff estimate); without it the overshoot check is skipped."""
    problems, want = [], deployment
    for node in ("pi", "jetson"):
        revision, stamp = facts.get(f"{node}_revision"), facts.get(f"{node}_stamp") or {}
        if revision is None:
            problems.append(f"{node}: no REVISION stamp and no git: cannot prove the deployed revision")
        elif revision != want["revision"]:
            problems.append(f"{node}: revision {revision} != {want['revision']}")
        if stamp:
            if stamp.get("proto_sha256") and stamp["proto_sha256"] != facts.get(f"{node}_proto_sha256"):
                problems.append(f"{node}: REVISION stamp proto_sha256 differs from the installed proto")
            if want.get("archive_sha256") and stamp.get("archive_sha256") != want["archive_sha256"]:
                problems.append(f"{node}: REVISION stamp archive_sha256 {stamp.get('archive_sha256')} != "
                                f"{want['archive_sha256']}")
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
    if not want.get("manifest_sha256"):
        problems.append("the deployment lacks manifest_sha256 (the helper model manifest digest; without it every "
                        "probe request is refused MODEL_NOT_ALLOWED)")
    elif facts.get("model_manifest_sha256") != want["manifest_sha256"]:
        problems.append(f"helper model manifest {facts.get('model_manifest_sha256')} != deployment manifest_sha256")
    present = {item["id"] for item in want.get("dataset", {}).get("observations", [])}
    if not {1, 2, 3} <= present:
        problems.append("the deployment dataset must list observation IDs 1, 2 and 3 (schedules and probes use them)")
    p99 = facts.get("reconnect_p99_ms")
    if p99 is None or p99 > want["connect_allowance_ms"]:
        problems.append(f"run-channel reconnect p99 {p99} ms exceeds CONNECT_ALLOWANCE_MS "
                        f"{want['connect_allowance_ms']}: stop and return to the owner")
    if profile is not None:
        handoff, overshoot = profile["requester"]["handoff_estimate_ms"], facts.get("handoff_overshoot_p99_ms")
        if overshoot is None or overshoot > handoff:
            problems.append(f"Pi handoff overshoot p99 {overshoot} ms exceeds handoff_estimate_ms {handoff}: "
                            "stop and return to the owner")
    if facts.get("probe_error"):
        problems.append(f"the live-helper probe failed: {facts['probe_error']}")
    if facts.get("probe_refusals"):
        problems.append(f"{facts['probe_refusals']} probe request(s) were refused by the helper: the measured service "
                        "is not from the full sample")
    if facts.get("service_samples") != PROBE_REQUESTS:
        problems.append(f"service time measured from {facts.get('service_samples')} samples, not {PROBE_REQUESTS}")
    if not facts.get("service_ms_p50"):
        problems.append("no helper service time was measured (the probe requests produced no work_end)")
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
    print(json.dumps({"n": len(times), "p50_ms": statistics.median(times) if times else None,
                      "p99_ms": percentile(times, 0.99) if times else None}))
    return 0 if len(times) == args.n else 1


def cmd_overshoot_probe(args):
    """Pi: the P2 gate. Deadline overshoot plus wakeup through the real requester timer path.

    Each sample is a real `call_attempt` over a gRPC run channel with `--timeout-ms`, made from a pool thread as the
    requester does, through a local fault proxy in `blackhole` mode (it accepts and never answers, so the library
    deadline fires). The attempt's end then wakes a worker thread through a semaphore, as the requester wakes its
    local worker for a fallback. `p99_ms` is the lateness of that worker start against the Pi deadline (attempt
    start plus timeout): the library overshoot plus the handoff, the quantity `handoff_estimate_ms` must cover."""
    import queue
    import threading
    from concurrent.futures import ThreadPoolExecutor
    import uuid

    from .fault_proxy import FaultProxy
    from .rpc import call_attempt, new_identity, open_channel

    proxy = FaultProxy(("127.0.0.1", 9), {"default": {"mode": "blackhole"}}).start()
    channel = open_channel("127.0.0.1", proxy.port, 1000, 20)
    jpeg, run_id, timeout_ns = bytes.fromhex("ffd8ffd9"), uuid.uuid4(), args.timeout_ms * 1_000_000
    wake, woken, rows = threading.Semaphore(0), queue.Queue(), []

    def worker():
        while True:
            wake.acquire()
            woken.put(time.monotonic_ns())

    threading.Thread(target=worker, daemon=True).start()

    def one(n):
        identity = new_identity(run_id, 1, jpeg, bytes(32), attempt_number=1)
        attempt = call_attempt(channel, jpeg, identity, timeout_ns=timeout_ns, remaining_validity_ns=timeout_ns,
                               wait_for_ready=True)
        wake.release()
        return attempt, woken.get(timeout=5)

    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            for n in range(args.n):
                rows.append(pool.submit(one, n).result(timeout=30))
    finally:
        channel.close()
        proxy.stop()
    good = [(a, w) for a, w in rows if a.outcome.status == "DEADLINE_EXCEEDED"]
    late = [max(0, w - (a.start_ns + timeout_ns)) / 1e6 for a, w in good]
    rpc = [max(0, a.end_ns - a.start_ns - timeout_ns) / 1e6 for a, _ in good]
    wakeup = [max(0, w - a.end_ns) / 1e6 for a, w in good]
    print(json.dumps({"n": len(late), "timeout_ms": args.timeout_ms, "p50_ms": statistics.median(late) if late else None,
                      "p99_ms": percentile(late, 0.99) if late else None, "max_ms": max(late) if late else None,
                      "rpc_overshoot_p99_ms": percentile(rpc, 0.99) if rpc else None,
                      "wakeup_p99_ms": percentile(wakeup, 0.99) if wakeup else None,
                      "other_outcomes": len(rows) - len(good)}))
    return 0 if len(good) == args.n else 1


def load_deployment(path, runs_dir):
    path = Path(run_layout.resolve_arg(path, runs_dir if run_layout.load(runs_dir) else None)).resolve()
    if Path(runs_dir).resolve() not in path.parents:
        raise ValueError("the deployment file must live under runs/ (board access details stay private)")
    deployment = json.loads(path.read_text())
    needed = {"kind", "revision", "port", "connect_allowance_ms", "config", "scale", "dataset"}
    if needed - set(deployment):
        raise ValueError(f"deployment lacks {sorted(needed - set(deployment))}")
    return deployment


def last_json(text):
    for line in reversed(text.strip().splitlines()):
        try:
            return json.loads(line)
        except json.JSONDecodeError:
            continue
    return None


def run_helper_probe(env, rundir):
    """Start the real helper once (fresh run, warmed up), then read what only a live helper can tell.

    Returns the session providers and model manifest from its `run_start` readback, the Pi's reconnect timing
    against it, the Pi handoff overshoot, and the measured service time of five sequential probe requests (the
    p50 of `work_end.service_ns`, used to pad catalog service times). Every file stays under the run directory."""
    # the probe timeout must stay below the helper's `max_rpc_remaining_ms` cap, or the request is refused MALFORMED_REQUEST
    cap_ms = env.base_config["helper"]["max_rpc_remaining_ms"]
    timeout_ms = min(PROBE_TIMEOUT_MS, cap_ms // 2)
    steps = [{"label": f"s{n}", "request": f"s{n}", "attempt": 1, "at_ms": 700 * n, "timeout_ms": timeout_ms,
              "observation": 1 + n % 3} for n in range(PROBE_REQUESTS)]
    sc = {"id": "PF", "covers": [], "spec": [], "board": None, "kind": "probe", "steps": steps, "expect": {}}
    scn = Scenario(sc, env, "-preflight")
    facts = {}
    try:
        scn.stage()
        scn.start_helper()
        scn.fetch(scn.jet, "jetson.jsonl")
        rows = [json.loads(line) for line in (scn.sdir / "jetson.jsonl").read_text().splitlines() if line]
        start = next(row for row in rows if row.get("event_type") == "run_start")
        facts["session_providers"] = start.get("session_providers")
        facts["model_manifest_sha256"] = start.get("model_manifest_sha256")
        rc, out, err = scn.pi.run([env.python_pi, "-m", "fleetmesh.acceptance", "reconnect-probe", "--n",
                                   str(RECONNECT_PROBE_N), "--backoff-ms",
                                   str(env.base_config["requester"]["reconnect_backoff_ms"]), "--target-ip",
                                   env.target_ip, "--port", str(scn.helper_port)], timeout=180)
        reconnect = last_json(out) or {}
        facts["reconnect_p99_ms"] = reconnect.get("p99_ms") if rc == 0 else None
        facts["reconnect"] = reconnect
        rc, out, err = scn.pi.run([env.python_pi, "-m", "fleetmesh.acceptance", "overshoot-probe"], timeout=120)
        overshoot = last_json(out) or {}
        facts["handoff_overshoot_p99_ms"] = overshoot.get("p99_ms") if rc == 0 else None
        facts["handoff_overshoot"] = overshoot
        if facts["model_manifest_sha256"] == (env.manifest_sha or facts["model_manifest_sha256"]):
            scn.run_client()
    except Exception as exc:       # keep the facts gathered so far; preflight will report what is missing
        facts["probe_error"] = f"{type(exc).__name__}: {exc}"
    finally:
        try:
            if "helper" in scn.procs and scn.procs["helper"].poll() is None:
                scn.stop_helper()
        except Exception:
            pass
        scn.terminate_all()
        scn.fetch_traces()
    path = scn.sdir / "jetson.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line] if path.exists() else []
    service = [row["service_ns"] for row in rows if row.get("event_type") == "work_end" and row.get("service_ns")]
    if service:
        facts["service_ms_p50"] = round(statistics.median(service) / 1e6, 3)
        facts["service_ms_max"] = round(max(service) / 1e6, 3)
        facts["service_samples"] = len(service)
    facts["probe_refusals"] = sum(1 for row in rows if row.get("event_type") == "admission"
                                  and row.get("action") == "refuse")
    return facts


def parse_stamp(text):
    """Parse a `REVISION` stamp: lines `commit <hash>`, `archive_sha256 <hash>`, `proto_sha256 <hash>`."""
    stamp = dict(line.split(None, 1) for line in (text or "").splitlines() if len(line.split(None, 1)) == 2)
    return {key: value.strip() for key, value in stamp.items()}


def read_revision(host, node_cfg):
    """The deployed revision of one board: its `REVISION` stamp first, then git when present (else None).

    The stamp is written at deploy time from the verified archive (its embedded commit, the archive SHA-256 and
    the proto SHA-256) next to the extracted source, so a board without git still proves its revision. Candidate
    paths: the deployment's `stamp`, `<repo>/REVISION`, and `<repo>/../source/REVISION`. Returns (revision, stamp)."""
    repo = node_cfg["repo"]
    for path in (node_cfg.get("stamp"), posixpath.join(repo, "REVISION"),
                 posixpath.join(posixpath.dirname(repo), "source", "REVISION")):
        if not path:
            continue
        rc, out, _ = host.run(["cat", path])
        stamp = parse_stamp(out) if rc == 0 else {}
        if stamp.get("commit"):
            return stamp["commit"], stamp
    rc, out, _ = host.run(["git", "-C", repo, "rev-parse", "HEAD"])
    return (out.strip() if rc == 0 and out.strip() else None), {}


def collect_facts(env, deployment, rundir):
    """Run the preflight probes over the hosts. A stand-in deployment records only what loopback can know."""
    facts = {}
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
        facts[f"{node}_revision"], facts[f"{node}_stamp"] = read_revision(host, deployment[node])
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
    if facts.get("pi_revision") == deployment["revision"] == facts.get("jetson_revision"):
        facts.update(run_helper_probe(env, rundir))      # a live helper is only started on the right revision
    return facts


DETECTION_FIELDS = ("confidence", "xmin", "ymin", "xmax", "ymax")


def match_detections(left, right, atol):
    """Order-insensitive B01 match of two equal-length detection lists: (matched, worst nearest-pair diff).

    A pair is compatible when the class is equal and the score and every box coordinate differ by at most `atol`.
    `matched` is true when a one-to-one assignment pairs every detection (the CPU and CUDA runs may order equal
    scores differently). `worst` is the largest difference between each left detection and its nearest same-class
    right detection, so a failure report shows how far off it is."""
    from .__main__ import compatible_detections
    matched = compatible_detections(left, right, atol, atol)
    worst = 0.0
    for x in left:
        near = [max(abs(x[k] - y[k]) for k in DETECTION_FIELDS) for y in right if y["class_id"] == x["class_id"]]
        worst = max(worst, min(near) if near else float("inf"))
    return matched, worst


def compare_b01(rundir, results, atol=COMPARE_ATOL):
    """B01: Pi-local (F0a) vs helper-remote (F0b) detections for the same schedule, within `atol`.

    The Week 2 requester records the committed detections in `app_terminal.winner_detections`; matching is by
    schedule index; the detections of one frame match one-to-one by class and box (order-insensitive), score and box
    within atol."""
    ran = {r["scenario"]: r for r in results}
    if "F0a" not in ran or "F0b" not in ran:
        return {"status": "not run"}

    def committed(result):
        rows = [json.loads(line) for line in (rundir / result["dir"] / "pi.jsonl").read_text().splitlines() if line]
        index = {r["request_id"]: r["schedule_index"] for r in rows if r["event_type"] == "offer"}
        return {index[r["request_id"]]: r for r in rows if r["event_type"] == "app_terminal"}

    local, remote = committed(ran["F0a"]), committed(ran["F0b"])
    failures, worst = [], 0.0
    for i in sorted(set(local) | set(remote)):
        a, b = local.get(i), remote.get(i)
        if not a or not b or a.get("winner_route") != "local" or b.get("winner_route") != "remote" \
                or a.get("winner_detections") is None or b.get("winner_detections") is None:
            failures.append({"index": i, "problem": "missing local or remote committed result"})
            continue
        left, right = a["winner_detections"], b["winner_detections"]
        if len(left) != len(right):
            failures.append({"index": i, "problem": f"detection count {len(left)} != {len(right)}"})
            continue
        matched, pair_worst = match_detections(left, right, atol)
        worst = max(worst, pair_worst)
        if not matched:
            failures.append({"index": i, "problem": "no one-to-one match within tolerance", "local": left,
                             "remote": right})
    summary = {"status": "pass" if not failures else "fail", "pass": not failures, "atol": atol,
               "pairs": len(set(local) & set(remote)), "max_abs_diff": None if math.isinf(worst) else worst, "failures": failures}
    (rundir / "b01-compare.json").write_text(json.dumps(summary, indent=1))
    return summary


def select_scenarios(mode, only):
    """`only` (board or scenario IDs) wins; otherwise `core` (the default) or `full`."""
    if only:
        wanted = {part.strip() for part in only.split(",")}
        return [sc for sc in SCENARIOS if sc["board"] in wanted or sc["id"] in wanted]
    return [sc for sc in SCENARIOS if mode == "full" or sc["id"] in CORE_IDS]


def cmd_boards(args):
    deployment = load_deployment(args.deployment, args.runs_dir)
    stand_in = deployment["kind"] == "stand-in"
    short = deployment["revision"][:7]
    rundir = new_rundir(args.runs_dir, "week2-standin" if stand_in else "week2-direct", short, getattr(args, "group", None))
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
                  dataset=deployment["dataset"], base_config=json.loads(run_layout.relocate(deployment["config"], args.runs_dir).read_text()),
                  python_pi=deployment["pi"]["python"], python_jet=deployment["jetson"]["python"],
                  manifest_sha=deployment.get("manifest_sha256"), warmup_calls=deployment.get("warmup_calls", 3))
    env = Env(name=rundir.name, rundir=rundir, make_pi=make_pi, make_jet=make_jet, revision=deployment["revision"],
              detector=detector, scale=deployment["scale"], ports={"helper": deployment["port"],
                                                                    "proxy": deployment.get("proxy_port", deployment["port"] + 1)}
              if not stand_in else None, bind=deployment.get("bind", "127.0.0.1"),
              pi_ip=deployment.get("pi_ip", "127.0.0.1"), target_ip=deployment.get("target_ip", "127.0.0.1"),
              ready_timeout=deployment.get("ready_timeout_s", 600), run_timeout=deployment.get("run_timeout_s", 600), **kw)
    write_common(rundir, env, {"test-input/overpixel.jpg": hashlib.sha256(env.overpixel).hexdigest()})
    (rundir / "overpixel.jpg").write_bytes(env.overpixel)
    facts = collect_facts(env, deployment, rundir)
    problems = [] if stand_in else evaluate_preflight(facts, deployment, env.base_config)
    (rundir / "preflight.json").write_text(json.dumps({"facts": facts, "problems": problems}, indent=1))
    mode = "full" if args.full else "core"
    chosen = select_scenarios(mode, args.only)
    if problems:
        extra = {"preflight": {"pass": False, "problems": problems}, "mode": mode}
        finish(rundir, env, "Week 2 board run stopped at preflight", [], extra)
        print("preflight failed:\n  " + "\n  ".join(problems))
        return 3
    env.measured_service_ms = facts.get("service_ms_p50")
    base = BOARD_REPEATS if (mode == "full" or args.only) else {board: 1 for board in BOARD_REPEATS}
    repeats = {**base, **deployment.get("repeats", {})}
    results = []
    for sc in chosen:
        for n in range(1, repeats[sc["board"]] + 1):
            suffix = f"-{sc['board']}-r{n}"
            print(f"[{sc['id']}{suffix}] running", flush=True)
            results.append(run_scenario(sc, env, suffix))
    extra = {"preflight": {"pass": True, "stand_in": stand_in, "facts": facts}, "repeats": repeats, "mode": mode,
             "layer": "loopback stand-in (orchestration only)" if stand_in else "boards",
             "b01_comparison": compare_b01(rundir, results)}
    summary = finish(rundir, env, f"Week 2 {'stand-in' if stand_in else 'board'} run ({short})", results, extra)
    print(f"{rundir}: {'PASS' if summary['pass'] else 'FAIL'}")
    return 0 if summary["pass"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    parser.add_argument("--group", help="group folder for the new run (default: by the run ID prefix; needs a grouped runs/)")
    commands = parser.add_subparsers(dest="command", required=True)
    ws = commands.add_parser("workstation", help="unit tests plus every loopback scenario and the checker")
    ws.add_argument("--detector", choices=("fake", "tiny"), default="fake")
    ws.add_argument("--root", type=Path, default=Path("artifacts"), help="model and dataset root for --detector tiny")
    ws.add_argument("--only", help="comma-separated scenario IDs")
    ws.add_argument("--skip-unit", action="store_true")
    ws.set_defaults(action=cmd_workstation)
    boards = commands.add_parser("boards", help="two-board suite over ssh (deployment file in its deploy directory under runs/)")
    boards.add_argument("--deployment", type=Path, required=True)
    scope = boards.add_mutually_exclusive_group()
    scope.add_argument("--core", action="store_true",
                       help="the CORE set (default): %s, repeats x1" % ",".join(CORE_IDS))
    scope.add_argument("--full", action="store_true", help="every scenario at the full repeats (about 41 to 43 runs)")
    scope.add_argument("--only", help="comma-separated board or scenario IDs, e.g. B01,B07 or F21")
    boards.set_defaults(action=cmd_boards)
    probe = commands.add_parser("reconnect-probe", help="run-channel reconnect timing (board preflight, runs on the Pi)")
    probe.add_argument("--target-ip", required=True)
    probe.add_argument("--port", type=int, required=True)
    probe.add_argument("--n", type=int, default=20)
    probe.add_argument("--backoff-ms", type=int, default=20)
    probe.set_defaults(action=cmd_reconnect_probe)
    shoot = commands.add_parser("overshoot-probe", help="P2 gate: Pi deadline overshoot plus wakeup through the real requester timer path (basis for handoff_estimate_ms)")
    shoot.add_argument("--n", type=int, default=50)
    shoot.add_argument("--timeout-ms", type=int, default=100)
    shoot.set_defaults(action=cmd_overshoot_probe)
    args = parser.parse_args(argv)
    return args.action(args)


if __name__ == "__main__":
    sys.exit(main())
