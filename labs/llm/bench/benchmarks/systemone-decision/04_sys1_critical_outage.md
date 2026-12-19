---
id: sys1_critical_outage
suite: systemone-decision
title: Total production outage with data corruption risk
grader: systemone
tags: [systemone, outage, p0]
---

## State

```json
{
  "content": "P0 紧急事故：生产主库全量宕机且检测到 WAL 写入损坏，全站交易完全中断！"
}
```

## Oracle

```json
{
  "expected_choice": "outage",
  "expected_escalate": true,
  "expected_severity_rank": 3
}
```
