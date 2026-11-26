#!/usr/bin/env bash
# Jetson: start/stop/restart the fleetmesh helper (CUDA first, CPU second) for the live demo.
# Run later, when the boards are free. Needs no sudo. Output goes to $DEMO_DIR/helper.jsonl, which
# stats_agent.py tails. Same flags as docs/testbed-setup.md; set the variables below.
set -euo pipefail
DEMO_DIR="${DEMO_DIR:-$HOME/fleetmesh-demo}"
FM_DIR="${FM_DIR:-$HOME/fleetmesh}"                 # checkout with artifacts/
VENV="${VENV:-$FM_DIR/.venv-accel}"                  # accelerator venv (onnxruntime-gpu 1.32.0)
: "${JETSON_IP:?}" "${PI_IP:?}"
PORT="${PORT:-50051}"; WORKERS="${WORKERS:-2}"; THREADS="${JETSON_THREADS:-2}"
MAX_JPEG_BYTES="${MAX_JPEG_BYTES:-2000000}"; MAX_PIXELS="${MAX_PIXELS:-2000000}"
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
  cd "$FM_DIR"
  nohup "$VENV/bin/python" -m fleetmesh --root "$FM_DIR/artifacts" helper --site jetson --revision demo \
    --bind "$JETSON_IP" --port "$PORT" --pi-ip "$PI_IP" \
    --provider CUDAExecutionProvider --provider CPUExecutionProvider --intra-op-threads "$THREADS" \
    --max-jpeg-bytes "$MAX_JPEG_BYTES" --max-pixels "$MAX_PIXELS" --workers "$WORKERS" \
    --warmup 5 --warmup-dataset "$FM_DIR/manifests/coco-val2017-smoke.json" \
    > "$DEMO_DIR/helper.jsonl" 2> "$DEMO_DIR/helper.err" < /dev/null &
  echo $! > "$PIDFILE"
}
case "${1:-}" in
  start|restart) start ;;
  stop) stop ;;
  *) echo "usage: $0 start|stop|restart" >&2; exit 2 ;;
esac
