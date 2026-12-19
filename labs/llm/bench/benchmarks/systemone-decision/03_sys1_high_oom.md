---
id: sys1_high_oom
suite: systemone-decision
title: Degraded service with OOM errors
grader: systemone
tags: [systemone, outage, oom]
---

## State

```json
{
  "content": "多个 SQL 查询节点持续 OOM 重启，部分核心报表超时失败。"
}
```

## Oracle

```json
{
  "expected_choice": "outage",
  "expected_escalate": true,
  "expected_severity_rank": 2
}
```
