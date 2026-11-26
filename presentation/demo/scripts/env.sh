# Source from Git Bash on the laptop:  . scripts/env.sh     (no secrets here; key auth only)
# Strict ssh over the management Wi-Fi hotspot, same pattern as the Week 1 drivers.
export DEMO_SSH_BIN="${DEMO_SSH_BIN:-/c/Windows/System32/OpenSSH/ssh.exe}"
export DEMO_SSH_KEY="${DEMO_SSH_KEY:-$USERPROFILE/.ssh/id_ed25519_fleetmesh.pub}"
export DEMO_SSH_BIND="${DEMO_SSH_BIND:-192.168.137.1}"
export JETSON_SSH="${JETSON_SSH:-fleetmesh@192.168.137.105}"; export JETSON_HOSTKEY_ALIAS="${JETSON_HOSTKEY_ALIAS:-192.168.0.103}"
export PI_SSH="${PI_SSH:-fleetmesh@192.168.137.201}";         export PI_HOSTKEY_ALIAS="${PI_HOSTKEY_ALIAS:-192.168.0.101}"
