#!/usr/bin/env bash
# Jetson: forward GPU/CPU/temperature stats and helper events to the dashboard (read-only, no sudo).
# TELEMETRY defaults to the laptop's ssh reverse tunnel (scripts/demo_ctl.sh tunnels), no inbound laptop port needed.
set -euo pipefail
. "$(dirname "$0")/env.sh"
exec python3 "$DEMO_DIR/stats_agent.py" --role jetson --telemetry "${TELEMETRY:-tcp://127.0.0.1:9100}" \
  --tail "$DEMO_DIR/helper.jsonl"
