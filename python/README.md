# python — Modern Python Idioms & Standalone Projects

Top-level Python language tree in `xlab`, separating active modern modules
from Tier 4 historical practice scripts.

## Active Modules (Tier 1–2)

| Module | Tier | Focus | Quick Start |
| --- | --- | --- | --- |
| [idioms/](idioms/README.md) | Tier 2 | Zero-dep Python 3.11+ language idioms & Rosetta `expr` | `make -C python test-idioms` |
| [projects/py-toydb/](projects/py-toydb/README.md) | Tier 1 | Document database prototype (CI covered) | `cd python/projects/py-toydb && pytest` |
| [projects/strata-review/](projects/strata-review/README.md) | Tier 2 | Local read-only Git diff / code review CLI | `python3 -m unittest discover -s python/projects/strata-review` |

## Tier 4 Archive (Frozen Reference)

- [pylab/](pylab/README.md) — Historical Python algorithm/database/benchmark scratchpad
- `tools/` — Historical one-off StarRocks log analysis & Hacker News scripts

## Quick Start

```bash
make -C python doctor       # Check Python >= 3.11, uv, and ruff versions
make -C python test-idioms  # Run python/idioms stdlib unittest suite
make -C python lint         # Run ruff check + ruff format --check on strict Python modules
```

## Standards

- Minimum Python version: **3.11** (root [ruff.toml](../ruff.toml), 100-column lines, double quotes, LF).
- Never add bare `except:` handlers; always catch concrete exception types.
- Topic-level Python systems/ML labs live under [labs/](../labs/README.md).
