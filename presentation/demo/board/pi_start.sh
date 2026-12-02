#!/usr/bin/env bash
# Pi: stats agent plus the demo requester. SIMPLIFIED DEMO REQUESTER (real boards, not the tested runtime).
# The requester idles until the dashboard sends "start". Telemetry goes through the laptop's ssh reverse tunnel.
set -euo pipefail
. "$(dirname "$0")/env.sh"
VENV="${VENV:-$HANDOFF/.venv}"                       # CPU venv, onnxruntime 1.22.0, fleetmesh c0c22b3
URL="${TELEMETRY:-tcp://127.0.0.1:9100}"
python3 "$DEMO_DIR/stats_agent.py" --role pi --telemetry "$URL" &
AGENT=$!; trap 'kill $AGENT 2>/dev/null' EXIT
cd "$DEMO_DIR"
"$VENV/bin/python" -B requester.py --root "$ASSETS" --dataset "$DATASET" --jetson-ip "$JETSON_IP" --port "${PORT:-50051}" \
  --telemetry "$URL" --threads "${PI_THREADS:-4}" --deadline-ms "${DEADLINE_MS:-400}" \
  --local-est-ms "${LOCAL_EST_MS:-120}" --rate "${RATE:-2}" --policy "${POLICY:-FALLBACK}" \
  --events-file "$DEMO_DIR/requester-events.jsonl"
