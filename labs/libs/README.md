# `labs/libs/` — 跨实验共享基础设施库

本目录收口 `labs/` 下多个主题实验共用的最小零依赖基础模块，遵循 `labs/README.md` 中“共享代码只能上提，不得跨主题横向引用”的隔离约定。

## 目录结构

| 模块 | 语言 / 依赖 | 职责 | 校验入口 |
| --- | --- | --- | --- |
| [`report_ui/`](report_ui/) | Vanilla JS（零依赖） | 离线 HTML 报告表格搜索、筛选、数值排序、重置与锚点展开交互（单一真源，供 `labs/cache` 与 `labs/hashmap` 复用） | `node labs/libs/report_ui/report_ui_test.cjs` |
| [`bench_report/`](bench_report/) | Python 3.11+ 纯标准库 | 统一 `sha256_file`、安全子进程封装（显式 `check`/`timeout`）、东八区时间戳、原子 JSON 写入、确定性随机种子、`bench-report-v1` JSON Envelope 构建与校验 | `python3 -m unittest discover -s labs/libs/bench_report/tests -p 'test_*.py' -v` |

## 快速验证

```sh
# 1. 前端报告交互脚本单测
node labs/libs/report_ui/report_ui_test.cjs

# 2. Python 基准脚手架与 bench-report-v1 契约单测
python3 -m unittest discover -s labs/libs/bench_report/tests -p 'test_*.py' -v
```

## 放置约束

- 仅收纳至少被 2 个独立实验复用的稳定基础设施；单实验内部辅助继续留在 `labs/<topic>/common/` 或 `labs/<topic>/tools/`。
- 保持零第三方依赖与离线可测试，不得引入指向宿主私密路径或兄弟语言目录的耦合。
