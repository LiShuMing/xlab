---
id: sys1_billing
suite: systemone-decision
title: Billing refund request
grader: systemone
tags: [systemone, billing]
---

## State

```json
{
  "content": "客户反馈重复扣款两次，申请核对账单并退还多扣费用。"
}
```

## Oracle

```json
{
  "expected_choice": "billing",
  "expected_escalate": false,
  "expected_severity_rank": 1
}
```
