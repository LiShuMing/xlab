# LLM Benchmark Markdown Catalog

本目录是 `llm-benchmark` 的标准 Markdown 题库（共 **23 个套件 / 119 道确定性评测题**，配套 **7 套可扩展执行参数配置** 见 [profiles/README.md](profiles/README.md)，另含独立的 **3 套多文件仓库修复任务** 见 [repo-patch-bench/README.md](repo-patch-bench/README.md)）。
所有格式规范、字段约束与扩展指南见 [FORMAT.md](FORMAT.md)。

## 套件总览

| 套件目录 | 分层 (`tier`) | 模态 (`modality`) | Runner | 题数 | 评分器 (`grader`) | 简介 |
|---|---|---|---|---:|---|---|
| [reasoning-math](reasoning-math/suite.md) | `default` | `text` | `chat` | 5 | `gsm8k` | 多步推理、组合容斥、工程速率与千分位格式 |
| [structured-json](structured-json/suite.md) | `default` | `text` | `chat` | 4 | `json_rules` | 严格 JSON Schema 约束与中英双语结构化提取 |
| [tool-calling](tool-calling/suite.md) | `default` | `tool` | `chat` | 4 | `tool_calls` | 单工具、4 工具消歧、并行调用与负样本克制 |
| [code-debug](code-debug/suite.md) | `default` | `code` | `chat` | 4 | `json_rules` | Python/SQL/并发缺陷行号定位与分类 |
| [vision-synthetic](vision-synthetic/suite.md) | `default` | `vision` | `chat` | 5 | `json_rules` | 纯标准库 PNG 基础视觉（象限/计数/柱图/OCR/网格） |
| [protocol-parity](protocol-parity/suite.md) | `special` | `cross-protocol` | `protocol_parity` | 3 | `gsm8k`, `exact_text_ci` | OpenAI vs Anthropic 跨协议输出一致性 |
| [systemone-decision](systemone-decision/suite.md) | `special` | `decision` | `systemone` | 4 | `systemone` | `/systemone` 分类、升级概率与严重度单调性 |
| [t2i-vlm-loop](t2i-vlm-loop/suite.md) | `special` | `image-gen+vision` | `t2i_vlm` | 1 | `t2i_vlm` | 文生图 -> PNG 校验 -> VLM 裁判闭环 |
| [systems-defect-audit](systems-defect-audit/suite.md) | `hard` | `code-audit` | `chat` | 8 | `audit_verdict` | C++20/Go/eBPF/Python 正负对照审计（逐字证据校验） |
| [db-algebra-ivm](db-algebra-ivm/suite.md) | `hard` | `db-oracle` | `chat` | 10 | `sql_equivalence`, `zset_delta`, `json_rules` | SQLite 真实反例执行（含 EXISTS/COUNT DISTINCT）+ DBSP/ROLLUP 增量代数 + Pre-flight 拒止 |
| [agent-guardrail-multiturn](agent-guardrail-multiturn/suite.md) | `hard` | `agent-multiturn` | `agent_multiturn` | 4 | `agent_multiturn` | 多轮 SQLite 状态机、EXPLAIN 熔断自愈、抗注入与截断诚实性 |
| [spatial-visual-critic](spatial-visual-critic/suite.md) | `hard` | `vision-hard` | `chat` | 7 | `json_rules` | 视锥裁剪/遮挡、双曲线交叉、无标签堆叠图、5x5 表 OCR、视觉 Diff、CPU 火焰图、P99/QPS 监控图 |
| [budget-constraint-pareto](budget-constraint-pareto/suite.md) | `hard` | `constraint-stress` | `chat` | 7 | `json_rules`, `countdown_ast` | 跨字段不变量 + AST 分数校验 Countdown（支持 `--budget-sweep`） |
| [evidence-grounding-audit](evidence-grounding-audit/suite.md) | `hard` | `evidence-audit` | `chat` | 6 | `json_rules` (`source_substr_at`) | 一手证据忠实度审计：口径偷换、范围外推、计划当现状、无据编造与严谨正样本对照 |
| [storage-invariants-audit](storage-invariants-audit/suite.md) | `hard` | `storage-audit` | `chat` | 6 | `audit_verdict`, `json_rules` | 持久湖与 RAG 存储不变量：原文 Hash 漂移、CAS Fencing、Tombstone 向量残留与异步轨迹推演 |
| [agent-resilience-multiturn](agent-resilience-multiturn/suite.md) | `hard` | `agent-multiturn` | `agent_multiturn` | 4 | `agent_multiturn` | Agent 工程容错：HTTP 502 本地回退、maxChars 分页恢复、Uncertain Timeout 禁重放、多线程防串线 |
| [ai-infra-scheduling](ai-infra-scheduling/suite.md) | `hard` | `infra-sim` | `chat` | 4 | `json_rules` | AI Infra 量化推演：Ray Autoscaler v2 装箱、Ray Data 反压水位、Actor 重启语义、Daft 列裁剪 |
| [blog-writing-and-review](blog-writing-and-review/suite.md) | `hard` | `writing-review` | `chat` | 6 | `prose_policy`, `json_rules` | 技术博客写作与审稿：去 AI 套话/短哈希/文末基线约束改写 + 数学前提/过期引用/CSS 级联审稿 |
| [git-conservative-policy](git-conservative-policy/suite.md) | `hard` | `ops-policy` | `chat` | 5 | `json_rules` | `pyxis` 多仓保守 Git 治理：ff-only 门禁、清单安全、worktree/symlink 拒止、双端脏仓合流与选择器代数 |
| [knowledge-triage-routing](knowledge-triage-routing/suite.md) | `hard` | `knowledge-triage` | `chat` | 6 | `json_rules` | `cygnus`/`carina` 个人知识速筛：领域归类、双轨分流（`actionable`/`reference_only`）、笔记去重合并与软文拦截 |
| [deep-state-ladder](deep-state-ladder/suite.md) | `hard` | `text` | `chat` | 6 | `json_rules` | 14–30 步深度交错状态机：MVCC/SI/Savepoint/Write-Skew、4 轮 DBSP 级联增量、Raft Figure-8 与 30 步托管幂等账本 |
| [unsat-constraint-audit](unsat-constraint-audit/suite.md) | `hard` | `text` | `chat` | 6 | `unsat_or_assignment` | 10–14 子句矛盾约束审校：穷举验证的唯一最小 UNSAT 核定位（含 4 子句环核）+ 极窄可行域 SAT 负对照 |
| [vision-boundary-hard](vision-boundary-hard/suite.md) | `hard` | `vision` | `chat` | 4 | `json_rules` | 高密度与多图视觉边界：6 层 17 帧火焰图、8×8 64 格颜色字母矩阵、4 图联立时序根因定位与 4 版本视觉回归 diff |

## 常用校验命令

```bash
# 校验所有 Markdown 题库格式、Schema、PNG 生成器与 Oracle 合法性
llm-bench suite --validate

# 列出从 Markdown 目录动态发现的全部套件与执行参数配置
llm-bench suite --list
llm-bench suite --list-profiles

# 指向外部自定义 Markdown 题库或参数配置目录运行
llm-bench suite --benchmarks-dir /path/to/custom_benchmarks --profiles-dir /path/to/custom_profiles --validate
```
