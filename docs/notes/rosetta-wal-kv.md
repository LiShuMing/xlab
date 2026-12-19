# 8 语言统一零依赖小作业：Mini-WAL MVCC Key-Value 引擎

本笔记汇总 `xlab` 跨 **8 种语言（Go / Rust / Python / TypeScript / Java 21 / C++20 / OCaml / Lean 4）**
的统一零依赖小作业：**Mini-WAL MVCC Key-Value Store（`wal_kv`）**。

设计目标：用同一个数据库内核微缩问题（写前日志 WAL + FNV-1a 校验 + MVCC 快照读 + 前缀扫描 + 日志压缩 + 崩溃回放），在 **零外部依赖** 条件下横向对比 8 种语言的核心特性与惯用法；除 Lean 4 形式化模型外，其余 7 种可执行实现输出**逐字节完全一致的 WAL 文本协议**，可互相生成并跨语言回放。

## 统一规格（Spec）

1. **线协议与校验（FNV-1a 32-bit UTF-8）**：
   - `PUT <seq> <key> <value> #<crc8>`（校验范围：`PUT <seq> <key> <value>`）
   - `DEL <seq> <key> #<crc8>`（校验范围：`DEL <seq> <key>`）
   - 黄金互操作向量（7 种可执行实现共用断言）：
     ```text
     PUT 1 user:1 alice #73e7c4c1
     PUT 2 user:2 bob #768d7ee8
     PUT 3 user:1 alice-v2 #1bf9e24e
     DEL 4 user:2 #c38a8355
     ```
2. **6 个核心操作**：
   - `put(key, value) -> seq`：校验非法 key（空/空白/`#`）与非法 value（换行/`#`），递增单调 `seq`，追加 WAL 并记录版本链。
   - `delete(key) -> seq`：追加墓碑记录（Tombstone）。
   - `get(key)` / **`get_at(key, snapshot_seq)`**：最新读与 O(log V) MVCC 历史快照读。
   - `scan_prefix(prefix)`：按字典序返回全部当前存活的 `(key, value)`。
   - `compact()`：重写 WAL 仅保留当前存活键（回收历史覆盖值与墓碑），并保证压缩前后当前态完全等价。
   - `replay(wal_text)`：逐行校验并重建引擎；遇格式错误、**校验和篡改**或**非单调序列号**必须显式失败并带 1-based 行号。
3. **形式化不变式（Lean 4）**：
   - `theorem compact_preserves_lookup`：对任意操作日志 `log` 与任意键 `k`，证明 `lookup (compact log) k = lookup log k`。

## 8 语言实现总览与特性对照

| 语言 | 源码与测试 | 一键运行 | 重点展示的语言特性 |
| --- | --- | --- | --- |
| **Go 1.26** | [walkv.go](../../go/golab/idioms/walkv/walkv.go)、[walkv_test.go](../../go/golab/idioms/walkv/walkv_test.go) | `make -C go/golab test` | `hash/fnv`、`iter.Seq2` 懒前缀扫描、`errors.As` 结构化错误、`sort.Search`、`bufio.Scanner`、`-race` |
| **Rust 1.94** | [wal_kv.rs](../../rust/rlab/lib/idioms/src/wal_kv.rs) | `make -C rust/rlab test-idioms` | `enum WalOp`、零拷贝 `&str`（`rsplit_once`/`split_once`）、`BTreeMap::range`、`partition_point`、`?` 错误传播 |
| **Python 3.12** | [wal_kv.py](../../python/idioms/src/py_idioms/wal_kv.py)、[test_idioms.py](../../python/idioms/tests/test_idioms.py) | `make -C python test-idioms` | `@dataclass(frozen=True, slots=True)`、`match`/`case`、`bisect_right`、结构化异常 `WalError` |
| **TypeScript (Node 22)** | [05_rosetta_walkv.ts](../../typescript/idioms/05_rosetta_walkv.ts)、[05_rosetta_walkv.test.ts](../../typescript/idioms/05_rosetta_walkv.test.ts) | `make -C typescript check` | 判别联合 `WalRecord`、`Result<T, WalError>`、`assertNever`、`Math.imul` 32-bit 位算、`TextEncoder` |
| **Java 21 LTS** | [WalKv.java](../../java/idioms/src/xlab/idioms/WalKv.java)、[IdiomsTest.java](../../java/idioms/test/xlab/idioms/IdiomsTest.java) | `make -C java/idioms test` | `sealed interface`、`record`、穷尽 `switch` 模式匹配、`NavigableMap.tailMap`、`Result<T, E>` |
| **C++20** | [algo_rosetta_walkv.cc](../../cc/algo/src/algo/algo_rosetta_walkv.cc) | `make -C cc/algo MODE=asan run_algo_rosetta_walkv` | `std::variant` + `Overloaded` `std::visit`、`std::string_view` 零拷贝、`std::map::lower_bound`、`std::upper_bound`、ASan+UBSan |
| **OCaml 5.5** | [wal_kv.mli](../../ocaml/lib/wal_kv.mli)、[wal_kv.ml](../../ocaml/lib/wal_kv.ml)、[test_lab.ml](../../ocaml/test/test_lab.ml) | `make -C ocaml test` | 不可变持久化 `Map.Make(String)`、ADT + 显式 `.mli` 抽象类型、`let*`（`Result.bind`）解析流水线、`Int32` 精确位算 |
| **Lean 4.35** | [WalKv.lean](../../lean4/Xlab/WalKv.lean)、[Tests.lean](../../lean4/Tests.lean) | `make -C lean4 test` | `inductive WalOp`、结构归纳证明 `compact_preserves_lookup`（无 `sorry`/`admit`，编译期内核校验） |

## 推荐学习对照顺序

1. **代数类型与模式匹配**：对比 `Rust` `enum`、`OCaml` variant、`Java 21` `sealed interface + record`、`C++20` `std::variant`、`TypeScript` discriminated union 与 `Python` `match`/`case`。
2. **错误处理哲学**：对比 `Result`/`?`（Rust）、`let*`（OCaml）、判别联合 `WalResult`（TS / Java 21）、多返回值 + `errors.As`（Go）、`std::variant`（C++）与异常（Python）。
3. **索引与切片抽象**：对比 `BTreeMap::range`（Rust）、`NavigableMap.tailMap`（Java）、`std::map::lower_bound`（C++）、`Map.Make(String)`（OCaml）与 `iter.Seq2`（Go）。
4. **测试与形式化证明边界**：先看 7 门语言的有限黄金用例测试，再看 [WalKv.lean](../../lean4/Xlab/WalKv.lean) 如何用约 50 行归纳证明覆盖**所有可能日志与键**的压缩等价性。
