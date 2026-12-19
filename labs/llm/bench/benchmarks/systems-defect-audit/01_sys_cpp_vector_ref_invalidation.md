---
id: sys_cpp_vector_ref_invalidation
suite: systems-defect-audit
title: "C++20 reference invalidated by std::vector::push_back reallocation"
grader: audit_verdict
max_tokens: 1536
tags: [cpp20, lifetime, positive]
---

## Source

```cpp
#include <vector>
int append_and_sum(std::vector<int>& v) {
    if (v.empty()) return 0;
    const int& first = v[0];
    for (int i = 0; i < 64; ++i) v.push_back(i);
    return first + v.back();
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
  "expected_category": "lifetime",
  "valid_lines": [
    4,
    5,
    6
  ]
}
```
