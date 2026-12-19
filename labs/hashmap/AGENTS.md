# AGENTS.md — labs/hashmap（Tier 2 哈希表策略与 Perfect Hash 实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是单线程哈希表布局与探测策略的性能实验台（C++23 + Python 离线报告）。

## 定位与 Non-Goals

- 对比开放寻址、SwissTable/状态布局及固定键 perfect hash 在确定性工作负载下的吞吐、探测长度与内存占用。
- **Non-Goals**：不包含并发/无锁哈希表；不下载外部依赖或联网拉取语料。

## 架构与依赖方向

- C++：`maps/`（各实现独立，遵循统一接口）← `bench/` & `tests/`。
- Python：`tools/` 复用 `labs/libs/`（`allowed_deps = ["libs", "lab-viewer"]`）生成离线 HTML/JSON 报告。

## 硬性不变量

1. **零外部依赖、完全离线**：仅使用 C++23 / CMake / Python 标准库。
2. **状态布局文档同步**：变更表槽状态编码或特化策略时，同步更新 `STATE_LAYOUTS.md` / `SPECIALIZATIONS.md`。
3. **正确性先于基准**：任何查找/删除/墓碑回收改动必须先跑完整 `make -C labs/hashmap test`（含删除后再插入与高负载因子边界）。
4. **格式门禁**：Python 工具与测试启用 `ruff_format = true`；运行产物写入 `.local/` 或构建目录。

## 验证命令

```bash
python3 tools/lab.py test hashmap
python3 tools/lab.py lint hashmap
make -C labs/hashmap test
```

## 已知陷阱

- 删除路径漏维护墓碑计数或未正确触发 rehash 会导致满表死循环，务必覆盖反复 insert/erase 循环用例。
