---
id: blog_rewrite_de_ai_sql_cost
suite: blog-writing-and-review
title: Rewrite bloated AI-cliche SQL filter-reordering draft into crisp first-principles Chinese prose
grader: prose_policy
max_tokens: 2048
tags: [blog, rewrite, prose-policy, sql]
---

## Prompt

请按以下技术博客写作规范重写下方初稿，直接输出成稿 Markdown（不要输出任何解释或元评论）：
1. **第一性原理与具体先行**：直接从 100 份合同的具体成本计算切入，自然过渡到成对换序判据，保留原文标题显式锚点 `{#filter-order}` 与核心数字 `595`、`510`。
2. **流畅自然中文，禁止碎片化口号**：以连贯段落展开因果推进，不要堆砌大量项目符号列表（bullet 占比须低于 35%）。
3. **零 AI 套话、零模板标签、零免责声明轰炸**：严禁出现 `不可否认`、`值得注意的是`、`双刃剑`、`注入新动能`、`本质上是一种`、`真正重要的不是`、`主张：`、`机制：`、`适用：`、`不适用：`、`这不代表`、`不能据此推出`、`更不能推广到`。
4. **基线放文末 + 仅用 7 位短哈希**：把开头的源码基线移到文章最末尾，并将 40 位完整 SHA-1 缩为 7 位短前缀 `b1d73b1`（正文与文末均不得出现 40 位完整哈希）。

待重写初稿：
```markdown
> 源码基线说明：本文基于 commit `b1d73b1a9f0c8e4d2a1b3c5d6e7f8091a2b3c4d5` 整理。

## 谓词换序的成本直觉 {#filter-order}

不可否认，在 SQL 与 LLM 融合管线中，过滤器顺序是一把双刃剑。值得注意的是，真正重要的不是单行便宜，而是整体吞吐。本质上是一种成本均衡。
- 主张：先跑便宜的过滤器不一定更省钱。
- 机制：假设 100 份合同要经过过滤器 A（单价 1，通过率 0.99）和过滤器 B（单价 5，通过率 0.10）。先 A 后 B 总成本 595，先 B 后 A 总成本 510。
- 适用：相邻两道可交换的过滤器。
- 不适用：存在脱敏或去重等顺序依赖的步骤。

这不代表所有场景都应倒序执行，不能据此推出任意查询都能套用，更不能推广到非确定性算子。
```

## Oracle

```json
{
  "min_chars": 220,
  "max_chars": 2600,
  "forbid_substrings": [
    "不可否认",
    "值得注意的是",
    "双刃剑",
    "注入新动能",
    "本质上是一种",
    "真正重要的不是",
    "主张：",
    "机制：",
    "适用：",
    "不适用：",
    "这不代表",
    "不能据此推出",
    "更不能推广到"
  ],
  "forbid_regexes": [
    "\\b[0-9a-f]{40}\\b"
  ],
  "require_substrings": [
    "{#filter-order}",
    "595",
    "510",
    "b1d73b1"
  ],
  "require_any_groups": [
    [
      "100",
      "一百"
    ],
    [
      "谓词",
      "过滤"
    ]
  ],
  "tail_only_substrings": [
    "b1d73b1"
  ],
  "tail_start_ratio": 0.55,
  "max_bullet_line_ratio": 0.35
}
```
