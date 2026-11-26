#!/usr/bin/env bash
# Pi: stats agent plus the demo requester. DEMO PROTOTYPE OF THE FALLBACK IDEA, not the Week 2 runtime.
# Run later, when the boards are free. The requester idles until the dashboard sends "start".
set -euo pipefail
DEMO_DIR="${DEMO_DIR:-$HOME/fleetmesh-demo}"
FM_DIR="${FM_DIR:-$HOME/fleetmesh}"
VENV="${VENV:-$FM_DIR/.venv}"                       # CPU venv with the fleetmesh package installed
: "${JETSON_IP:?link address of the Jetson}" "${LAPTOP_MGMT:?laptop management IP}"
PORT="${PORT:-50051}"
URL="tcp://$LAPTOP_MGMT:${INGEST_PORT:-9100}"
python3 "$DEMO_DIR/stats_agent.py" --role pi --telemetry "$URL" &
AGENT=$!; trap 'kill $AGENT 2>/dev/null' EXIT
cd "$DEMO_DIR"
"$VENV/bin/python" requester.py --root "$FM_DIR/artifacts" --jetson-ip "$JETSON_IP" --port "$PORT" \
  --telemetry "$URL" --threads "${PI_THREADS:-4}" --deadline-ms "${DEADLINE_MS:-400}" \
  --events-file "$DEMO_DIR/requester-events.jsonl"
