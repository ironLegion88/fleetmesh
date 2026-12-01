"""Layer L: the real `requester` CLI process against an in-process fake-detector helper over loopback."""

import copy
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import uuid

from PIL import Image

from fleetmesh.fake_detector import NANO_MANIFEST_DIGEST, FakeDetector
from fleetmesh.faults import FaultInjector, deterministic_request_id, parse_plan
from fleetmesh.helper_admission import RunGate
from fleetmesh.rpc import serve
from fleetmesh.runtime_config import parse_config

PI = "127.0.0.1"
RUN_HEX = "0a" * 16
CONFIG = {
    "status": "test-provisional",
    "requester": {"deadline_ms": 1500, "freshness_ms": 1500, "inflight_cap": 4, "local_workers": 1,
                  "local_intra_op_threads": 1, "local_max_pending": 2, "local_service_estimate_ms": 50,
                  "validation_estimate_ms": 5, "handoff_estimate_ms": 100, "remote_attempt_estimate_ms": 60,
                  "connect_timeout_ms": 100, "reconnect_backoff_ms": 10},
    "helper": {"workers": 1, "provider": ["CPUExecutionProvider"], "intra_op_threads": 1, "max_pending": 4,
               "ingress_limit": 8, "ingress_headroom": 2, "waiter_limit": 2, "dedup_max_keys": 64,
               "cache_max_entries": 8, "cache_max_bytes": 100000, "max_detections": 100, "max_rpc_remaining_ms": 60000},
    "shared": {"max_jpeg_bytes": 100000, "max_pixels": 10000},
}


POLICY_CONFIG = {
    "status": "test-provisional",
    "estimator": {"feedback_window": 3, "feedback_min_samples": 1, "feedback_quantile_permille": 1000,
                  "feedback_stale_ms": 60000},
    "variants": {"nano_service_estimate_ms": 30},
    "b3": {"window_ms": 1000, "service_estimate_ms": 40, "allowance_ms": 200},
    "b4": {"service_estimate_ms": 40, "stale_ms": 80, "foreground_service_estimate_ms": 30, "margin_ms": 5},
    "foreground": {"deadline_ms": 100, "publish_interval_ms": 25, "in_flight_cap": 2, "state_port": 47600},
}


def free_port():
    with socket.socket() as sock:
        sock.bind((PI, 0))
        return sock.getsockname()[1]


def config_with(**requester):
    raw = copy.deepcopy(CONFIG)
    raw["requester"].update(requester)
    return raw


class Workspace:
    """A tiny pinned dataset and schedule that satisfy `profiling.load_jobs`."""

    def __init__(self, tmp, offsets_ms):
        self.root = Path(tmp)
        (self.root / "val2017").mkdir()
        (self.root / "annotations").mkdir()
        images, files = [], []
        for n in range(1, 4):
            buffer = BytesIO()
            Image.new("RGB", (16, 16), (n * 40, n * 20, n * 10)).save(buffer, "JPEG")
            data = buffer.getvalue()
            (self.root / "val2017" / f"{n}.jpg").write_bytes(data)
            images.append({"id": n, "file_name": f"{n}.jpg"})
            files.append({"id": n, "path": f"val2017/{n}.jpg", "sha256": hashlib.sha256(data).hexdigest()})
        annotation = json.dumps({"images": images}).encode()
        (self.root / "annotations" / "a.json").write_bytes(annotation)
        manifest = json.dumps({"annotation": {"path": "annotations/a.json",
                                              "sha256": hashlib.sha256(annotation).hexdigest()},
                               "image_base_url": "", "images": files}).encode()
        self.dataset = self.root / "dataset.json"
        self.dataset.write_bytes(manifest)
        jobs = [{"index": i, "offset_ns": off * 1_000_000, "observation_id": 1 + i % 3,
                 "jpeg_sha256": files[i % 3]["sha256"]} for i, off in enumerate(offsets_ms)]
        self.schedule = self.root / "schedule.json"
        self.schedule.write_text(json.dumps({"version": 1, "dataset_sha256": hashlib.sha256(manifest).hexdigest(),
                                             "seed": 0, "regime": "steady", "period_ms": 1, "jitter_ms": 0,
                                             "jobs": jobs}))


class RequesterLoopbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.helper_events = []

    def start_helper(self, port, config=None, plan=None, service_ms=0, run_hex=RUN_HEX):
        config = parse_config(json.dumps(config or CONFIG).encode())
        faults = (FaultInjector(parse_plan(json.dumps(plan).encode(), allow=True), "helper") if plan else None)
        gate = RunGate(bytes.fromhex(run_hex), Path(self.tmp.name) / "closed.txt")
        server = serve(FakeDetector(service_ms=service_ms), PI, port, PI, config.helper, config.shared, gate,
                       lambda event, **fields: self.helper_events.append((event, fields)), faults)
        self.addCleanup(lambda: server.stop(0).wait())
        return server

    def run_requester(self, mode, offsets_ms=(0, 30, 60), config=None, port=None, timeout=90, plan=None,
                      run_hex=RUN_HEX, policy=None, policy_config=None, extra=()):
        work = Workspace(Path(self.tmp.name), offsets_ms) if not hasattr(self, "work") else self.work
        self.work = work
        cfg = Path(self.tmp.name) / "config.json"
        cfg.write_text(json.dumps(config or CONFIG))
        command = [sys.executable, "-m", "fleetmesh", "--root", str(work.root), "requester", "--site", "workstation",
                   "--revision", "test", "--config", str(cfg), *self.route_args(mode, policy, policy_config), "--dataset", str(work.dataset),
                   "--schedule", str(work.schedule), "--run-id", run_hex, "--target-ip", PI, "--port",
                   str(port or free_port()), "--detector", "fake", "--allow-fault-injection",
                   "--transport-path", "loopback", "--start-delay-ms", "400"]
        command += list(extra)
        if plan:
            path = Path(self.tmp.name) / "pi-plan.json"
            path.write_text(json.dumps(plan))
            command += ["--fault-plan", str(path)]
        done = subprocess.run(command, capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, "PYTHONUTF8": "1"})
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        rows = [json.loads(line) for line in done.stdout.splitlines()]
        self.assertEqual([r["event_seq"] for r in rows], list(range(len(rows))))
        self.assertEqual((rows[0]["event_type"], rows[-1]["event_type"]), ("run_start", "run_end"))
        offers = [r["request_id"] for r in rows if r["event_type"] == "offer"]
        terminals = [r for r in rows if r["event_type"] == "app_terminal"]
        self.assertEqual(sorted(offers), sorted(t["request_id"] for t in terminals))
        self.assertEqual(len(set(offers)), len(offers))
        self.assertEqual(rows[-1]["outcome"], "completed")
        return rows, {t["request_id"]: t for t in terminals}

    def route_args(self, mode, policy, policy_config):
        if policy is None:
            return ["--mode", mode]
        path = Path(self.tmp.name) / "policy.json"
        path.write_text(json.dumps(policy_config or POLICY_CONFIG))
        return ["--policy", policy, "--policy-config", str(path)]

    def test_success_in_each_mode(self):
        wire_ids = set()
        for number, (mode, route) in enumerate((("local", "local"), ("remote", "remote"),
                                                ("remote-fallback", "remote")), start=1):
            run_hex = f"{number:02x}" * 16      # each run needs a fresh wire run ID and gate
            port = free_port()
            self.start_helper(port, run_hex=run_hex)
            rows, terminals = self.run_requester(mode, port=port, run_hex=run_hex)
            self.assertEqual(len(terminals), 3, mode)
            for terminal in terminals.values():
                self.assertEqual((terminal["reason"], terminal["winner_route"]), ("SUCCESS", route), mode)
            self.assertEqual((rows[0]["mode"], rows[0]["role"]), (mode, "requester"))
            if mode != "local":
                self.assertIs(rows[0]["channel_ready"], True)
                wire_ids |= {deterministic_request_id(run_hex, i) for i in range(3)}
        seen = {f["request_id"] for e, f in self.helper_events if e == "admission"}
        self.assertEqual(seen, wire_ids)

    def test_helper_fault_selected_by_deterministic_request_id(self):
        port = free_port()
        target = deterministic_request_id(RUN_HEX, 1)
        self.start_helper(port, plan={"faults": [{"hook": "fail_execution", "select": {"request_id": target}}]})
        rows, terminals = self.run_requester("remote", port=port)
        self.assertEqual(terminals[target]["reason"], "REMOTE_FAILED")
        self.assertEqual((terminals[target]["last_remote_status"], terminals[target]["last_remote_reason"]),
                         ("INTERNAL", "WORK_EXECUTION_FAILED"))
        self.assertEqual(sum(t["reason"] == "SUCCESS" for t in terminals.values()), 2)
        self.assertEqual(len([r for r in rows if r["event_type"] == "rpc_start" and r["request_id"] == target]), 1)

    def test_helper_absent_retry_waits_for_ready_then_falls_back_within_the_a8_slack(self):
        rows, terminals = self.run_requester("remote-fallback", offsets_ms=(0,), port=free_port())
        (terminal,) = terminals.values()
        ends = [r for r in rows if r["event_type"] == "rpc_end"]
        self.assertEqual([(r["attempt_number"], r["status"], r["status_source"]) for r in ends],
                         [(1, "UNAVAILABLE", "library"), (2, "DEADLINE_EXCEEDED", "library")])
        starts = {r["attempt_number"]: r for r in rows if r["event_type"] == "rpc_start"}
        self.assertEqual((starts[1]["wait_for_ready"], starts[2]["wait_for_ready"]), (False, True))
        self.assertLess(ends[0]["rpc_ns"], 500_000_000)                   # attempt 1 failed fast
        self.assertGreater(ends[1]["rpc_ns"], 500_000_000)                # attempt 2 waited to timeout_2
        self.assertEqual((terminal["reason"], terminal["winner_route"]), ("SUCCESS", "local"))
        self.assertTrue(terminal["retry_used"] and terminal["fallback_used"])
        self.assertEqual(terminal["last_remote_status"], "DEADLINE_EXCEEDED")
        self.assertEqual(len([r for r in rows if r["event_type"] == "rpc_start"]), 2)

    def test_tight_profile_gives_no_retry_and_fallback_infeasible(self):
        tight = config_with(deadline_ms=300, freshness_ms=300, local_service_estimate_ms=400,
                            remote_attempt_estimate_ms=400)
        rows, terminals = self.run_requester("remote-fallback", offsets_ms=(0,), port=free_port(), config=tight)
        (terminal,) = terminals.values()
        self.assertEqual(terminal["reason"], "FALLBACK_INFEASIBLE")
        self.assertEqual(len([r for r in rows if r["event_type"] == "rpc_start"]), 1)
        self.assertEqual([r["reason"] for r in rows if r["event_type"] == "placement" and r["phase"] == "retry"],
                         ["RETRY_NOT_FIT"])

    def test_overflow_keeps_exactly_one_terminal_per_offer(self):
        port = free_port()
        self.start_helper(port, service_ms=200)
        cfg = config_with(inflight_cap=1)
        rows, terminals = self.run_requester("remote", offsets_ms=(0, 5, 10), port=port, config=cfg)
        reasons = sorted(t["reason"] for t in terminals.values())
        self.assertEqual(reasons, ["REQUESTER_OVERFLOW", "REQUESTER_OVERFLOW", "SUCCESS"])

    def test_b2_moves_to_local_after_slow_replies(self):
        port = free_port()
        self.start_helper(port, service_ms=150)
        cfg = config_with(local_service_estimate_ms=50, remote_attempt_estimate_ms=20)    # local 55 ms, remote 25 ms
        rows, terminals = self.run_requester(None, offsets_ms=(0, 400, 800, 1200), port=port, config=cfg,
                                             policy="B2")
        initial = [r for r in rows if r["event_type"] == "placement" and r["phase"] == "initial"]
        self.assertEqual([r["decision"] for r in initial], ["remote", "local", "local", "local"])
        self.assertEqual([r["estimate_source"] for r in initial], ["missing", "recent", "recent", "recent"])
        self.assertGreater(initial[1]["remote_estimate_ns"], initial[1]["local_estimate_ns"])
        self.assertTrue(all(t["reason"] == "SUCCESS" for t in terminals.values()))
        self.assertEqual((rows[0]["mode"], rows[0]["policy"], rows[0]["guard"], rows[0]["local_model"]),
                         ("policy", "B2", "common", "tiny"))
        self.assertEqual(len([r for r in rows if r["event_type"] == "rpc_start"]), 1)

    def test_parallel_cancel_reaches_helper_as_call_cancelled(self):
        port = free_port()
        self.start_helper(port, service_ms=1000)        # the RPC reaches the helper well before the local win
        rows, terminals = self.run_requester(None, offsets_ms=(0,), port=port, policy="par-nano",
                                             extra=("--fake-service-ms", "250"))
        (terminal,) = terminals.values()
        self.assertEqual((terminal["reason"], terminal["winner_route"], terminal["winner_model"]),
                         ("SUCCESS", "local", "nano"))
        self.assertEqual(terminal["winner_model_manifest_sha256"], NANO_MANIFEST_DIGEST.hex())
        (end,) = [r for r in rows if r["event_type"] == "rpc_end"]
        self.assertEqual((end["status"], end["status_source"], end["requester_cancelled"]),
                         ("CANCELLED", "library", True))
        self.assertEqual(len([r for r in rows if r["event_type"] == "rpc_start"]), 1)
        self.assertEqual(rows[0]["local_model"], "nano")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not any(
                f.get("failure_reason") == "CALL_CANCELLED" for _, f in self.helper_events):
            time.sleep(0.05)
        self.assertTrue(any(f.get("failure_reason") == "CALL_CANCELLED" for _, f in self.helper_events),
                        self.helper_events)


if __name__ == "__main__":
    unittest.main()
