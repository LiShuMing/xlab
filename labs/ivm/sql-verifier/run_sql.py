"""Compatibility entry point for the typed DuckDB/Cascades/DBSP JSON runner.

Install both local packages first. This script keeps --sql/--input/--output/
--budget; the supported contract is documented in README.md.
"""

import sys
from pathlib import Path

# A directly executed package script puts dbsp/ first on sys.path.
# Remove that entry so the package's entry modules cannot shadow installed imports.
_script_root = Path(__file__).resolve().parent
sys.path[:] = [entry for entry in sys.path if Path(entry or ".").resolve() != _script_root]

from vela_dbsp.verify.duckdb_runner import main, run  # noqa: E402

__all__ = ["main", "run"]

if __name__ == "__main__":
    raise SystemExit(main())
