# Module agent guide

Follow [../../AGENTS.md](../../AGENTS.md) and [../../RULES.md](../../RULES.md).
Read [README.md](README.md) for the implemented scope, exact build commands, API
limitations, and concurrency/lifecycle invariants. Update regression tests with
every behavior change. Historical design/backlog documents are proposals; do not
treat their example APIs as implemented contracts.

## Engineering conventions (consolidated from former RULES.md)

- **C++20 style**: PascalCase types, `snake_case` locals, `trailing_` members,
  `kPascalCase` constants, `snake_case.hpp`/`.cpp` filenames, 4-space indent,
  100-column limit (match root `.clang-format`).
- **Memory & ownership**: prefer stack allocation and `Arena` for hot-path nodes;
  avoid raw `new`/`delete` in application code; ensure `SkipList` destroys all
  constructed node members before its external `Arena` is destroyed.
- **Safety & errors**: use `explicit` single-argument constructors, `enum class`,
  `[[nodiscard]]` on status/query APIs, and `noexcept` on move operations; check
  status returns explicitly without swallowing errors.
- **Testing**: keep deterministic GoogleTest unit and regression suites under
  `tests/memtable/`, and verify with ASAN/UBSAN when changing memory/concurrency
  code.

## Backlog summary (consolidated from former TODOS.md)

- **Shipped (Phase 1)**: `Arena`, templated `SkipList`, non-owning `Slice`, and
  synchronized in-memory `MemTable`.
- **Planned / unimplemented**: expanded unit coverage (`Slice`, `Status`, `Arena`
  alignment/large-block edge cases), WAL writer/reader + recovery (Phase 2),
  SSTable block/table builder & reader (Phase 3), `VersionSet`/Manifest (Phase 4),
  and compaction/`MergingIterator` (Phase 5).
