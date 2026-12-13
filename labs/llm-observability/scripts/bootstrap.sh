#!/usr/bin/env bash
set -euo pipefail
umask 077
lab_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
python_bin="${PYTHON:-python3}"
if [[ -z "${PYTHON:-}" ]] && command -v uv >/dev/null 2>&1; then
  python_bin="$(uv python find --no-python-downloads '>=3.11')" || {
    echo 'Set PYTHON to an installed Python 3.11+ interpreter.' >&2
    exit 1
  }
fi
if ! "$python_bin" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo 'Set PYTHON to an installed Python 3.11+ interpreter.' >&2
  exit 1
fi
export UV_LINK_MODE=hardlink
export UV_CACHE_DIR="$lab_dir/.local/uv-cache"
export PIP_CACHE_DIR="$lab_dir/.local/pip-cache"
if command -v uv >/dev/null 2>&1; then
  uv venv --allow-existing --python "$python_bin" "$lab_dir/.local/venv"
  uv pip install --python "$lab_dir/.local/venv/bin/python" -r "$lab_dir/requirements.lock"
  uv pip install --python "$lab_dir/.local/venv/bin/python" --no-deps -e "$lab_dir"
else
  "$python_bin" -m venv "$lab_dir/.local/venv"
  "$lab_dir/.local/venv/bin/python" -m pip install -r "$lab_dir/requirements.lock"
  "$lab_dir/.local/venv/bin/python" -m pip install --no-deps -e "$lab_dir"
fi
echo "Environment ready. Run scripts/download.sh next."
