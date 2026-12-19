---
id: debug_binary_search_oob
suite: code-debug
title: Binary search off-by-one upper bound bug
grader: json_rules
max_tokens: 1024
tags: [python, off-by-one]
---

## Source

```python
def bsearch(arr, target):
    lo, hi = 0, len(arr)
    while lo <= hi:
        mid = (lo + hi) // 2
        if arr[mid] == target:
            return mid
        elif arr[mid] < target:
            lo = mid + 1
        else:
            hi = mid - 1
    return -1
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
      "value": "off_by_one"
    },
    {
      "field": "bug_line",
      "op": "in",
      "value": [
        2,
        3,
        5
      ]
    },
    {
      "field": "fix_summary",
      "op": "nonempty_str"
    }
  ]
}
```
