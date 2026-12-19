# python/idioms — Modern Python 3.11+ Stdlib Idioms

Zero-dependency, deterministic modules exploring Python's data model, type system,
structural pattern matching, context management, `asyncio.TaskGroup`, and zero-copy views.

## Quick Start

```bash
PYTHONPATH=python/idioms/src python3 -B -m unittest discover -s python/idioms/tests -p 'test_*.py' -v
ruff check python/idioms && ruff format --check python/idioms
```

## Modules

| Module | Focus | Key Features |
| --- | --- | --- |
| `py_idioms.data_model` | Descriptors & slots | `__set_name__`, data descriptors, `@dataclass(frozen=True, slots=True)` |
| `py_idioms.typing_protocols` | Structural typing & Rosetta `expr` | `Protocol`, `ParamSpec`, `match`/`case` AST constant folding |
| `py_idioms.iterators_context` | Generators & dynamic cleanup | `chunked`/`windowed`, `@contextmanager`, `contextlib.ExitStack` |
| `py_idioms.asyncio_concurrency` | Structured async concurrency | `asyncio.TaskGroup`, `ExceptionGroup`, deterministic `SingleFlight` |
| `py_idioms.runtime_perf` | Memory & binary layout | Zero-copy `memoryview`, `struct.Struct`, `__slots__` vs `__dict__` |
| `py_idioms.lru_cache` | Rosetta #2: TTL-aware LRU cache | `OrderedDict` O(1) promotion, injectable clock, frozen `CacheStats` |
| `py_idioms.wal_kv` | Unified 8-lang assignment: Mini-WAL MVCC KV | Frozen records, `match`/`case`, `bisect_right` MVCC snapshots, replay & compaction |
