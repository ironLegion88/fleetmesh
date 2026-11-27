#!/usr/bin/env bash
# Laptop-side helper kill/restart for the dashboard server (DEMO ONLY). Key-based ssh; never put a
# password in this file or on a command line. Source scripts/env.sh first (or set JETSON_SSH yourself).
#   scripts/helper_ctl.sh kill|restart|status
set -euo pipefail
: "${JETSON_SSH:?set JETSON_SSH (or source scripts/env.sh)}"
SSH="${DEMO_SSH_BIN:-ssh}"
OPTS=(-o BatchMode=yes -o ConnectTimeout=8 -o ServerAliveInterval=5 -o ServerAliveCountMax=3)
[ -n "${DEMO_SSH_KEY:-}" ] && OPTS+=(-F NUL -o StrictHostKeyChecking=yes -o UpdateHostKeys=no -o IdentitiesOnly=yes -i "$DEMO_SSH_KEY")
[ -n "${DEMO_SSH_BIND:-}" ] && OPTS+=(-b "$DEMO_SSH_BIND")
[ -n "${JETSON_HOSTKEY_ALIAS:-}" ] && OPTS+=(-o "HostKeyAlias=$JETSON_HOSTKEY_ALIAS")
CTL="export JETSON_IP=${JETSON_LINK_IP:?} PI_IP=${PI_LINK_IP:?}; bash \$HOME/fleetmesh-demo/board/jetson_helper.sh"
case "${1:-}" in
  kill)    "$SSH" "${OPTS[@]}" "$JETSON_SSH" "$CTL stop" ;;
  restart) "$SSH" "${OPTS[@]}" "$JETSON_SSH" "$CTL restart" ;;
  status)  "$SSH" "${OPTS[@]}" "$JETSON_SSH" "$CTL status" ;;
  *) echo "usage: $0 kill|restart|status" >&2; exit 2 ;;
esac
