# Copy to scripts/env.local.sh (gitignored) and fill in the real values. Never commit the copy.
# Private board access details stay out of Git (AGENT.md). Key auth only, no passwords anywhere.
export DEMO_SSH_BIN="${DEMO_SSH_BIN:-/c/Windows/System32/OpenSSH/ssh.exe}"
export DEMO_SSH_KEY="${DEMO_SSH_KEY:-$USERPROFILE/.ssh/YOUR_PRIVATE_KEY_FILE}"
export DEMO_SSH_BIND="<laptop hotspot address>"
export JETSON_SSH="<user>@<jetson management address>"; export JETSON_HOSTKEY_ALIAS="<known_hosts alias for the jetson>"
export PI_SSH="<user>@<pi management address>";         export PI_HOSTKEY_ALIAS="<known_hosts alias for the pi>"
# Direct Pi to Jetson link addresses used by the board scripts (passed to the boards by demo_ctl.sh).
export JETSON_LINK_IP="<jetson direct-link address>"; export PI_LINK_IP="<pi direct-link address>"
