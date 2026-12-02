"""Workstation-only end-to-end tests (no boards): python -m unittest discover tests  (from demo/, in the venv)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

import websockets.sync.client as wsc

DEMO = Path(__file__).resolve().parent.parent
PY = sys.executable
HTTP, INGEST, GRPC = 18000, 19100, 50991


def post(path, body=None):
    req = urllib.request.Request(f"http://127.0.0.1:{HTTP}{path}", method="POST",
                                 data=json.dumps(body or {}).encode(), headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=10).read())


def collect(seconds, types=None):
    out = []
    with wsc.connect(f"ws://127.0.0.1:{HTTP}/ws") as ws:
        end = time.time() + seconds
        while time.time() < end:
            try:
                m = json.loads(ws.recv(timeout=0.5))
            except TimeoutError:
                continue
            if types is None or m["type"] in types:
                out.append(m)
    return out


class Server:
    def __init__(self, *args, env=None):
        self.args, self.env = args, env

    def __enter__(self):
        self.p = subprocess.Popen([PY, "server.py", "--port", str(HTTP), "--ingest-port", str(INGEST),
                                   "--host", "127.0.0.1", *self.args], cwd=DEMO, env=self.env)
        for _ in range(50):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{HTTP}/api/state", timeout=1)
                return self
            except OSError:
                time.sleep(0.2)
        raise RuntimeError("server did not start")

    def __exit__(self, *exc):
        self.p.terminate()
        self.p.wait(10)


class MockAndReplay(unittest.TestCase):
    def test_mock_controls_record_replay(self):
        name = "unittest-rec.jsonl"
        with Server("--mock"):
            post("/api/rate", {"rate": 8})
            post("/api/policy", {"policy": "FALLBACK"})
            post("/api/record/start", {"name": name})
            post("/api/stream/start")
            time.sleep(1.5)
            post("/api/helper/kill")
            time.sleep(2.5)
            events = collect(1.5, {"request", "stats"})
            post("/api/helper/restart")
            time.sleep(1.5)
            post("/api/stream/stop")
            post("/api/record/stop")
            requests = [m for m in events if m["type"] == "request"]
            self.assertTrue(requests)
            self.assertTrue(all(m["route"] == "local_fallback" for m in requests if m["remote_attempt"]["status"] == "UNAVAILABLE"))
            self.assertTrue(any(m["type"] == "stats" and m["source"] == "mock-jetson" for m in events))
            self.assertEqual(post("/api/policy", {"policy": "LOCAL"})["policy"], "LOCAL")
            rec = DEMO / "recordings" / name
            lines = [json.loads(x) for x in rec.read_text().splitlines()]
            self.assertTrue(any(m["type"] == "request" for m in lines))
            self.assertIn("rts", lines[0])
            started = time.time()
            post("/api/replay/start", {"file": name, "speed": 4})
            replayed = collect(4, {"request"})
            self.assertTrue(replayed and all(m.get("replay") for m in replayed))
            self.assertLess(time.time() - started, 12)
            with self.assertRaises(urllib.error.HTTPError):
                post("/api/stream/start")  # 409 during replay
            post("/api/replay/stop")
        rec.unlink()


class LiveLoopback(unittest.TestCase):
    def test_live_fallback_with_fake_helper(self):
        with tempfile.TemporaryDirectory() as tmp:
            pidfile = Path(tmp) / "pid"
            helper_cmd = [PY, "fake_helper.py", "--port", str(GRPC)]
            kill_cmd = f'"{PY}" -c "import os,signal;os.kill(int(open(r\'{pidfile}\').read()),signal.SIGTERM)"'
            env = os.environ | {"DEMO_HELPER_KILL_CMD": kill_cmd}
            helper = subprocess.Popen(helper_cmd, cwd=DEMO, stdout=subprocess.DEVNULL)
            pidfile.write_text(str(helper.pid))
            time.sleep(3)
            with Server(env=env):
                req = subprocess.Popen([PY, "requester.py", "--fake", "--port", str(GRPC), "--telemetry",
                                        f"tcp://127.0.0.1:{INGEST}", "--fake-local-ms", "100", "--local-est-ms", "100",
                                        "--deadline-ms", "400"], cwd=DEMO)
                try:
                    time.sleep(2)
                    post("/api/rate", {"rate": 5})
                    post("/api/policy", {"policy": "FALLBACK"})
                    post("/api/stream/start")
                    time.sleep(1.5)
                    first = collect(2, {"request"})
                    self.assertTrue(first)
                    self.assertTrue(all(m["route"] == "remote" and m["deadline_met"] for m in first), first[:1])
                    try:
                        post("/api/helper/kill")
                    except Exception:
                        pass
                    helper.wait(10)
                    time.sleep(1)
                    after = collect(3, {"request"})
                    self.assertTrue(after)
                    late = after[-3:]
                    self.assertTrue(all(m["route"] == "local_fallback" and m["deadline_met"] for m in late), late)
                    self.assertFalse(post("/api/stream/stop")["running"])
                    post("/api/policy", {"policy": "LOCAL"})
                    post("/api/stream/start")
                    time.sleep(2)
                    loc = collect(2, {"request"})
                    self.assertTrue(loc and all(m["route"] == "local" and m["remote_attempt"]["status"] == "NOT_ATTEMPTED"
                                                for m in loc[-2:]))
                finally:
                    req.terminate()
                    req.wait(10)
                    if helper.poll() is None:
                        helper.terminate()


class StatsParsing(unittest.TestCase):
    def test_tegrastats_and_helper_events(self):
        sys.path.insert(0, str(DEMO))
        from stats_agent import helper_event, parse_tegrastats
        line = ("11-27-2026 10:00:00 RAM 2000/7600MB CPU [10%@1510,20%@1510,off,off,5%@1510,5%@1510] "
                "GR3D_FREQ 37% cpu@45.5C gpu@41.2C soc2@40C")
        parsed = parse_tegrastats(line)
        self.assertEqual(parsed["gpu_pct"], 37.0)
        self.assertEqual(parsed["cpu_pct"], 10.0)
        self.assertEqual(parsed["temp_c"], 45.5)
        event = helper_event({"event": "helper_attempt", "status": "OK", "service_ns": 5_000_000,
                              "enter_ns": 1, "end_ns": 7_000_001, "detection_count": 3})
        self.assertEqual((event["service_ms"], event["handler_ms"], event["detections"]), (5.0, 7.0, 3))
        self.assertIsNone(helper_event({"event": "run"}))


if __name__ == "__main__":
    unittest.main()
