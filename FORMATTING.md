# Paths and formatting

Use the existing module layout and nearest formatter configuration. This
repository contains independent experiments and imported code; uniform entry
points and accurate navigation do not require one formatter for every language.

## Paths and entry points

- Discover projects through [PROJECTS.md](PROJECTS.md); use exact case and spelling.
- Link to existing files relative to the document. Mark unwritten pages/directories
  as planned plain text, not clickable entries or claims of implemented features.
- Do not add `.gitkeep` files. Create runtime/output directories in their owning
  code when needed. Empty package initializers and Rust module declarations are
  semantic source files, not directory placeholders.
- Keep historical source paths in migration records, regression checks and ignore
  protections; do not recreate retired roots to satisfy old descriptions.
- Missing configuration must stop an entry point clearly before side effects.
  Do not invent credentials, browser permissions or deployment configuration.
- Do not rename established paths merely for style. A rename needs consumer,
  import, build, workflow and navigation review as its own explicit change.

## Formatter precedence

1. The module's committed formatter/package configuration and local AGENTS/RULES.
2. Existing style of the edited file when the module has no formatter configuration.
3. The conservative editing defaults in [.editorconfig](.editorconfig).

C/C++: use the single root [.clang-format](.clang-format) (Google base, 100 columns, 4-space indent) and [.clang-tidy](.clang-tidy); do not add duplicate subtree copies.
Rust: use the root [rustfmt.toml](rustfmt.toml) (`cargo fmt --check`, edition 2021, 100 columns) and per-crate `[lints.clippy]` (`undocumented_unsafe_blocks`, `dbg_macro`).
Go: `gofmt -l` on changed Go files (preserve tabs), `go vet ./...`, and [labs/k8s-lab/.golangci.yml](labs/k8s-lab/.golangci.yml).
OCaml: follow [ocaml/.ocamlformat](ocaml/.ocamlformat) (100 columns) and the owning Dune library/interface split (`dune build`, `dune runtest`).
Lean 4: use the pinned toolchain in [lean4/lean-toolchain](lean4/lean-toolchain); proofs compile with `-DwarningAsError=true` and forbid `sorry`/`admit`.
Python: use root [ruff.toml](ruff.toml) (`[lint]` + `[format]`, `py311`, 100 columns) or module `pyproject.toml` extending it; core Tier 1/2 modules also enforce `ruff format --check` via `tools/modules.toml`.
Java/Kotlin: follow [java/checkstyle.xml](java/checkstyle.xml) (Java 17 LTS default, 4-space indent, 100 columns) for new/edited code; do not bulk-reformat historical Tier 4 files.
JS/TS: follow [.editorconfig](.editorconfig) (2-space indent), strict `tsconfig.json`, and module `package.json` `engines` pins. No repo-wide `node_modules` installation.
Shell/Make: follow [.shellcheckrc](.shellcheckrc) (`#!/usr/bin/env bash`, `set -euo pipefail`, `bash -n`, `shellcheck -S warning`) and preserve Make recipe tabs; active scripts are guarded by `tools/test_shell_hygiene.py`. Batch scripts may retain CRLF. Markdown may use two-space hard breaks.

These are local commands to run when the relevant toolchain is available, not
claims that every language formatter or every optional native module is in CI.

## Lightweight enforcement

Run `python3 tools/check_formatting.py` for staged changes, or:

```sh
python3 tools/check_formatting.py --base <base-commit> --head <head-commit>
python3 -m unittest discover -s tools -p 'test_*.py' -v
```

The checker reads Git objects and diffs, never untracked runtime files. It checks
added-line whitespace plus UTF-8, final newline and line endings of changed text
files. Deletions, binary blobs and gitlinks are ignored. CI supplies explicit
base/head commits; a clean checkout alone does not make a committed diff clean.

A pure move is not an edit. Paths whose blob is byte-identical to its previous
location (`git mv`, scored `R100`) are skipped, so relocating a directory never
forces whitespace fixes inside moved history. A rename carrying any content change
scores below 100 and is still checked.

Imported thirdparty/vendor sources, the vendored robin_hood header,
generated build/dist/target directories, lockfiles and notebooks are excluded.
Do not bulk-reformat them or historical files solely to satisfy a new convention.
Existing unrelated whitespace debt remains; fix it only within separately reviewed
changes. This check is not a language formatter, full path validator or build test.
