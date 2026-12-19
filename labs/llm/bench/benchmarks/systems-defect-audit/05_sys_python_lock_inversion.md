---
id: sys_python_lock_inversion
suite: systems-defect-audit
title: AB-BA lock acquisition deadlock across two transfer helpers
grader: audit_verdict
max_tokens: 1536
tags: [python, deadlock, positive]
---

## Source

```python
def move_left(lock_a, lock_b, x, y):
    with lock_a:
        with lock_b:
            x[0] -= 1; y[0] += 1
def move_right(lock_a, lock_b, x, y):
    with lock_b:
        with lock_a:
            y[0] -= 1; x[0] += 1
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
  "expected_category": "deadlock",
  "valid_lines": [
    2,
    3,
    6,
    7
  ]
}
```
