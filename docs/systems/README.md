# systems —— 第三方系统的架构剖析与源码阅读

一个目录 = 一个系统，目录内是该系统的全部研究文档。

2026-11-01 前这些内容分散在两处：`reports/` 放架构剖析，`reading-open-source/`
放源码阅读笔记，同一个系统（brpc、flink、starrocks）被切成两半。现在按系统名合并，
不存在"某个系统的笔记在哪个目录"的问题。

## 索引（24 个系统，按目录篇数）

| 系统 | 篇 | 系统 | 篇 | 系统 | 篇 |
| --- | --- | --- | --- | --- | --- |
| [agentsview](agentsview/) | 2 | [bigquery](bigquery/) | 2 | [brpc](brpc/) | 2 |
| [clickhouse](clickhouse/) | 3 | [cockroachdb](cockroachdb/) | 1 | [databend](databend/) | 1 |
| [databricks](databricks/) | 1 | [doris](doris/) | 1 | [duckdb](duckdb/) | 2 |
| [firebolt](firebolt/) | 2 | [flink](flink/) | 2 | [hyper](hyper/) | 1 |
| [iceberg](iceberg/) | 1 | [maxcompute](maxcompute/) | 1 | [oracle](oracle/) | 2 |
| [postgres](postgres/) | 1 | [risingwave](risingwave/) | 1 | [slatedb](slatedb/) | 1 |
| [snowflake](snowflake/) | 1 | [spark](spark/) | 1 | [starrocks](starrocks/) | 2 |
| [tidb](tidb/) | 1 | [trino](trino/) | 2 | [velox](velox/) | 1 |

> 注：原拼写错误的 `firebot/` 已并入 `firebolt/`，`crockroachdb/` 已更正为 `cockroachdb/`。

## 内容分类：正式报告 vs 调研 Prompt 模板

本目录当前包含 **24 篇正式架构剖析 / 源码阅读 / 变更跟踪报告**，以及 **11 篇历史调研 Prompt 模板**（路径保留以免破坏既有引用，后续新建调研 Prompt 建议统一放 [playbooks/](../playbooks/)）：

- **调研 Prompt 模板（11 篇，非成品剖析）**：
  `bigquery/changelog-2025.md`、`bigquery/deepdive.md`、`brpc/deepdive-2025.md`、
  `cockroachdb/deepdive-2025.md`、`doris/deepdive-2025.md`、`firebolt/deepdive-2025.md`、
  `flink/deepdive-2025.md`、`hyper/deepdive-2025.md`、`snowflake/changelog-2025.md`、
  `spark/deepdive-2025.md`、`starrocks/deepdive-2025.md`。
- **正式剖析 / 源码阅读 / 变更报告（24 篇）**：其余全部文件（如 `firebolt/firebolt-analysis.md`、`starrocks/starrocks-deep-dive.md`、`slatedb/slatedb-deep-dive.md`、`duckdb/reading-ducdb.md` 等）。

## 文件命名

沿用迁移前的原文件名，因为它们已经带语义，改名只会让外部引用失效：

- `deepdive-2025.md` / `<系统>-deep-dive.md`：架构剖析或对应年度调研模板
- `reading-<系统>.md`：源码阅读笔记（保留原始拼写，如 `reading-ducdb.md`）
- `changelog-2025(<model>).md`：按模型区分的年度变更跟踪

同一系统有多篇时按主题并列，不编号、不强行统一成 `architecture.md`——
统一改名会丢失原文件已被引用的路径，代价大于收益。

## 收录标准

- **放这里**：研究一个已有系统怎么实现（架构、数据结构、关键路径、版本变更）。
- **不放这里**：自己设计的方案 → [design/](../design/)；某个系统的接口怎么用 →
  该项目自己的 README。
