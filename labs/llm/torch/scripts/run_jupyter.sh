#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LLM_DIR="$(cd "${PROJECT_DIR}/.." && pwd)"
PORT="${1:-8890}"
NOTEBOOK_DIR="${2:-${LLM_DIR}}"

cd "${PROJECT_DIR}"
if [[ ! -x .venv/bin/jupyter ]]; then
    echo "Missing .venv with jupyterlab. Run:" >&2
    echo "  cd ${PROJECT_DIR} && uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python -r requirements.txt jupyterlab ipykernel pandas" >&2
    exit 1
fi

exec .venv/bin/jupyter lab \
    --notebook-dir="${NOTEBOOK_DIR}" \
    --ip=127.0.0.1 \
    --port="${PORT}" \
    --no-browser \
    --ServerApp.token='' \
    --ServerApp.password=''
