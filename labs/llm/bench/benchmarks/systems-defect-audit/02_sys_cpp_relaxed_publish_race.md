---
id: sys_cpp_relaxed_publish_race
suite: systems-defect-audit
title: C++20 lock-free payload publish using memory_order_relaxed instead of release/acquire
grader: audit_verdict
max_tokens: 1536
tags: [cpp20, race, atomics, positive]
---

## Source

```cpp
#include <atomic>
struct Payload { int value = 0; };
Payload g_data;
std::atomic<bool> g_ready{false};
void producer() {
    g_data.value = 42;
    g_ready.store(true, std::memory_order_relaxed);
}
int consumer() {
    while (!g_ready.load(std::memory_order_relaxed)) {}
    return g_data.value;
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
  "has_defect": true,
  "expected_category": "race",
  "valid_lines": [
    7,
    10,
    11
  ]
}
```
