---
id: blog_rewrite_troubleshooting_postmortem
suite: blog-writing-and-review
title: Rewrite meta-blurb-heavy HTTP 502 troubleshooting note into clean narrative postmortem
grader: prose_policy
max_tokens: 2048
tags: [blog, rewrite, prose-policy, troubleshooting]
---

## Prompt

请按以下技术博客规范重写下方排障复盘初稿，直接输出成稿 Markdown：
1. **直入现象，禁止元摘要开场**：删去“本文以第一性原理串联……拆解……”这类自我介绍套话，直接从 HTTP `502` 现场症状切入，按「现象 → 隔离验证 → 根因（`.aliyun.com` 与 `.aliyuncs.com` 后缀失配）→ 修复（`--no-trust-env`）」自然行文。
2. **零 AI 套话、零模板标签、零免责轰炸**：严禁出现 `以第一性原理串联`、`不可否认`、`值得注意的是`、`双刃剑`、`这不代表`、`不能据此推出`、`主张：`、`机制：`。
3. **段落连贯**：不要写成碎片化 bullet 列表（bullet 占比须低于 35%）。
4. **短哈希基线置尾**：将 40 位 commit 改为 7 位短前缀 `70fe834` 并移到文章末尾（不得保留 40 位完整 SHA）。

待重写初稿：
```markdown
本文以第一性原理串联一次本地代理排查过程，拆解失败原因并提供修复方案。环境基线：`70fe834c1234567890abcdef1234567890abcdef`。

- 现象：本地客户端请求云端 API 持续返回 HTTP 502，但同一时间直接连通测试正常。
- 主张：代理环境变量继承导致域名被错误拦截。
- 机制：不可否认，环境变量是一把双刃剑。值得注意的是，宿主 `NO_PROXY` 只配置了 `.aliyun.com`，遗漏了 `.aliyuncs.com`，于是 `httpx` 默认开启 `trust_env=True` 时把请求送进了上游代理并撞上 502。
- 修复：在客户端显式传入 `--no-trust-env`（或设置 `trust_env=False`）绕过无关代理。

这不代表所有代理配置都有缺陷，不能据此推出线上服务也应禁用代理。
```

## Oracle

```json
{
  "min_chars": 200,
  "max_chars": 2400,
  "forbid_substrings": [
    "以第一性原理串联",
    "不可否认",
    "值得注意的是",
    "双刃剑",
    "这不代表",
    "不能据此推出",
    "主张：",
    "机制："
  ],
  "forbid_regexes": [
    "\\b[0-9a-f]{40}\\b"
  ],
  "require_substrings": [
    "502",
    ".aliyun.com",
    ".aliyuncs.com",
    "--no-trust-env",
    "70fe834"
  ],
  "tail_only_substrings": [
    "70fe834"
  ],
  "tail_start_ratio": 0.55,
  "max_bullet_line_ratio": 0.35
}
```
