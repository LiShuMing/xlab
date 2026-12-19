---
suite: systemone-decision
tier: special
order: 70
modality: decision
runner: systemone
description: System-1 decision-model (/systemone) choice/noul/score monotonicity
---

## Questions

```json
{
  "category": {
    "type": "choice",
    "instructions": "Classify the engineering request into the primary category.",
    "criteria": {
      "outage": "Production crash, OOM kill, data corruption, or service down",
      "billing": "Payment, invoice, refund, or quota charging issue",
      "qa": "General documentation question or conceptual inquiry"
    }
  },
  "escalate": {
    "type": "noul",
    "instructions": "Does this incident require immediate on-call escalation?"
  },
  "severity": {
    "type": "score",
    "instructions": "Rate operational severity from low to critical.",
    "criteria": [
      "Low: informational or cosmetic question",
      "Medium: minor bug with workaround",
      "High: degraded service affecting multiple users",
      "Critical: total outage or active data loss"
    ]
  }
}
```
