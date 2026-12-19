# AGENTS.md — labs/slatedb-oss（Tier 1 存算分离对象存储 LSM）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是 SlateDB + OpenDAL 直连对象存储的 Tier 1 验证与服务原型。

## 定位与 Non-Goals

- 验证 `SlateDB -> object_store_opendal -> opendal(oss/memory)` 的 6 阶段存算分离语义（原子 CAS、冷重启、无状态 Reader、Writer Fencing、Checkpoint、Foyer 缓存与 HTTP KV 服务）。
- **Non-Goals**：不默认连接真实云端 OSS；不在此仓库维护生产多租户集群运维脚本。

## 架构与依赖方向

- Rust：`config` / `store`（`Arc<dyn ObjectStore>` 抽象）← `e2e` / `bench` / `serve` ← `main`。业务路径不直接耦合具体云 SDK。
- Python：`compare/duckdb_oss_compare.py` 为独立同桶对比脚本，遵守 `ruff_format = true`。

## 硬性不变量

1. **离线优先**：`cargo test` 默认使用 `InMemory` ObjectStore 跑通全部 6 阶段，零网络、零凭据。
2. **Writer Fencing 不可退化**：OSS 桶必须保持未开启 Versioning（否则 `x-oss-forbid-overwrite: true` 会被静默忽略导致脑裂）；保留 Stage 1 CAS 启动自检。
3. **凭据与数据安全**：仅从环境变量或本机 `$HOME/.env` 读取 `SLATEDB_OSS_*`；真实 OSS 验证必须带自动清理（除非显式 `--keep-data`），报告写入 `.local/`。
4. **Rust 质量门禁**：`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` 零告警；`unsafe` 块必须有 `// SAFETY:` 说明。

## 验证命令

```bash
source "$HOME/.ENVS/env.sh"
python3 tools/lab.py test slatedb-oss
python3 tools/lab.py lint slatedb-oss
```

## 已知陷阱

- 切勿在 `RetryingObjectStore` 外层盲目叠加对 `PutMode::Create` 的二次重试，否则超时重发可能把 `AlreadyExists` 误吞或误判。
- HTTP `serve` 测试必须绑定 loopback（`127.0.0.1:0`），不得写死公网地址或外部端口。
