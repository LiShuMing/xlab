# AGENTS.md — labs/cache（Tier 2 缓存淘汰与准入实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是确定性缓存策略对照实验台（C++17 + Python 离线报告）。

## 定位与 Non-Goals

- 对比 LRU / LFU / S3-FIFO / TinyLFU 等淘汰与准入策略在确定性轨迹下的命中率与开销。
- **Non-Goals**：不接入外部缓存服务（Redis/Memcached）或联网下载数据集；不引入第三方 C++/Python 依赖。

## 架构与依赖方向

- C++：`reference_lru.h` / `policies.h` / `workloads.h` ← `bench.cc`。
- Python：`tools/` 复用 `labs/libs/report_ui/` 与 `labs/libs/bench_report/`（已在 `tools/modules.toml` 声明 `allowed_deps`），报告可交给 `labs/lab-viewer` 聚合。

## 硬性不变量

1. **零第三方依赖、完全离线**：构建与测试只用 C++17 / CMake / Python 标准库。
2. **确定性轨迹**：相同 `cases.json` 与随机种子下，各策略命中率计数必须可复现；新策略须与 `reference_lru.h` 做基础正确性对拍。
3. **格式与产物隔离**：Python 代码遵循 `ruff_format = true`；临时基准产物与 HTML 报告输出至 `.local/` 或被忽略的构建目录。

## 验证命令

```bash
python3 tools/lab.py test cache
python3 tools/lab.py lint cache
make -C labs/cache test
```

## 已知陷阱

- 修改 `cases.json` 或报告表格列时，同步验证 `labs/cache/tests/test_tools.py` 与 `labs/libs/report_ui/report_ui_test.cjs`。
