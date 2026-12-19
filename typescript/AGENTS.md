# typescript — Agent Guidelines

Canonical rules: [RULES.md](../RULES.md) and root [AGENTS.md](../AGENTS.md).

## Scope & Layout

- **Tier 2 active TypeScript learning tree** (`typescript/`), zero external dependencies.
- `idioms/NN_<topic>.ts` paired with `idioms/NN_<topic>.test.ts` executed directly by
  Node 22.18+ (`node --test`) and type-checked strictly by `tsc --noEmit`.
- `types/node-builtins.d.ts` provides minimal offline declarations for `node:test`,
  `node:assert/strict`, and `AbortController` so no `node_modules` is needed.

## Non-Negotiable Invariants

- **Strict compiler flags**: never weaken `strict`, `noUncheckedIndexedAccess`,
  `exactOptionalPropertyTypes`, or `verbatimModuleSyntax` in `tsconfig.json`.
- **Erasable syntax only**: avoid `enum`, `namespace`, and constructor parameter
  properties so Node runs `.ts` natively without a build step.
- **No `any` or silent coercion**: treat external inputs as `unknown`, narrow via type
  guards, and return explicit discriminated `Result<T, E>` values.
- **Offline & deterministic**: never install npm packages or touch the network in tests;
  keep any scratch artifacts under `.local/`.

## Commands

```bash
make -C typescript doctor
make -C typescript typecheck
make -C typescript test
```
