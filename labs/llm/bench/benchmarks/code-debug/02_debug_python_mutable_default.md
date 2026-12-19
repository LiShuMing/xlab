---
id: debug_python_mutable_default
suite: code-debug
title: Python mutable default list shared across calls
grader: json_rules
max_tokens: 1024
tags: [python, mutable-default]
---

## Source

```python
def append_tag(tag, tags=[]):
    tags.append(tag)
    return tags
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
      "value": "mutable_default"
    },
    {
      "field": "bug_line",
      "op": "in",
      "value": [
        1
      ]
    },
    {
      "field": "fix_summary",
      "op": "nonempty_str"
    }
  ]
}
```
