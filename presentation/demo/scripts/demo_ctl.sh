#!/usr/bin/env bash
# Laptop-side control of the whole board side of the demo (Git Bash). Source nothing: this sources env.sh.
#   scripts/demo_ctl.sh deploy | tunnels | up | status | down
# Telemetry reaches the dashboard through ssh reverse tunnels the laptop opens (-R 9100): the laptop needs
# no inbound firewall rule. Start the dashboard server first (python server.py), then `up`.
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
. "$HERE/scripts/env.sh"
RUN="${DEMO_RUN_DIR:-$HOME/.fleetmesh-demo-run}"; mkdir -p "$RUN"
OPTS=(-F NUL -o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=5 -o ServerAliveCountMax=3
      -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o IdentitiesOnly=yes -i "$DEMO_SSH_KEY" -b "$DEMO_SSH_BIND")
target() { case $1 in pi) echo "$PI_SSH" "$PI_HOSTKEY_ALIAS";; jetson) echo "$JETSON_SSH" "$JETSON_HOSTKEY_ALIAS";; esac; }
bs() { local site=$1; shift; read -r t a < <(target "$site"); timeout "${T:-90}" "$DEMO_SSH_BIN" "${OPTS[@]}" -o "HostKeyAlias=$a" "$t" "$@"; }
LINK="export JETSON_IP=$JETSON_LINK_IP PI_IP=$PI_LINK_IP;"   # direct-link addresses for the board scripts, from env.local.sh
killwin() { local pid=$1; [ -r "/proc/$pid/winpid" ] && taskkill //F //PID "$(cat /proc/$pid/winpid)" >/dev/null 2>&1; kill "$pid" 2>/dev/null; true; }

deploy() {
  for s in pi jetson; do
    ( cd "$HERE" && tar -cf - common.py requester.py stats_agent.py board ) | bs "$s" 'mkdir -p ~/fleetmesh-demo && tar -xf - -C ~/fleetmesh-demo && chmod +x ~/fleetmesh-demo/board/*.sh' && echo "deployed $s"
  done
}
tunnels() {
  for s in pi jetson; do
    if [ -f "$RUN/tunnel-$s.pid" ] && kill -0 "$(cat "$RUN/tunnel-$s.pid")" 2>/dev/null; then echo "tunnel $s already up"; continue; fi
    read -r t a < <(target "$s")
    nohup "$DEMO_SSH_BIN" "${OPTS[@]}" -o "HostKeyAlias=$a" -o ExitOnForwardFailure=yes -N -R 127.0.0.1:9100:127.0.0.1:9100 "$t" \
      > "$RUN/tunnel-$s.log" 2>&1 < /dev/null &
    echo $! > "$RUN/tunnel-$s.pid"; sleep 2
    kill -0 "$(cat "$RUN/tunnel-$s.pid")" 2>/dev/null && echo "tunnel $s up" || { echo "tunnel $s FAILED"; cat "$RUN/tunnel-$s.log"; }
  done
}
up() {
  tunnels
  echo "--- jetson helper (warmup, waits for ready)"; T=150 bs jetson "$LINK bash ~/fleetmesh-demo/board/jetson_helper.sh restart" || return 1
  echo "--- jetson stats agent"
  bs jetson "$LINK"' cd ~/fleetmesh-demo && pkill -f "[s]tats_agent.py --role jetson"; setsid nohup bash board/jetson_agent.sh > agent.log 2>&1 < /dev/null & sleep 1; echo started'
  echo "--- pi requester + stats agent"
  bs pi "$LINK"' cd ~/fleetmesh-demo && pkill -f "[r]equester.py --root"; pkill -f "[s]tats_agent.py --role pi"
         [ -f requester-events.jsonl ] && mv requester-events.jsonl "requester-events.$(date +%Y%m%dT%H%M%S).jsonl"   # archive, never delete
         DEADLINE_MS=${DEADLINE_MS:-200} RATE=${RATE:-6} POLICY=${POLICY:-FALLBACK} setsid nohup bash board/pi_start.sh > pi.log 2>&1 < /dev/null & sleep 2; echo started'
  status
}
status() {
  for s in jetson pi; do echo "--- $s"; bs "$s" 'ps -eo pid,etime,pcpu,rss,args | grep -E "[f]leetmesh .*helper|[s]tats_agent|[r]equester.py" | cut -c1-120; ss -ltn | grep -c ":50051 " ; true'; done
  for s in pi jetson; do [ -f "$RUN/tunnel-$s.pid" ] && kill -0 "$(cat "$RUN/tunnel-$s.pid")" 2>/dev/null && echo "tunnel $s up" || echo "tunnel $s down"; done
}
down() {
  bs pi 'pkill -f "[r]equester.py --root"; pkill -f "[s]tats_agent.py --role pi"; pkill -f "[p]i_start.sh"; sleep 1; ps -eo pid,args | grep -E "[r]equester|[s]tats_agent" ; true'
  bs jetson "$LINK"' bash ~/fleetmesh-demo/board/jetson_helper.sh stop; pkill -f "[s]tats_agent.py --role jetson"; pkill -f "[j]etson_agent.sh"; pkill -x tegrastats; sleep 1; ps -eo pid,args | grep -E "[s]tats_agent|[t]egrastats|[f]leetmesh .*helper"; ss -ltn | grep ":50051 "; true'
  for s in pi jetson; do [ -f "$RUN/tunnel-$s.pid" ] && killwin "$(cat "$RUN/tunnel-$s.pid")"; rm -f "$RUN/tunnel-$s.pid"; done
  echo "down: boards stopped, tunnels closed"
}
case "${1:-}" in deploy) deploy;; tunnels) tunnels;; up) up;; status) status;; down) down;; *) echo "usage: $0 deploy|tunnels|up|status|down" >&2; exit 2;; esac
