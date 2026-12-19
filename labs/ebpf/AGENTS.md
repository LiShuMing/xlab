# AGENTS.md — labs/ebpf（Tier 3 Linux 6.12+/7.0 eBPF 实机实验台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录包含 4 组递进式内核可观测与数据面实验。

## 结构与前置条件

- `01-bpftrace/`（Page Cache 与 Futex 延迟拆解）、`02-sched-ext/`（双 DSQ 调度器）、`03-core-ringbuf/`（libbpf CO-RE + Verifier 拒绝画廊）、`04-net-xdp/`（`tc netem` + XDP）。
- **宿主要求**：实机挂载需要 Linux 6.12+/7.0、BTF、clang/llvm、`bpftrace`、`libbpf` 及特权能力（`CAP_BPF`/`CAP_SYS_ADMIN`）；纯 Python 辅助脚本（`scripts/`）可在任意主机离线单测。

## 硬性不变量

1. **安全不扰宿主**：严禁未经用户明确授权在开发机上挂载 `sched_ext` 调度器、修改真实网卡 XDP 规则或执行 `sudo` 加载内核程序。
2. **离线脚本与内核态解耦**：`scripts/` 辅助工具与教程跟踪逻辑必须保持离线可测（`python3 tools/lab.py test ebpf`）。
3. **产物隔离**：生成的 `vmlinux.h`、`.bpf.o`、追踪日志统一写入 `.local/` 或被忽略构建目录，严禁提交二进制。

## 验证命令

```bash
python3 tools/lab.py test ebpf
python3 tools/lab.py doctor ebpf
python3 tools/lab.py lint ebpf
```

## 已知陷阱

- `03-core-ringbuf/` 中故意触发 Verifier 拒绝的负例不可“顺手修掉”，它们是教学画廊的预期失败样例。
