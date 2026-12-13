#!/usr/bin/env bash
# Stage 0: Zero-copy uv sync inside the external Datus-agent checkout.
# Pin Python 3.12 by default because datus-agent pins sqlalchemy==2.0.23, which
# fails at import time on CPython 3.13 (TypingOnly __firstlineno__ assertion).
set -euo pipefail

DATUS_REPO="${DATUS_REPO:-$HOME/work/Datus-agent}"
DATUS_PYTHON="${DATUS_PYTHON:-3.12}"
UV_CACHE_DIR="${UV_CACHE_DIR:-$HOME/.cache/uv}"
export UV_CACHE_DIR
export UV_LINK_MODE="${UV_LINK_MODE:-hardlink}"

if [ ! -f "$DATUS_REPO/pyproject.toml" ]; then
    echo "error: Datus-agent checkout not found at $DATUS_REPO" >&2
    echo "hint: set DATUS_REPO=/path/to/Datus-agent or clone under \$HOME/work/Datus-agent" >&2
    exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "error: uv is required on PATH" >&2
    exit 1
fi

echo "==> Syncing Datus-agent in place (zero copy, Python $DATUS_PYTHON): $DATUS_REPO"
echo "    UV_CACHE_DIR=$UV_CACHE_DIR UV_LINK_MODE=$UV_LINK_MODE"
uv --directory "$DATUS_REPO" sync --python "$DATUS_PYTHON" --locked

echo "==> Verifying installed datus entrypoint and core imports"
"$DATUS_REPO/.venv/bin/datus" --help >/dev/null
"$DATUS_REPO/.venv/bin/python" -c "import sys, datus, sqlalchemy; from datus.tools.db_tools.db_manager import DBManager; print('datus-agent:', datus.__version__, 'python:', sys.version.split()[0], 'sqlalchemy:', sqlalchemy.__version__)"
echo "==> Done. Virtualenv ready at $DATUS_REPO/.venv"
