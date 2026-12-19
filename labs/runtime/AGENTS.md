# AGENTS.md — labs/runtime（Tier 2 调度模型对照：Reactor vs Work-Stealing）

先读根 `RULES.md` 与 `AGENTS.md`。本目录包含两个独立 C++20 调度器实现，编辑前**必读对应嵌套 `AGENTS.md`**。

## 子目录路由

| 目录 | 调度模型 | 嵌套指南 |
| --- | --- | --- |
| `pool/` | Work-Stealing 线程池（纳入根 CMake 便携构建） | [pool/AGENTS.md](pool/AGENTS.md) |
| `reactor/` | 单线程事件循环 Reactor | [reactor/AGENTS.md](reactor/AGENTS.md) |

## 硬性不变量

1. **零外部依赖、全离线**：两套实现相互独立，不互相链接，也不依赖其他 lab 或 `cc/` 源码。
2. **并发与内存安全**：所有并发队列、任务窃取与生命周期变更须在本地通过对应 CTest（及可用的 ASan/TSan）验证，严禁裸 `owning` 指针或无界自旋泄漏线程。
3. **便携构建兼容**：修改 `pool/CMakeLists.txt` 不得破坏根 CMake `CCLAB_PORTABLE_ONLY=ON` 默认构建。

## 验证命令

```bash
cmake -S . -B build -DCCLAB_PORTABLE_ONLY=ON
cmake --build build --target pool_tests -j
python3 tools/lab.py test runtime
```

## 已知陷阱

- `pool/` 与 `reactor/` 各自包含历史说明文件，新增/修订工程规范统一收口在各自的 `AGENTS.md`，避免多份规则文件漂移。
