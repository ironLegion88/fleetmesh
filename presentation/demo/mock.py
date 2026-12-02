"""Simulated requester + helper + board stats, so the dashboard works with no boards.

Obeys the same control state as the live path (running, rate, policy, deadline,
helper_alive). Numbers are invented but shaped like the measured picture: Pi CPU
Tiny is slow, Jetson CUDA plus Ethernet is fast, a dead helper fails fast.
Events are labelled source "mock-pi" / "mock-jetson".
"""
import asyncio
import random
import time
from time import monotonic_ns

MS = 1_000_000


class MockSource:
    def __init__(self, hub, seed=None):
        self.hub = hub
        self.rng = random.Random(seed)
        self.seq = 0
        self.local_busy = 0
        self.remote_busy = 0
        self.temps = {"pi": 52.0, "jetson": 48.0}

    async def run(self):
        await asyncio.gather(self._requests(), self._stats())

    async def _requests(self):
        while True:
            s = self.hub.state
            if s["mode"] != "mock" or not s["running"]:
                await asyncio.sleep(0.1)
                continue
            asyncio.create_task(self._one(self.seq, s["policy"], s["deadline_ms"], s["helper_alive"]))
            self.seq += 1
            await asyncio.sleep(1.0 / max(s["rate"], 0.1))

    async def _one(self, seq, policy, deadline_ms, helper_alive):
        r = self.rng
        arrival = monotonic_ns()
        local_est = 230.0
        spent = 0.0
        attempt, route, reason, detections = {"status": "NOT_ATTEMPTED"}, "failed", None, r.randint(0, 9)
        # Queueing proxy: concurrent local work slows the Pi.
        local_ms = lambda: max(60.0, r.gauss(210, 25)) * (1 + 0.25 * self.local_busy)
        if policy in ("REMOTE", "FALLBACK"):
            usable = deadline_ms - (local_est if policy == "FALLBACK" else 0.0)
            if usable < 15:
                attempt, reason = {"status": "SKIPPED_BUDGET", "remaining_ms": deadline_ms}, "budget"
            elif not helper_alive:
                spent = r.uniform(2, 6)
                attempt = {"status": "UNAVAILABLE", "rpc_ms": round(spent, 2), "timeout_ms": usable}
                reason = "unavailable"
                await asyncio.sleep(spent / 1000)
            else:
                self.remote_busy += 1
                rpc = max(12.0, r.gauss(46, 8)) * (1 + 0.15 * self.remote_busy)
                if r.random() < 0.04:
                    rpc = usable + 50  # occasional stall
                wait = min(rpc, usable)
                handler_ms = round(max(8.0, rpc - 6), 2)
                await asyncio.sleep(wait / 1000)
                self.remote_busy -= 1
                spent = wait
                if rpc <= usable:
                    attempt = {"status": "OK", "rpc_ms": round(rpc, 2), "timeout_ms": round(usable, 1)}
                    route = "remote"
                    if self.hub.state["mode"] == "mock":
                        await self.hub.publish("helper", {"source": "mock-jetson", "event": "attempt",
                                                          "status": "OK", "failure_reason": None, "service_ms": handler_ms - 2,
                                                          "onnx_ms": round(handler_ms * 0.7, 2),
                                                          "handler_ms": handler_ms, "detections": detections,
                                                          "t_enter_ns": arrival})
                else:
                    attempt = {"status": "DEADLINE_EXCEEDED", "rpc_ms": round(wait, 2), "timeout_ms": round(usable, 1)}
                    reason = "deadline_exceeded"
        if policy == "LOCAL" or (policy == "FALLBACK" and route != "remote"):
            self.local_busy += 1
            await asyncio.sleep(local_ms() / 1000)
            self.local_busy -= 1
            route = "local" if policy == "LOCAL" else "local_fallback"
        if self.hub.state["mode"] != "mock":
            return  # a replay or live switch happened while this request was in flight
        done = monotonic_ns()
        latency = (done - arrival) / MS
        await self.hub.publish("request", {
            "source": "mock-pi", "prototype": "DEMO_FALLBACK_PROTOTYPE", "seq": seq, "image_id": 139 + seq % 8,
            "policy": policy, "route": route, "remote_attempt": attempt, "fallback_reason": reason,
            "latency_ms": round(latency, 2), "deadline_ms": deadline_ms,
            "deadline_met": route != "failed" and latency <= deadline_ms, "detections": detections,
            "t_arrival_ns": arrival, "t_done_ns": done, "clock": "requester_monotonic_ns"})

    async def _stats(self):
        while True:
            await asyncio.sleep(1.0)
            s = self.hub.state
            if s["mode"] != "mock":
                continue
            r = self.rng
            rate = s["rate"] if s["running"] else 0.0
            local_share = {"LOCAL": 1.0, "FALLBACK": 0.15 if s["helper_alive"] else 1.0, "REMOTE": 0.02}[s["policy"]]
            remote_share = 0.0 if not s["helper_alive"] or s["policy"] == "LOCAL" else 1.0
            pi_cpu = min(99.0, 6 + rate * local_share * 22 + r.uniform(-3, 3))
            gpu = min(99.0, (4 + rate * remote_share * 9 + r.uniform(-2, 2)) if s["helper_alive"] else 0.0)
            jet_cpu = min(99.0, (5 + rate * remote_share * 6 + r.uniform(-2, 2)) if s["helper_alive"] else 2.0)
            self.temps["pi"] += (44 + pi_cpu * 0.4 - self.temps["pi"]) * 0.05
            self.temps["jetson"] += (42 + gpu * 0.25 - self.temps["jetson"]) * 0.05
            await self.hub.publish("stats", {"source": "mock-pi", "cpu_pct": round(pi_cpu, 1), "mem_pct": 31.0,
                                             "temp_c": round(self.temps["pi"], 1), "gpu_pct": None,
                                             "t_mono_ns": monotonic_ns()})
            await self.hub.publish("stats", {"source": "mock-jetson", "cpu_pct": round(jet_cpu, 1), "mem_pct": 44.0,
                                             "temp_c": round(self.temps["jetson"], 1), "gpu_pct": round(gpu, 1),
                                             "t_mono_ns": monotonic_ns()})
