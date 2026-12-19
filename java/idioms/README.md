# java/idioms — Zero-Dependency Modern Java 21 LTS Playground

Lightweight, stdlib-only Java 21 LTS idioms suite with **zero Maven/Gradle/JUnit jars**
needed — compiled directly with `javac --release 21 -Xlint:all -Werror` and executed
with `java -ea`.

## Quick Start

```bash
make -C java/idioms doctor    # Auto-detect JDK 21 (JAVA_HOME / PATH / ~/.local/opt/jdk-21)
make -C java/idioms build     # Compile strict Java 21 classes into .local/classes/
make -C java/idioms test      # Run deterministic self-contained test suite
```

If JDK 21 is not yet installed, provision a user-local Temurin JDK 21 LTS without `sudo`:

```bash
bash tools/setup_tools.sh jdk
```

## Modules (`src/xlab/idioms/`)

| Class | Focus | Key Java 21 Features |
| --- | --- | --- |
| [Expr.java](src/xlab/idioms/Expr.java) | Rosetta #1: AST constant folding | `sealed interface`, `record`, pattern matching `switch`, record patterns (`case Add(Lit(var a), Lit(var b))`) |
| [LruCache.java](src/xlab/idioms/LruCache.java) | Rosetta #2: TTL-aware LRU cache | `SequencedMap` (`LinkedHashMap`), injectable `LongSupplier` clock, immutable `CacheStats` record |
| [Result.java](src/xlab/idioms/Result.java) | Explicit boundary validation | Sealed `Result<T, E>`, `RunSpec.resolve(...)` fail-loud parser, immutable `List.copyOf` |
| [VirtualConcurrency.java](src/xlab/idioms/VirtualConcurrency.java) | Project Loom virtual threads | `Executors.newVirtualThreadPerTaskExecutor()`, ordered fan-out, virtual-thread verification |
| [WalKv.java](src/xlab/idioms/WalKv.java) | Unified 8-lang assignment: Mini-WAL MVCC KV | `sealed interface`, `NavigableMap.tailMap`, binary-searched MVCC, `Result<T, WalError>` |

## Standards & Boundaries

- Obeys [java/checkstyle.xml](../checkstyle.xml): 4-space indent, 100-column max width,
  no wildcard imports, Javadoc on all public types, LF endings.
- All compiled `.class` files stay strictly under `.local/classes/` (gitignored).
- Historical Gradle/Maven/SBT modules remain untouched in [xlab-iceberg/](../xlab-iceberg/) and [xlab-itest/](../xlab-itest/).
