# typescript — Zero-Dependency Modern TypeScript Playground

Idiomatic, strict TypeScript learning suite running natively on **Node 22.18+**
(built-in type stripping + `node:test` + `tsc --noEmit`) with **zero `npm install`**,
zero bundlers, and 100% offline execution.

## Quick Start

```bash
make -C typescript doctor     # Verify Node >= 22.18 and tsc availability
make -C typescript typecheck  # Strict static check (`tsc --noEmit`)
make -C typescript test       # Native Node TS test runner (`node --test idioms/*.test.ts`)
make -C typescript check      # Run both typecheck and tests
```

## Modules

| Module | Focus | Key TypeScript Features |
| --- | --- | --- |
| [idioms/01_type_system.ts](idioms/01_type_system.ts) | Exhaustive types & Rosetta `expr` | Discriminated unions, `assertNever`, branded types, `satisfies`, conditional/template types, AST constant folding |
| [idioms/02_async_resources.ts](idioms/02_async_resources.ts) | Async streams & deterministic cleanup | `AsyncIterable`, `AbortSignal` cancellation, LIFO `ResourceScope` |
| [idioms/03_boundary_validation.ts](idioms/03_boundary_validation.ts) | Explicit boundary parsing | `unknown` narrowing, `Result<T, E>`, fail-loud `resolveSpec` (no `any`) |
| [idioms/04_rosetta_lru.ts](idioms/04_rosetta_lru.ts) | Rosetta #2: TTL-aware LRU cache | `Map` insertion-order O(1) promotion, injectable clock, strict counters |
| [idioms/05_rosetta_walkv.ts](idioms/05_rosetta_walkv.ts) | Unified 8-lang assignment: Mini-WAL MVCC KV | Discriminated unions, `Result<T, WalError>`, `Math.imul` FNV-1a, MVCC & replay |

## Boundaries

- Only erasable TypeScript syntax is allowed (no runtime `enum`, no `namespace`, no
  constructor parameter properties) so Node executes `.ts` files directly without transpilation.
- No runtime dependencies (`package.json` stays dependency-free); minimal ambient Node
  declarations live in `types/node-builtins.d.ts`.
- Full TypeScript applications/tools live in [labs/lab-viewer/](../labs/lab-viewer/).
