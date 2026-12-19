# ocaml — Agent Guidelines

Canonical rules: [RULES.md](../RULES.md) and root [AGENTS.md](../AGENTS.md).

## Scope & Invariants

- **Tier 2 active OCaml 5.5.2 + Dune 3.24.2 learning lab** (stdlib-only, no external OPAM deps).
- Versions are pinned in `.ocaml-version` and `ocaml-lab.opam`; formatting baseline is
  `.ocamlformat` (`margin = 100`).
- **Rosetta `expr` semantics**: constant folding in `lib/expr.ml` MUST preserve unbound
  variable errors (never rewrite `0 * missing` to `0`).
- Never commit `_build/`. Activate local toolchain via `source tools/learning-env.sh` from repo root.

## Commands

```bash
make -C ocaml doctor    # Check ocaml, dune, and ocamlformat availability
make -C ocaml test      # dune runtest
make -C ocaml run       # dune exec ocaml-lab
make -C ocaml fmt       # dune build @fmt (when ocamlformat is installed)
```
