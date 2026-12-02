#!/usr/bin/env bash
# Jetson: start/stop/restart the fleetmesh helper (CUDA first, CPU second) for the live demo. No sudo.
# start/restart return only after the helper has warmed up and logged helper_ready (or fail after 90 s).
# Output goes to $DEMO_DIR/helper.jsonl, which stats_agent.py tails.
set -euo pipefail
. "$(dirname "$0")/env.sh"
VENV="${VENV:-$HOME/fleetmesh-accel/venv-1.32.0}"     # onnxruntime-gpu 1.32.0 (CUDA), fleetmesh c0c22b3
PORT="${PORT:-50051}"; WORKERS="${WORKERS:-2}"; THREADS="${JETSON_THREADS:-2}"; WARMUP="${WARMUP:-5}"
PIDFILE="$DEMO_DIR/helper.pid"
stop() {
  if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then
    kill -TERM "$(cat "$PIDFILE")"
    for _ in $(seq 50); do kill -0 "$(cat "$PIDFILE")" 2>/dev/null || break; sleep 0.1; done
    kill -KILL "$(cat "$PIDFILE")" 2>/dev/null || true
  fi
  rm -f "$PIDFILE"
}
start() {
  stop
  stamp=$(date +%Y%m%dT%H%M%S)   # archive the previous helper log instead of truncating it
  for f in helper.jsonl helper.err; do [ -s "$DEMO_DIR/$f" ] && mv "$DEMO_DIR/$f" "$DEMO_DIR/$f.$stamp"; done
  cd "$HANDOFF"
  setsid nohup "$VENV/bin/python" -B -m fleetmesh --root "$ASSETS" helper --site jetson --revision demo \
    --bind "$JETSON_IP" --port "$PORT" --pi-ip "$PI_IP" \
    --provider CUDAExecutionProvider --provider CPUExecutionProvider --intra-op-threads "$THREADS" \
    --max-jpeg-bytes 2097152 --max-pixels 4194304 --workers "$WORKERS" \
    --warmup "$WARMUP" --warmup-dataset "$DATASET" \
    > "$DEMO_DIR/helper.jsonl" 2> "$DEMO_DIR/helper.err" < /dev/null &
  echo $! > "$PIDFILE"
  for _ in $(seq 90); do
    grep -q '"helper_ready"' "$DEMO_DIR/helper.jsonl" 2>/dev/null && { echo "helper ready pid $(cat "$PIDFILE")"; return 0; }
    kill -0 "$(cat "$PIDFILE")" 2>/dev/null || { echo "helper exited"; tail -n 5 "$DEMO_DIR/helper.err"; return 1; }
    sleep 1
  done
  echo "helper not ready in 90 s"; return 1
}
case "${1:-}" in
  start|restart) start ;;
  stop) stop; echo "helper stopped" ;;
  status) if [ -f "$PIDFILE" ] && kill -0 "$(cat "$PIDFILE")" 2>/dev/null; then echo "helper up pid $(cat "$PIDFILE")"; else echo "helper down"; fi ;;
  *) echo "usage: $0 start|stop|restart|status" >&2; exit 2 ;;
esac
