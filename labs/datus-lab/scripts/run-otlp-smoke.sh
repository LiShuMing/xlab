#!/usr/bin/env bash
# Stage 1: Verify OTLP receiver reachability and run one traced Datus print-mode query
# using allowlisted LLM_* variables from $HOME/.env.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAB_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
OTLP_ENDPOINT="${OTLP_ENDPOINT:-http://127.0.0.1:4318/v1/traces}"
DATASOURCE="${DATUS_DATASOURCE:-california_schools}"
PROMPT="${1:-List the top 3 schools by average SAT math score and show the SQL used.}"

PYTHONPATH="$LAB_DIR/src" python3 -m datus_lab.cli render-config --otlp-endpoint "$OTLP_ENDPOINT"

DOCTOR_JSON="$(PYTHONPATH="$LAB_DIR/src" python3 -m datus_lab.cli doctor --otlp-endpoint "$OTLP_ENDPOINT" --json)"
VENV_READY="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["datus_venv_ready"])' "$DOCTOR_JSON")"
LLM_READY="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["env_llm_ready"])' "$DOCTOR_JSON")"
REACHABLE="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["otlp_reachable"])' "$DOCTOR_JSON")"

if [ "$VENV_READY" != "True" ]; then
    echo "error: Datus virtualenv not ready; run ./scripts/setup-datus.sh first." >&2
    exit 1
fi

if [ "$LLM_READY" != "True" ]; then
    echo "error: required LLM_* keys (LLM_BASE_URL, LLM_API_KEY, LLM_MODEL) missing from env / \$HOME/.env." >&2
    exit 1
fi

if [ "$REACHABLE" != "True" ]; then
    echo "warn: OTLP receiver at $OTLP_ENDPOINT is not reachable." >&2
    echo "hint: start your local collector first (e.g., labs/llm-observability ./scripts/start.sh), then retry." >&2
    exit 2
fi

echo "==> Running traced print-mode query (datasource=$DATASOURCE, otlp=$OTLP_ENDPOINT)"
exec "$SCRIPT_DIR/run-datus.sh" --datasource "$DATASOURCE" -p "$PROMPT"
