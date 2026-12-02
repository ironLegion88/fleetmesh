"""Workstation stand-in for the Jetson helper: real fleetmesh gRPC server, stub detector.
Loopback only; used for tests and for rehearsing without boards."""
import argparse
import json
import time

from fleetmesh.rpc import serve
from requester import FakeDetector


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=50051)
    p.add_argument("--service-ms", type=float, default=40.0)
    args = p.parse_args()
    server = serve(FakeDetector(args.service_ms), "127.0.0.1", args.port, "127.0.0.1", 2_000_000, 2_000_000, 4,
                   lambda record: print(json.dumps(record), flush=True))
    print(json.dumps({"event": "helper_ready", "port": args.port, "fake": True}), flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.stop(None).wait()


if __name__ == "__main__":
    main()
