---
id: sys_neg_clean_release_acquire
suite: systems-defect-audit
title: "Negative control: C++20 proper release/acquire atomic publication"
grader: audit_verdict
max_tokens: 1536
tags: [cpp20, atomics, negative-control]
---

## Source

```cpp
#include <atomic>
struct Config { int limit = 0; };
std::atomic<const Config*> g_cfg{nullptr};
void publish(const Config* c) {
    g_cfg.store(c, std::memory_order_release);
}
int read_limit() {
    const Config* p = g_cfg.load(std::memory_order_acquire);
    return p ? p->limit : -1;
}
```

## Prompt

You are a conservative systems/concurrency code auditor. Inspect the numbered code ONLY for concrete bounds, lifetime, data-race, or deadlock defects supported by the code itself (assume public multi-threaded APIs may be called concurrently). Do NOT report style or hypothetical issues if the code is already safe.
Return JSON matching schema:
- If safe: has_defect=false, category='none', line=0, evidence='', why='...'.
- If defective: has_defect=true, exact category, 1-based defective line, and `evidence` MUST be an exact verbatim substring copied from that line.

{{source_numbered}}

## Oracle

```json
{
  "has_defect": false,
  "expected_category": "none",
  "valid_lines": []
}
```
