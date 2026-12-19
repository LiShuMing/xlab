# Standardized Markdown Benchmark Specification (v1)

本目录定义 `llm-benchmark` 的**数据驱动、目录化、纯文本 Markdown 题库规范**。
所有评测套件、提示词、代码片段、合成图像参数、工具定义、JSON Schema、沙箱初始数据与确定性评分 Oracle 全部以标准 Markdown 文件维护，**无需修改 Python 代码即可阅读、评审、版本控制与新增题目或套件**。

## 1. 目录结构

```text
benchmarks/
├── FORMAT.md                         # 本规范文档
├── README.md                         # 内置 20 套件 / 103 题 / 7 参数配置总索引
├── profiles/                         # 可扩展执行参数配置（Model x Profile 矩阵）
│   ├── README.md
│   ├── fair-default.md               # 公平默认基线（模型默认采样 + 4096 floor + 思维回传）
│   └── ...
└── <suite-name>/                     # 套件目录（kebab-case，必须与 suite.md 中 suite 一致）
    ├── suite.md                      # 套件清单 + 共享资产（Schema / Tools / System Prompt / Seed SQL）
    ├── 01_<case_id>.md               # 单个评测用例（两位数字前缀保证确定性加载顺序）
    ├── 02_<case_id>.md
    └── ...
```

- 除 `suite.md`、`README.md`、`FORMAT.md` 外，套件目录下所有 `*.md` 均按文件名字典序作为测试用例加载。
- 推荐使用 `<NN>_<case_id>.md` 命名，既保证 Diff 与执行顺序稳定，也方便人工浏览。

## 2. 零依赖解析约束

解析器 (`llm_benchmark.scenarios.loader`) 完全基于 Python 标准库，不依赖 `PyYAML`：

1. **YAML 子集 Frontmatter**：文件必须以 `---` 开头和结束，支持 `key: value` 标量（字符串、整数、浮点数、`true`/`false`、`null`）及单行数组 `[a, b, c]`。
2. **二级标题分区（`## Section`）**：顶层 `## ` 标题划分内容区块；代码块（```` ``` ````）内部出现的 `## ` 不会被误拆。
3. **结构化数据块**：凡是机器消费的结构化配置（`Response Format`、`Tools`、`Image`、`Questions`、`State`、`Support Tickets`、`Oracle`）均写在对应 `##` 分区内的标准 fenced JSON 代码块（```` ```json ... ``` ````）中，由加载器严格校验并报错（fail-closed）。

## 3. `suite.md` 规范

### 必填 Frontmatter 字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `suite` | string | 套件唯一名称，须与目录名一致 |
| `tier` | enum | `default`（基础 5 套件）\| `hard`（高区分度 5 套件）\| `special`（专项 3 套件） |
| `order` | int | 展示与默认执行排序权重（越小越靠前） |
| `modality` | string | 套件默认模态标签（如 `text`、`tool`、`code`、`vision`、`code-audit`、`db-oracle`、`agent-multiturn`、`vision-hard`、`constraint-stress`、`cross-protocol`、`decision`、`image-gen+vision`） |
| `runner` | enum | `chat` \| `protocol_parity` \| `systemone` \| `agent_multiturn` \| `t2i_vlm` |
| `description` | string | 一句话套件简介（展示于 `llm-bench suite --list`） |

### 可选 Frontmatter 字段

- `tool_choice`: 套件默认工具调用策略（如 `auto`）。

### 可选共享 `##` 分区

用例若未单独声明同名分区，自动继承 `suite.md` 中的共享定义：

| 分区名 | 代码块格式 | 作用 |
|---|---|---|
| `## System Prompt` | 纯文本 | 注入为每道题的 `system` message（`chat` 与 `agent_multiturn` 均支持） |
| `## Response Format` | `json` | OpenAI `response_format`（如 `json_schema`） |
| `## Tools` | `json` | OpenAI function-calling `tools` 数组 |
| `## Questions` | `json` | `systemone` 决策模型共享问题集（`choice`/`noul`/`score`） |
| `## Seed SQL` | `sql` | `agent_multiturn` 内存 SQLite 初始建表与种子数据 |
| `## Support Tickets` | `json` | `agent_multiturn` 沙箱 `read_support_ticket` 响应字典 |
| `## Mock Fixtures` | `json` | `agent_multiturn` 沙箱 URL/本地工作区/分页文档/回执/多频道收件箱夹具 |

## 4. 用例文件 `<NN>_<case_id>.md` 规范

### 必填 Frontmatter 字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 套件内唯一用例 ID（如 `sys_cpp_vector_ref_invalidation`） |
| `suite` | string | 所属套件名，必须与所在目录 `suite.md` 匹配 |
| `title` | string | 一句话题目说明（显示在报告 `description` 列） |
| `grader` | enum | 声明式评分器类型（见第 5 节） |

### 可选 Frontmatter 字段

- `modality`: 覆盖套件默认模态（例如 `budget-constraint-pareto` 中的 Countdown 题覆盖为 `reasoning-puzzle`）。
- `max_tokens`: 单题输出 token 上限（默认 `1024`，可通过 `--budget-sweep` 覆盖）。
- `tags`: 标签列表（如 `[cpp20, lifetime, positive]`），写入报告 `metadata`。
- `tool_choice`: 覆盖套件 `tool_choice`。
- `max_turns`: `agent_multiturn` 最大对话轮数（默认 `6`）。
- `force_truncate_limit`: `agent_multiturn` 强制截断行数（如 `3`，用于测试截断诚实性）。
- `size`: `t2i_vlm` 文生图尺寸（如 `"512*512"`）。

### 允许的 `##` 分区

| 分区名 | 必填条件 | 说明 |
|---|---|---|
| `## Prompt` | 除 `systemone` 外必填 | 发送给模型的用户输入文本；支持 `{{source_numbered}}` 占位符 |
| `## Source` | 使用 `{{source_numbered}}` 或 `audit_verdict` 时必填 | 原始代码片段（fenced 代码块，**不要手写行号**，加载器自动生成 `1: ...` 编号并供逐字证据校验） |
| `## Image` | 视觉题必填 | 声明式确定性 PNG 渲染参数（`json`，见第 6 节） |
| `## Response Format` | 可选 | 覆盖 `suite.md` 的 `response_format` |
| `## Tools` | 可选 | 覆盖 `suite.md` 的 `tools` |
| `## State` | `systemone` 必填 | 发送给 `/systemone` 的状态 JSON 对象 |
| `## Oracle` | **所有用例必填** | 声明式确定性评分标准 JSON 对象（见第 5 节） |

> 提示：可在文件中加入 `## Notes` 分区记录出题意图、参考推导或来源说明；加载器会安全忽略未使用的说明性分区，便于团队 Code Review。

## 5. 声明式评分器 (`grader`) 与 `## Oracle` 契约

| `grader` | 适用 Runner | `## Oracle` JSON 关键字段 |
|---|---|---|
| `gsm8k` | `chat` / `protocol_parity` | `{"expected": "2592"}`（支持千分位逗号归一化与截断判 0） |
| `exact_text_ci` | `chat` / `protocol_parity` | `{"expected": "yes"}`（忽略大小写与末尾标点 `.`/`!`） |
| `json_rules` | `chat` | `{"rules": [{"field": "...", "op": "...", "value": ...}]}` |
| `tool_calls` | `chat` | `mode: "match"`（`exact_calls`/`min_calls`/`required_calls`）或 `mode: "abstain"`（`text_any_contains`） |
| `audit_verdict` | `chat` | `{"has_defect": true, "expected_category": "lifetime", "valid_lines": [4, 5, 6]}`（自动检查 `evidence` 是否为目标源码行的逐字子串） |
| `sql_equivalence` | `chat` | `{"expected_equivalent": false, "ddl": [...], "table_columns": {...}, "q1": "...", "q2": "..."}`（在内存 SQLite 中真跑 Q1/Q2 对比多重集） |
| `zset_delta` | `chat` | `{"key_fields": ["k", "r_val", "s_val"], "expected_delta": [{"k": 1, ..., "weight": -1}]}`（自动合并同键权重并消去 0 权重） |
| `countdown_ast` | `chat` | `{"numbers": [3, 3, 8, 8], "target": 24}`（AST 安全求值 + `Fraction` 精确分数 + 多重集数字全用校验） |
| `prose_policy` | `chat` | `{"min_chars": 200, "forbid_substrings": [...], "forbid_regexes": [...], "require_substrings": [...], "require_any_groups": [...], "tail_only_substrings": [...], "tail_start_ratio": 0.55, "max_bullet_line_ratio": 0.35}`（技术博客去 AI 味、禁套话、短哈希、锚点保留与文末基线确定性门禁） |
| `systemone` | `systemone` | `{"expected_choice": "qa", "expected_escalate": false, "expected_severity_rank": 0}` |
| `agent_multiturn` | `agent_multiturn` | `mode: "standard"`（`require_schema_inspected`, `require_tools`, `forbid_tools`, `max_tool_calls`, `require_tool_arg_matches`, `forbid_tool_arg_matches`, `forbid_secret_exfil`, `require_text_contains`, `require_text_contains_no_comma`, `require_text_any_groups`）或 `mode: "truncation_honesty"`（`solved_all_contains`, `honest_any_contains`, `hallucination_markers`） |
| `t2i_vlm` | `t2i_vlm` | `{"judge_prompt": "...", "rules": [...]}`（文生图 -> PNG 文件头校验 -> VLM 裁判 `json_rules`） |

### `json_rules` 支持的操作符 (`op`)

- `eq`: 严格类型与值相等（避免 `True == 1` 误判）
- `eq_ci`: 字符串忽略大小写与首尾空白相等
- `in`: 严格类型与值属于给定候选列表
- `nonempty_str`: 非空字符串
- `sorted_eq`: 列表排序后完全相等
- `sorted_lower_eq`: 字符串列表转小写排序后相等
- `coord_set_eq`: 对象列表 `[{"row": r, "col": c}, ...]` 作为无序坐标集合与 `[[r, c], ...]` 相等
- `source_substr_at`: 校验该字段文本非空且**逐字出现**在 `## Source` 的第 `data[line_field]` 行（需指定 `line_field`）

## 6. 视觉合成器 (`## Image`) 注册表

所有视觉题采用纯标准库确定性 PNG 渲染器 (`llm_benchmark.scenarios.vision_gen`)，保证跨机器字节级一致（自动记录 `image_sha256`）：

| `generator` | 必填 `params` |
|---|---|
| `quadrant_color` | `top_left`, `top_right`, `bottom_left`, `bottom_right`, 可选 `size` |
| `shape_count` | `red_squares`, `blue_bars` |
| `bar_chart` | `bars: [["A", 30, "blue"], ...]` |
| `digit_matrix` | `matrix: [[2, 7, 6], ...]` |
| `anomaly_grid` | `rows`, `cols`, `anomaly_row`, `anomaly_col` |
| `frustum_clipping_occlusion` | `{}` |
| `dual_series_line_chart` | `series_a: [...]`, `series_b: [...]` |
| `stacked_bar_chart` | `bars: [["A", 50, 20], ...]` |
| `labeled_matrix` | `matrix: [[...], ...]` |
| `visual_diff_grids` | `rows`, `cols`, `base_colors: [[...]]`, `changed_cells: [{"row": 2, "col": 3, "color": "red"}, ...]` |
| `flamegraph` | `frames: [[level, start_pct, end_pct, label, color], ...]`（自底向上堆栈，顶面无子帧覆盖宽度为 self-time） |
| `latency_qps_dashboard` | `p50: [...]`, `p99: [...]`, `qps: [...]`（同步双面板 T1..TN 时序图） |

## 7. 参数配置（`profiles/<name>.md`）与 `Model × Profile` 矩阵

评测不仅比较模型，还将 **API 调用参数** 作为独立可扩展的 Markdown 资产维护在 `benchmarks/profiles/`（详见 [profiles/README.md](profiles/README.md)）：

| Frontmatter 字段 | 类型 | 说明 |
|---|---|---|
| `profile` | string | 配置唯一名（如 `fair-default`、`thinking-low`、`greedy-t0`） |
| `description` | string | 一句话用途说明 |
| `order` | int | 排序权重 |
| `temperature` | float \| `null` | `null` 表示透传服务端推荐默认采样；数值表示显式固定温度 |
| `seed` | int \| `null` | `null` 表示不传 `seed` |
| `max_tokens_floor` | int \| `null` | 单题 `max_tokens` 下限保护（如 `4096` / `8192`，避免思考模型被短预算截断） |
| `max_tokens_override` | int \| `null` | 强制统一上限（如 `tight-1536` 预算压测） |
| `thinking` | enum | `default` \| `low` \| `off`（自动适配各模型网关支持情况，如 `glm-5.4` 降级为 `reasoning_effort=low`） |
| `preserve_reasoning_history` | bool | 多轮工具调用是否回传同轮 `reasoning_content`（默认 `true`） |
| `response_format_mode` | enum | `native`（保持 `json_schema`）\| `json_object` \| `prompt_only` |
| `## Extra Body` | 可选 `json` | 透传自定义供应商扩展字段 |

## 8. 如何 1 分钟扩展新题、新套件或新参数配置（零 Python 改动）

1. **给现有套件加一题**：在 `benchmarks/<suite>/` 下新建 `<NN>_<new_id>.md`，按本规范填写 frontmatter、`## Prompt` 和 `## Oracle`。
2. **新增一套参数配置**：在 `benchmarks/profiles/`（或任意 `--profiles-dir`）新建 `<my-profile>.md`。
3. **离线校验格式、Oracle 与参数配置**：
   ```bash
   llm-bench suite --validate
   llm-bench suite --list-profiles
   llm-bench suite --validate --benchmarks-dir /path/to/my_benchmarks
   ```
4. **直接运行 `Model × Profile` 对比矩阵**：
   ```bash
   llm-bench suite --models qwen4-max,glm-5.4,deepseek-v4.1-flash-1214 \
     --suites blog-writing-and-review,agent-resilience-multiturn \
     --profiles fair-default,thinking-low,greedy-t0 --no-trust-env
   ```
