# shell — Shell Utilities & Operational Scripts (Tier 4 Archive)

Personal utility scripts and historical Docker / MySQL / FIO helper scripts.
Classified as **Tier 4** in [tools/modules.toml](../tools/modules.toml).

## Quick Start

```bash
make -C shell doctor   # Check bash and optional shellcheck versions
make -C shell lint     # Run `bash -n` syntax check across shell/**/*.sh (+ shellcheck if installed)
```

## Subdirectories

| Path | Purpose |
| --- | --- |
| [bin/](bin/README.md) | SSH/SCP, shell history export, and SQLite helper utilities |
| `docker/` | Dockerfiles and Folly build helpers |
| `fio/` | `fio` storage benchmark configurations and runner script |
| `mysql/` | MySQL concurrency & TPC-H benchmark helper scripts |

## Standards

- New shell scripts must use `#!/usr/bin/env bash` and `set -euo pipefail`, pass `bash -n`,
  and comply with root [.shellcheckrc](../.shellcheckrc).
- Never hardcode credentials, tokens, private IPs, or personal home paths (`/home/<user>/...`).
