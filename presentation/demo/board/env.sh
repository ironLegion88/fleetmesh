# Shared board-side defaults for the live demo (sourced). Layout of the Week 1 handoff on both boards.
DEMO_DIR="${DEMO_DIR:-$HOME/fleetmesh-demo}"
HANDOFF="${HANDOFF:-$HOME/fleetmesh-handoff/c0c22b3}"
# Verified assets (model symlinks, COCO annotations, 64-image calibration set), staged by the Week 1 load pilot.
ASSETS="${ASSETS:-$HANDOFF/evidence/week1-load-pilot-20261126T214615Z/assets}"
DATASET="${DATASET:-$ASSETS/draft-calibration.json}"
JETSON_IP="${JETSON_IP:-192.168.50.20}"; PI_IP="${PI_IP:-192.168.50.10}"   # direct link, not the management Wi-Fi
