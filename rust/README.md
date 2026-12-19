# rust — Rust Language Workspace & Idioms

Top-level Rust tree in `xlab`, centered on the [rlab](rlab/README.md) multi-crate
workspace (Rust Edition 2021, MSRV 1.94, root [rustfmt.toml](../rustfmt.toml)).

## Quick Start

```bash
make -C rust/rlab doctor       # Check rustc, cargo, clippy, rustfmt versions
make -C rust/rlab test-idioms  # Fast zero-dependency idioms crate tests + doctests
make -C rust/rlab test         # Full workspace tests
make -C rust/rlab clippy       # Strict clippy (`-D warnings`)
make -C rust/rlab fmt          # Verify `cargo fmt --all -- --check`
```

## Workspace Crates (`rust/rlab/`)

| Crate | Path | Focus |
| --- | --- | --- |
| `idioms` | [rlab/lib/idioms/](rlab/lib/idioms/README.md) | Zero-dep ownership/`Cow`/`Pin`, Typestate/GAT, iterators, atomics, hand-rolled `Future`, Rosetta `expr` |
| `rlab` | [rlab/lib/rlab/](rlab/lib/rlab/) | Sorting algorithms, math utilities, core data structures |
| `spill-io` | [rlab/lib/spill-io/](rlab/lib/spill-io/README.md) | Reusable buffered spill-file I/O primitives |
| `rlab-tools` | [rlab/tools/rlab-tools/](rlab/tools/rlab-tools/) | Sort benchmark CLI & DWARF `addr2line` |
| `thread-pool` | [rlab/tools/thread-pool/](rlab/tools/thread-pool/README.md) | Custom thread pool & builder |
| `lockfree-queue` | [rlab/tools/lockfree-queue/](rlab/tools/lockfree-queue/README.md) | MPMC/MPSC lock-free queue benchmarks |
| `bloom_filter` | [rlab/tools/bloom_filter/](rlab/tools/bloom_filter/) | Bloom, Split-Block, and XOR filters |
| `grace-hash-join` | [rlab/tools/grace-hash-join/](rlab/tools/grace-hash-join/README.md) | Hybrid Grace Hash Join with spill state machine |
| `leetcode` | [rlab/tools/leetcode/](rlab/tools/leetcode/) | Rust algorithm practice |

Topic-level Rust systems labs live under `labs/`:
- [labs/slatedb-oss/](../labs/slatedb-oss/README.md), [labs/ivm/rust/](../labs/ivm/rust/README.md),
  [labs/linux/kernel-lens/](../labs/linux/kernel-lens/README.md), [labs/mac-lens/](../labs/mac-lens/README.md).
