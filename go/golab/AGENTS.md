# go/golab — Agent Guidelines

Canonical rules: [RULES.md](../../RULES.md) and root [AGENTS.md](../../AGENTS.md).

## Scope & Layout

- **Tier 2 active Go 1.26 module** (`module xlab/golab`, zero external dependencies).
- `idioms/<topic>/`: small, focused packages with table-driven `*_test.go` teaching
  modern Go features (generics, `iter.Seq`, `unique`, structured concurrency, `testing/synctest`,
  and the cross-language Rosetta `expr` constant folder).
- `src/leetcode/`: standalone single-file `package main` katas built individually via
  `make leetcode_<id>` (intentionally excluded from `./idioms/...` package tests so
  multiple `main` files never collide).

## Non-Negotiable Invariants

- **Zero external deps**: keep `go.mod` stdlib-only unless a feature explicitly cannot
  be expressed with the standard library.
- **Race detector required**: every change must pass `go test -race -count=1 ./idioms/...`
  and `go vet ./idioms/...`.
- **Deterministic tests**: use channels or `testing/synctest` instead of `time.Sleep`
  for concurrency and timer verification.
- **Style & docs**: `gofmt -l .` must return empty; every exported type/func carries a
  concise `// Name ...` godoc comment; lint baseline lives in `.golangci.yml`.
- **No committed binaries**: `bin/` is gitignored and removed by `make clean`.

## Commands

```bash
make -C go/golab doctor
make -C go/golab test
make -C go/golab vet
make -C go/golab fmt
make -C go/golab leetcode_433
```
