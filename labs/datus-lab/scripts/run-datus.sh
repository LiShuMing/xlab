#!/usr/bin/env bash
# Launch Datus inside .local/workspace with ONLY allowlisted LLM_* variables
# injected from $HOME/.env (unrelated secrets in ~/.env are never forwarded).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
BINARY="${DATUS_BINARY:-datus}"

exec env PYTHONPATH="$LAB_DIR/src" python3 -m datus_lab.cli run-datus --binary "$BINARY" -- "$@"
