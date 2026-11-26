"""Recording command: save a live (or mock) dashboard session to a JSONL file.

  python record.py --out recordings/rehearsal1.jsonl --seconds 120
Connects to the server's WebSocket as an ordinary client and writes every message
with an `rts` offset (seconds since recording start) so replay can pace it.
Equivalent server-side switch: POST /api/record/start and /api/record/stop.
"""
import argparse
import asyncio
import json
import time

import websockets


async def record(url, out, seconds):
    start = time.time()
    count = 0
    async with websockets.connect(url) as ws, open(out, "w", encoding="utf-8") as f:
        try:
            while seconds is None or time.time() - start < seconds:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                msg = json.loads(raw)
                if msg.get("type") == "hello":
                    continue
                f.write(json.dumps(msg | {"rts": round(msg["ts"] - start, 4)}) + "\n")
                count += 1
        except (KeyboardInterrupt, asyncio.CancelledError):
            pass
    return count


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="ws://localhost:8000/ws")
    p.add_argument("--out", required=True)
    p.add_argument("--seconds", type=float)
    a = p.parse_args()
    try:
        print(f"recorded {asyncio.run(record(a.url, a.out, a.seconds))} messages to {a.out}")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
