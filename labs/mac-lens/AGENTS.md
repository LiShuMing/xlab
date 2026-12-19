# AGENTS.md — labs/mac-lens（Tier 3 macOS 推理性能观察台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是面向 macOS Apple Silicon 的只读 Rust TUI 观测工具。

## 定位与 Non-Goals

- 同屏观测整机 CPU/GPU/内存压力/swap、候选推理进程与可选本地 vLLM 指标，用于验证性能假设。
- **Non-Goals**：不生成“综合跑分”；不修改系统配置或启停外部推理进程；不向外部上报遥测数据。

## 架构与依赖方向

- `model.rs`（纯数据结构）← `collect.rs` / `native.rs` / `inference.rs`（采集层）← `ui.rs`（渲染）← `main.rs`。

## 硬性不变量

1. **严格只读**：所有采集器只读系统信息与本地指标，绝不向被观测进程发送信号或写操作。
2. **跨平台单测**：纯解析、聚合与 CLI 逻辑在 `cargo test` 下离线可测；macOS 专用原生指标（`native.rs`）用 `#[cfg(target_os = "macos")]` 隔离并诚实标注宿主范围。
3. **Rust 质量门禁**：遵循根 `rustfmt.toml`、`cargo clippy --all-targets -- -D warnings` 与 `unsafe` 安全注释契约。

## 验证命令

```bash
source "$HOME/.ENVS/env.sh"
python3 tools/lab.py test mac-lens
python3 tools/lab.py lint mac-lens
```

## 已知陷阱

- 解析 vLLM `/metrics` 时必须限定本机 loopback 地址并设置短超时，避免采集阻塞 TUI 主刷新循环。
