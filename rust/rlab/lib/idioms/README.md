# idioms — Zero-Dependency Rust Idioms Crate

Focused, stdlib-only crate inside `rust/rlab` demonstrating core Rust idioms with
unit tests and runnable doctests:

- `ownership` — Lifetime-preserving slicing, `Cow<'a, str>` zero-allocation fast paths, `Pin<Box<T>>`.
- `traits` — Compile-time Typestate builder (`PhantomData`), Generic Associated Types (GAT),
  static vs dynamic dispatch.
- `iterators` — Zero-allocation `RunLengthEncode` iterator adapter and manual `std::error::Error`.
- `atomics` — `Ordering::Release` / `Ordering::Acquire` cross-thread handoff.
- `futures` — Minimal hand-rolled `Future` + safe `std::task::Wake` + `block_on`.
- `expr` — Cross-language Rosetta #1: `Expr` AST & semantics-preserving constant folding
  (matching `ocaml/`, `lean4/`, `go/golab/`, `typescript/`, and `python/idioms/`).
- `lru` — Cross-language Rosetta #2: O(1) TTL-aware LRU cache using a 100%-safe index-based
  intrusive doubly-linked list arena (zero `unsafe`, injectable monotonic clock).
- `wal_kv` — Unified 8-lang assignment: Mini-WAL MVCC Key-Value Store (`BTreeMap::range`,
  `partition_point`, zero-copy `&str` parsing, structured `WalError` + `?`).

## Commands

```bash
make -C rust/rlab test-idioms
make -C rust/rlab clippy-idioms
make -C rust/rlab fmt
```
