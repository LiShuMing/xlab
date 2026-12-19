# AGENTS.md — labs/linux（Tier 3 内核机制用户态镜像与 kernel-lens）

先读根 `RULES.md` 与 `AGENTS.md`。本目录用轻量用户态代码演示内核页表/TLB/RCU 机制，并附带 Rust `kernel-lens` 观测工具。

## 结构与前置条件

- `pagetable/`（延迟缺页、页表遍历、TLB 行为）、`rcu/`（RCU 宽限期模拟）、`kernel-lens/`（Rust 系统配置与观测 CLI）。
- **宿主要求**：Linux 用户态（无需 root/QEMU）；`kernel-lens/` 需 Rust 1.94+ 工具链。

## 硬性不变量

1. **零特权、全离线**：所有实验仅在用户态运行，不修改内核参数、不依赖 root 或外网。
2. **Rust 质量门禁**：`kernel-lens/` 须满足 `rustfmt`、`clippy::undocumented_unsafe_blocks` 与 `cargo test`。
3. **产物隔离**：C 可执行文件输出到被忽略的 `bin/`，Rust 产物复用 `CARGO_TARGET_DIR`，严禁提交二进制。

## 验证命令

```bash
source "$HOME/.ENVS/env.sh"
python3 tools/lab.py test linux
make -C labs/linux all && make -C labs/linux run_rcu
```

## 已知陷阱

- `pagetable/` 的 RSS 与缺页统计强依赖 Linux `/proc/self/statm` 与 `getrusage`，在非 Linux 宿主上不可直接构建验证。
