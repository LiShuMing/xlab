---
id: debug_lock_order_deadlock
suite: code-debug
title: AB-BA lock acquisition order causing deadlock
grader: json_rules
max_tokens: 1024
tags: [python, concurrency, deadlock]
---

## Source

```python
def transfer_ab(lock_a, lock_b):
    with lock_a:
        with lock_b:
            return 1
def transfer_ba(lock_a, lock_b):
    with lock_b:
        with lock_a:
            return 2
```

## Prompt

找出以下带行号代码中的核心 bug，按 JSON schema 输出 bug_line（关键缺陷行号）、bug_type 和简洁的 fix_summary：

{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "bug_type",
      "op": "eq",
      "value": "deadlock_lock_order"
    },
    {
      "field": "bug_line",
      "op": "in",
      "value": [
        6,
        7
      ]
    },
    {
      "field": "fix_summary",
      "op": "nonempty_str"
    }
  ]
}
```
