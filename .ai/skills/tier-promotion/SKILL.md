---
name: tier-promotion
description: Promote a lab from Tier 3/draft to Tier 2 or Tier 1 in tools/modules.toml with full contract, formatting, layering, and CI verification.
---

# Promoting an `xlab` Lab Tier

Use this workflow before raising a lab's `tier` in `tools/modules.toml` (e.g. Tier 3 -> Tier 2,
or Tier 2 -> Tier 1).

## Tier Exit Gates

### Promoting to Tier 2 (Offline-Reproducible Lab)
1. **Deterministic offline suite**: `offline_test` declared in `tools/modules.toml` and passes cleanly without GPU, cloud, credentials, or external network.
2. **Concise `AGENTS.md`**: <= 150 lines, declaring Non-Goals, internal structure, invariants, commands, reuse policy, and pitfalls.
3. **Clean formatting & lint**: `python3 tools/lab.py lint <topic>` passes with zero warnings; enable `ruff_format = true` for Python labs once formatted.
4. **Artifact hygiene**: all runtime outputs go under `.local/`; zero hardcoded user paths.

### Promoting to Tier 1 (Core / Shared Foundation)
All Tier 2 gates, PLUS:
1. **Zero lint/format debt**: strict formatting (`ruff_format = true` / `rustfmt` / `gofmt` / `tsc --strict`) and zero bare `except:` (verified by `test_lab_contracts.py`).
2. **Explicit architecture guards**: declare `layers` (and `forbidden_imports` when relevant) in `tools/modules.toml` if the lab has >= 3 internal packages.
3. **Contract stability**: document any public schemas/envelopes in `docs/contracts/` and maintain backward-compatible tests across consumers.
4. **CI coverage**: ensure `tools/ci_scope.py` triggers the lab's offline tests on relevant path changes.

## Execution & Verification

1. Update `tools/modules.toml` (and `tools/ci_scope.py` if needed).
2. Run:
   ```bash
   python3 tools/lab.py test <topic>
   python3 tools/lab.py lint <topic>
   python3 -B -m unittest discover -s tools -p 'test_*.py' -v
   python3 tools/check_formatting.py
   python3 tools/check_repo_hygiene.py
   ```
3. Report exact command outputs (separating passed/skipped/blocked) before committing per `RULES.md`.
