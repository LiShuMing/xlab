# AGENTS.md — labs/counting（Tier 2 并行计数器与硬件行为实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录复现 `perfbook` 第 5 章 7 种并行计数器及缓存行伪共享/ARM64 LSE 行为。

## 定位与 Non-Goals

- 展示原子加、Per-Thread、近似/原子/信号窃取上限与 Striped 计数器的正确性、扩展性与汇编差异。
- **Non-Goals**：不封装为通用并发库；不依赖第三方 C/Python 包或联网环境。

## 架构与依赖方向

- `common/` ← `impl/`（各策略实现互不依赖）← `tests/` & `bench/`；`tools/` 复用 `labs/libs` 生成 `bench-report-v1` 报告。

## 硬性不变量

1. **零依赖教学目标**：C11/pthread 纯标准实现，允许手写底层原子/信号机制。
2. **正确性优先于吞吐**：任何并发计数器改动必须通过 `make -C labs/counting test`（有 TSan 环境时额外跑 `test-tsan`）。
3. **架构差异显式标注**：ARM64 LL/SC vs LSE 与 128B 缓存行结论须绑定实际运行架构与编译参数，严禁跨架构套用旧数据。
4. **格式门禁**：`tools/` 与 `tests/` Python 代码遵守 `ruff_format = true`；运行产物落入 `.local/`。

## 验证命令

```bash
python3 tools/lab.py test counting
python3 tools/lab.py lint counting
make -C labs/counting test
```

## 已知陷阱

- 信号窃取计数器涉及异步信号安全（async-signal-safe）约束，信号处理器内严禁调用非安全 libc 函数或获取互斥锁。
