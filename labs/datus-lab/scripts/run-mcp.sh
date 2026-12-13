#!/usr/bin/env bash
# Expose Datus data/context/semantic tools as a stdio MCP server for external
# coding agents (such as codex or agy) without forwarding unrelated ~/.env keys.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DATASOURCE="${1:-california_schools}"
shift || true

export DATUS_BINARY="datus-mcp"
exec "$SCRIPT_DIR/run-datus.sh" --datasource "$DATASOURCE" --transport stdio "$@"
