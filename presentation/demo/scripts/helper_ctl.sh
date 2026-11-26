#!/usr/bin/env bash
# Laptop-side helper kill/restart for the dashboard server (DEMO ONLY; do not run while another
# agent owns the boards). Uses key-based ssh; never put a password in this file or on a command line.
#   JETSON_SSH=user@jetson-mgmt-ip scripts/helper_ctl.sh kill|restart
set -euo pipefail
: "${JETSON_SSH:?set JETSON_SSH to user@jetson-management-address}"
REMOTE_DIR="${JETSON_DEMO_DIR:-\$HOME/fleetmesh-demo}"
case "${1:-}" in
  kill)    ssh -o BatchMode=yes "$JETSON_SSH" "bash $REMOTE_DIR/board/jetson_helper.sh stop" ;;
  restart) ssh -o BatchMode=yes "$JETSON_SSH" "bash $REMOTE_DIR/board/jetson_helper.sh restart" ;;
  *) echo "usage: $0 kill|restart" >&2; exit 2 ;;
esac
