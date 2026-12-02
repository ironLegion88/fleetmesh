"""Read-only board agent: ~1 Hz CPU / GPU / temperature stats and optional helper-log tail.

Runs on the Pi (--role pi) or the Jetson (--role jetson). Stdlib only, no sudo.
GPU load on the Jetson comes from `tegrastats` (read-only, falls back to sysfs);
no jtop. With --tail FILE it follows the helper's JSONL output (the file the
helper stdout is redirected to) and forwards helper_ready / helper_attempt /
helper_stopped events as kind "helper". Timestamps in helper events are the
Jetson's own monotonic clock and are not comparable with the Pi's.

  python stats_agent.py --role jetson --telemetry tcp://LAPTOP:9100 --tail ~/demo/helper.jsonl
"""
import argparse
import glob
import json
import os
import re
import subprocess
import threading
import time

from common import Telemetry

MS = 1_000_000


def read_cpu_times():
    try:
        with open("/proc/stat") as f:
            parts = f.readline().split()[1:]
        values = list(map(int, parts))
        return sum(values), values[3] + (values[4] if len(values) > 4 else 0)
    except (OSError, ValueError, IndexError):
        return None


def mem_used_pct():
    try:
        info = {}
        with open("/proc/meminfo") as f:
            for line in f:
                key, value = line.split(":")
                info[key] = int(value.split()[0])
        return round(100 * (1 - info["MemAvailable"] / info["MemTotal"]), 1)
    except (OSError, KeyError, ValueError):
        return None


def max_temp_c():
    temps = []
    for path in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            with open(path) as f:
                temps.append(int(f.read().strip()) / 1000.0)
        except (OSError, ValueError):
            pass
    return round(max(temps), 1) if temps else None


def sysfs_gpu_pct():
    for path in glob.glob("/sys/devices/platform/*gpu*/load") + glob.glob("/sys/devices/gpu.0/load"):
        try:
            with open(path) as f:
                return round(int(f.read().strip()) / 10.0, 1)
        except (OSError, ValueError):
            pass
    return None


TEGRA_GPU = re.compile(r"GR3D_FREQ (\d+)%")
TEGRA_TEMP = re.compile(r"(\w+)@(-?[\d.]+)C")
TEGRA_CPU = re.compile(r"CPU \[([^\]]*)\]")


def parse_tegrastats(line):
    """Pull GPU %, mean CPU % and temperatures from one tegrastats line."""
    out = {}
    m = TEGRA_GPU.search(line)
    if m:
        out["gpu_pct"] = float(m.group(1))
    m = TEGRA_CPU.search(line)
    if m:
        loads = [int(x.split("%")[0]) for x in m.group(1).split(",") if "%" in x]
        if loads:
            out["cpu_pct"] = round(sum(loads) / len(loads), 1)
    temps = {k: float(v) for k, v in TEGRA_TEMP.findall(line)}
    if temps:
        out["temps_c"] = temps
        out["temp_c"] = max(temps.values())
    return out


class TegraStats:
    def __init__(self):
        self.latest, self.proc = {}, None
        try:
            self.proc = subprocess.Popen(["tegrastats", "--interval", "1000"], stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, text=True)
            threading.Thread(target=self._read, daemon=True).start()
        except OSError:
            self.proc = None

    def _read(self):
        for line in self.proc.stdout:
            self.latest = parse_tegrastats(line)

    def close(self):
        if self.proc:
            self.proc.terminate()


def helper_event(record):
    """Reduce a fleetmesh helper JSONL record to the dashboard's helper event, or None."""
    kind = record.get("event")
    if kind == "helper_ready":
        return {"event": "ready", "providers": record.get("session_providers"), "workers": record.get("workers"),
                "port": record.get("port")}
    if kind == "helper_stopped":
        return {"event": "stopped", "attempt_count": record.get("attempt_count")}
    if kind == "helper_attempt":
        out = {"event": "attempt", "status": record.get("status"),
               "failure_reason": record.get("failure_reason"),
               "service_ms": round(record["service_ns"] / MS, 2) if "service_ns" in record else None,
               "onnx_ms": round(record["onnx_ns"] / MS, 2) if "onnx_ns" in record else None,
               "handler_ms": round((record["end_ns"] - record["enter_ns"]) / MS, 2)
               if "end_ns" in record and "enter_ns" in record else None,
               "detections": record.get("detection_count"), "jpeg_bytes": record.get("jpeg_bytes"),
               "t_enter_ns": record.get("enter_ns")}
        return out
    return None


def tail_helper(path, emit, stop):
    """Follow a JSONL file; reopen when the helper is restarted and the file is truncated."""
    position, inode = 0, None
    while not stop.is_set():
        try:
            stat = os.stat(path)
        except OSError:
            stop.wait(0.5)
            continue
        if inode != stat.st_ino or stat.st_size < position:
            position, inode = (0, stat.st_ino)  # new or truncated file: read from the start
        if stat.st_size > position:
            with open(path, "rb") as f:
                f.seek(position)
                data = f.read()
            complete = data.rfind(b"\n") + 1
            position += complete
            for line in data[:complete].splitlines():
                try:
                    event = helper_event(json.loads(line))
                except ValueError:
                    continue
                if event:
                    emit({"kind": "helper", "source": "jetson"} | event)
        stop.wait(0.2)


def main():
    p = argparse.ArgumentParser(description="read-only stats and helper-log forwarder")
    p.add_argument("--role", choices=("pi", "jetson"), required=True)
    p.add_argument("--telemetry", required=True, help="tcp://host:port or http://host:port/ingest")
    p.add_argument("--tail", help="helper JSONL file to follow (Jetson)")
    p.add_argument("--interval", type=float, default=1.0)
    args = p.parse_args()

    telemetry = Telemetry(args.telemetry, hello={"kind": "hello", "source": args.role, "role": "stats"})
    stop = threading.Event()
    if args.tail:
        threading.Thread(target=tail_helper, args=(args.tail, telemetry.send, stop), daemon=True).start()
    tegra = TegraStats() if args.role == "jetson" else None
    previous = read_cpu_times()
    try:
        while True:
            time.sleep(args.interval)
            current = read_cpu_times()
            cpu = None
            if previous and current and current[0] > previous[0]:
                cpu = round(100 * (1 - (current[1] - previous[1]) / (current[0] - previous[0])), 1)
            previous = current
            stats = {"cpu_pct": cpu, "mem_pct": mem_used_pct(), "temp_c": max_temp_c(), "gpu_pct": None}
            if tegra:
                latest = dict(tegra.latest)
                stats["gpu_pct"] = latest.get("gpu_pct", sysfs_gpu_pct())
                if "temps_c" in latest:
                    stats["temps_c"] = latest["temps_c"]
                if stats["temp_c"] is None:
                    stats["temp_c"] = latest.get("temp_c")
            telemetry.send({"kind": "stats", "source": args.role, "t_mono_ns": time.monotonic_ns()} | stats)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        if tegra:
            tegra.close()
        telemetry.close()


if __name__ == "__main__":
    main()
