# lean4 — Agent Guidelines

Canonical rules: [RULES.md](../RULES.md) and root [AGENTS.md](../AGENTS.md).

## Scope & Invariants

- **Tier 2 active Lean 4.35.0 + Lake formal-verification lab** (toolchain `Std` only, no Mathlib).
- Toolchain is pinned in `lean-toolchain`; `lakefile.lean` enforces `-DwarningAsError=true`.
- **Proof hygiene**: zero `sorry`, `admit`, or custom `axiom` in default build targets
  (`xlab-lean`, `xlab-tests`). Keep unfinished exercises outside default targets.
- Never commit `.lake/`. Activate local toolchain via `source tools/learning-env.sh` from repo root.

## Commands

```bash
make -C lean4 doctor    # Check lean and lake availability
make -C lean4 build     # lake build xlab-lean xlab-tests
make -C lean4 test      # lake exe xlab-tests
make -C lean4 run       # lake exe xlab-lean
```
