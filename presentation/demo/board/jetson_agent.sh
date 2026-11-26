#!/usr/bin/env bash
# Jetson: forward GPU/CPU/temperature stats and helper events to the laptop (read-only, no sudo).
set -euo pipefail
DEMO_DIR="${DEMO_DIR:-$HOME/fleetmesh-demo}"
: "${LAPTOP_MGMT:?laptop management IP}"
exec python3 "$DEMO_DIR/stats_agent.py" --role jetson --telemetry "tcp://$LAPTOP_MGMT:${INGEST_PORT:-9100}" \
  --tail "$DEMO_DIR/helper.jsonl"
