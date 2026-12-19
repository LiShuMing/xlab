# shell — Agent Guidelines

Canonical rules: [RULES.md](../RULES.md) and root [AGENTS.md](../AGENTS.md).

## Scope & Invariants

- **Tier 4 utility/archive tree** (`shell/`): do not rewrite historical scripts unless asked.
- Any new or edited script must:
  - Start with `#!/usr/bin/env bash` and `set -euo pipefail`.
  - Pass `bash -n <script>` and obey root `.shellcheckrc`.
  - Never contain hardcoded credentials, private hosts/IPs, or machine-specific home paths.

## Commands

```bash
make -C shell doctor
make -C shell lint
```
