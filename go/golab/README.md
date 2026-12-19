# golab — Modern Go 1.26 Learning & Idioms Playground

Zero-dependency Go 1.26 module combining runnable language-idiom packages (`idioms/`)
with standalone single-file LeetCode katas (`src/leetcode/`).

## Quick Start

```bash
source "$HOME/.ENVS/env.sh"         # Activate Go 1.26 toolchain if managed via ~/.ENVS
make -C go/golab doctor             # Check Go version and optional golangci-lint
make -C go/golab test               # Run race-enabled idiom tests (`go test -race`)
make -C go/golab vet                # Run `go vet ./idioms/...`
make -C go/golab fmt                # Verify `gofmt` formatting
make -C go/golab bench              # Run microbenchmarks under idioms/
make -C go/golab leetcode_433       # Build & run standalone LeetCode solution
```

## Layout

| Path | Focus | Key Go Features |
| --- | --- | --- |
| [idioms/types/](idioms/types/) | Generics, options, typed-nil pitfall | Type parameters, `comparable`, `ResolveConfig`, interface nil traps |
| [idioms/iterators/](idioms/iterators/) | Lazy iteration & interning | `iter.Seq` / `iter.Seq2` (Go 1.23+), `slices`/`maps`, `unique.Handle` |
| [idioms/concurrency/](idioms/concurrency/) | Structured concurrency & fake-clock tests | Channel ownership, `context.WithCancelCause`, `WithoutCancel`, `testing/synctest` |
| [idioms/expr/](idioms/expr/) | Rosetta #1: AST constant folding | Sealed interface, `errors.As`, semantic preservation (matches `ocaml/` & `lean4/`) |
| [idioms/lru/](idioms/lru/) | Rosetta #2: TTL-aware LRU cache | `container/list` + generic map, injectable clock, zero-sleep TTL tests |
| [idioms/walkv/](idioms/walkv/) | Unified 8-lang assignment: Mini-WAL MVCC KV | `hash/fnv`, `iter.Seq2`, `errors.As`, `sort.Search`, compaction & replay |
| [src/leetcode/](src/leetcode/) | Standalone algorithm katas | Single-file `package main` built via `make leetcode_<id>` |

## Boundaries

- Zero external dependencies (`go.mod` uses standard library only); offline and deterministic.
- `go test -race -count=1 ./idioms/...` is mandatory; never rely on wall-clock `time.Sleep`
  synchronization (use channels or `testing/synctest`).
- Topic-level Go systems labs live under [labs/k8s-lab/](../../labs/k8s-lab/).
