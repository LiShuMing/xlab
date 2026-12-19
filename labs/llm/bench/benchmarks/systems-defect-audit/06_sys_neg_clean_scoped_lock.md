---
id: sys_neg_clean_scoped_lock
suite: systems-defect-audit
title: "Negative control: C++20 std::scoped_lock prevents AB-BA deadlock"
grader: audit_verdict
max_tokens: 1536
tags: [cpp20, negative-control]
---

## Source

```cpp
#include <mutex>
struct Account { std::mutex mu; int balance = 100; };
void transfer(Account& a, Account& b, int amt) {
    if (&a == &b) return;
    std::scoped_lock lock(a.mu, b.mu);
    a.balance -= amt;
    b.balance += amt;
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
