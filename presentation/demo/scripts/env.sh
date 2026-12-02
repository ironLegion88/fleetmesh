# Source from Git Bash on the laptop:  . scripts/env.sh     (no secrets and no addresses in this tracked file)
# Real values live in scripts/env.local.sh (gitignored); scripts/env.example.sh shows the variables.
HERE_ENV="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ -f "$HERE_ENV/env.local.sh" ]; then . "$HERE_ENV/env.local.sh"
else echo "scripts/env.local.sh missing: copy scripts/env.example.sh and fill it in" >&2; return 1 2>/dev/null || exit 1; fi
: "${DEMO_SSH_BIN:?}" "${DEMO_SSH_KEY:?}" "${DEMO_SSH_BIND:?}" "${JETSON_SSH:?}" "${PI_SSH:?}" "${JETSON_LINK_IP:?}" "${PI_LINK_IP:?}"
export DEMO_SSH_BIN DEMO_SSH_KEY DEMO_SSH_BIND JETSON_SSH JETSON_HOSTKEY_ALIAS PI_SSH PI_HOSTKEY_ALIAS JETSON_LINK_IP PI_LINK_IP
