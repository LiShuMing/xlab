# AGENTS.md — labs/ivm（Tier 1 增量视图维护与 DBSP）

先读根 `RULES.md` 与 `AGENTS.md`。本目录包含 4 个独立子实验，改动子目录前**必读对应嵌套 `AGENTS.md`**。

## 子目录路由

| 目录 | 语言 | 职责 | 嵌套指南 |
| --- | --- | --- | --- |
| `pyivm/` | Python | 集合/Z-set 增量维护公式与单测 | 见 `README.md` |
| `dbsp/` | Python | DBSP 流算子与代数定律验证 | 见 `README.md` |
| `rust/` | Rust | DBSP 时间序列增量引擎 | [rust/AGENTS.md](rust/AGENTS.md) |
| `sql-verifier/` | Python/SQL | SQL/Iceberg 增量语义验证器 | [sql-verifier/AGENTS.md](sql-verifier/AGENTS.md) |

## 硬性不变量

1. **全离线可验证**：`pyivm`、`dbsp` 与 `rust` 的核心正确性测试不得依赖外部网络或数据库服务。
2. **代数不变式**：任何增量算子改动必须用“全量重算 == 增量积分”的对拍测试验证（含插入、删除、重复键与空批）。
3. **跨 lab 依赖白名单**：仅允许按 `tools/modules.toml` 声明引用 `query-optimizer`，禁止新增未声明的跨目录相对导入。

## 验证命令

```bash
python3 tools/lab.py test ivm
cargo test --manifest-path labs/ivm/rust/Cargo.toml
```

## 已知陷阱

- `pyivm/` 测试须在 `labs/ivm/` 目录内执行（或通过 `tools/lab.py test ivm`），避免包路径缺失。
- `rust/` 遵循根 `rustfmt.toml` 与 `clippy::undocumented_unsafe_blocks` 门禁，提交前运行 `cargo clippy --all-targets -- -D warnings`。
