#!/usr/bin/env bash
# Usage from repository root: source labs/sklearn/env.sh
SKLEARN_LAB_HOME="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
export SKLEARN_LAB_HOME

if [[ -f "$SKLEARN_LAB_HOME/.venv/bin/activate" ]]; then
  # shellcheck disable=SC1091
  source "$SKLEARN_LAB_HOME/.venv/bin/activate"
fi

export TMPDIR="$SKLEARN_LAB_HOME/tmp"
export PIP_CACHE_DIR="$SKLEARN_LAB_HOME/cache/pip"
export MPLCONFIGDIR="$SKLEARN_LAB_HOME/cache/matplotlib"
export OMP_NUM_THREADS="${SKLEARN_LAB_THREADS:-1}"
export OPENBLAS_NUM_THREADS="${SKLEARN_LAB_THREADS:-1}"
export MKL_NUM_THREADS="${SKLEARN_LAB_THREADS:-1}"
export PYTHONHASHSEED=0

mkdir -p "$TMPDIR" "$PIP_CACHE_DIR" "$MPLCONFIGDIR" "$SKLEARN_LAB_HOME/results"
