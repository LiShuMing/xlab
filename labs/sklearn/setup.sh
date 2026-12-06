#!/usr/bin/env bash
# Provision an isolated .venv for labs/sklearn without mutating system Python.
set -euo pipefail

LAB_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
BASE_PYTHON="${SKLEARN_LAB_BASE_PYTHON:-$(command -v python3)}"

if [[ -z "${BASE_PYTHON:-}" ]] || [[ ! -x "$BASE_PYTHON" ]]; then
  echo "python3 not found. Set SKLEARN_LAB_BASE_PYTHON to a Python >=3.11 interpreter." >&2
  exit 1
fi

"$BASE_PYTHON" -c 'import sys; assert sys.version_info >= (3, 11), sys.version'

mkdir -p "$LAB_ROOT"/{tmp,cache/pip,cache/matplotlib,results}

if [[ ! -x "$LAB_ROOT/.venv/bin/python" ]]; then
  "$BASE_PYTHON" -m venv --system-site-packages "$LAB_ROOT/.venv"
fi

VENV_PY="$LAB_ROOT/.venv/bin/python"
export TMPDIR="$LAB_ROOT/tmp"
export PIP_CACHE_DIR="$LAB_ROOT/cache/pip"

REQUIRED_IMPORTS=(sklearn numpy pandas scipy matplotlib joblib pytest)
MISSING=()
for mod in "${REQUIRED_IMPORTS[@]}"; do
  if ! "$VENV_PY" -c "import $mod" >/dev/null 2>&1; then
    MISSING+=("$mod")
  fi
done

if (( ${#MISSING[@]} > 0 )); then
  echo "Installing missing packages into .venv: ${MISSING[*]}"
  "$VENV_PY" -m pip install -r "$LAB_ROOT/requirements.txt"
else
  echo "All core dependencies already satisfied in $LAB_ROOT/.venv"
fi

if [[ "${SKLEARN_LAB_REGISTER_KERNEL:-0}" == "1" ]]; then
  "$VENV_PY" -m ipykernel install --user \
    --name xlab-sklearn \
    --display-name "xlab sklearn (Python)"
fi

"$LAB_ROOT/run.sh" doctor
