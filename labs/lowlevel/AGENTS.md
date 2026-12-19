# AGENTS.md — labs/lowlevel（Tier 3 SIMD、NASM 汇编与 LLVM IR 实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录通过三组独立子实验观察标量、SIMD、汇编与 LLVM Pass 的代码形状。

## 结构与前置条件

- `simd/`（标量 / SSE / AVX2 向量化对照）、`nasm/`（x86-64 NASM 系统调用与 libc 链接）、`llvm/`（LLVM IR 与自写优化 Pass 插件）。
- **宿主要求**：x86-64 Linux（AVX2）、`nasm` 2.x、LLVM 18 开发包；非目标架构或缺少工具时须如实报告 `blocked`/`skipped`。

## 硬性不变量

1. **三组互不耦合、全离线**：`simd/`、`nasm/`、`llvm/` 各自拥有独立 `Makefile`，不联网下载依赖。
2. **数值等价先于加速比**：SIMD 与 LLVM Pass 优化结果必须与标量基线做逐元素校验（含非向量宽度对齐的尾部元素）。
3. **编译产物隔离**：`.o`、`.s` 中间产物与可执行文件留在各子目录被忽略的 `bin/`，不提交二进制。

## 验证命令

```bash
python3 tools/lab.py doctor lowlevel
```

## 已知陷阱

- `simd/` 编译标志（如 `-mavx2 -mfma`）若在不具备对应指令集的 CPU 上执行会触发 `SIGILL`，运行前应先核对 `/proc/cpuinfo`。
