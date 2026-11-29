#!/usr/bin/env bash
set -euo pipefail

# Safe wrapper delegating to install_bip_app.sh (stages in mktemp, signs with
# hardened-runtime TCC entitlements, verifies audio-input entitlement, and
# atomically swaps /Applications/Bip.app without pre-sign rm -rf).

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${SCRIPT_DIR}/install_bip_app.sh" "$@"
