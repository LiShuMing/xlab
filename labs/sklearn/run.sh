#!/usr/bin/env bash
set -euo pipefail

LAB_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ -x "$LAB_ROOT/.venv/bin/python" ]]; then
  # shellcheck disable=SC1091
  source "$LAB_ROOT/env.sh"
  PYTHON_BIN="$LAB_ROOT/.venv/bin/python"
else
  PYTHON_BIN="${SKLEARN_LAB_BASE_PYTHON:-$(command -v python3)}"
fi

if [[ $# -eq 0 ]]; then
  exec "$PYTHON_BIN" "$LAB_ROOT/lab.py" --help
fi

case "$1" in
  test)
    shift
    exec "$PYTHON_BIN" -m pytest "$LAB_ROOT/tests" "$@"
    ;;
  notebook)
    shift
    exec "$PYTHON_BIN" -m jupyter lab --notebook-dir="$LAB_ROOT" "$@"
    ;;
  *)
    exec "$PYTHON_BIN" "$LAB_ROOT/lab.py" "$@"
    ;;
esac
