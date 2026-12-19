# java/idioms — Agent Guidelines

Canonical rules: [RULES.md](../../RULES.md), [AGENTS.md](../../AGENTS.md), and [java/README.md](../README.md).

## Scope & Invariants

- **Tier 2 active Java 21 LTS learning tree** (`java/idioms/`), zero external jars or build frameworks.
- Compiles strictly with `javac --release 21 -Xlint:all -Werror` and runs with `java -ea`.
- `Makefile` auto-discovers JDK 21 from explicit `JAVA_HOME`, `PATH`, or `$HOME/.local/opt/jdk-21`
  without modifying system default `java`.
- Follow [java/checkstyle.xml](../checkstyle.xml): 4-space indent, <= 100 columns, no `*` imports,
  Javadoc on every `public` type, one top-level class per file.
- Keep all compiled artifacts strictly under `.local/` (never commit `.class` or `.jar` files).
- Rosetta parity: `Expr.fold` must preserve `UnboundVarException` on `0 * missing`, and
  `LruCache` must use an injectable clock with zero `Thread.sleep` tests.

## Commands

```bash
make -C java/idioms doctor
make -C java/idioms build
make -C java/idioms test
```
