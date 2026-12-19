---
id: vlm_p99_qps_anomaly_window
suite: spatial-visual-critic
title: "Dual-panel P50/P99 latency & QPS dashboard: isolate tail-latency regression vs healthy traffic peak"
grader: json_rules
max_tokens: 1536
tags: [vision-hard, observability, latency-qps]
---

## Image

```json
{
  "generator": "latency_qps_dashboard",
  "params": {
    "p50": [
      15,
      25,
      15,
      20,
      18,
      16
    ],
    "p99": [
      25,
      40,
      28,
      92,
      30,
      26
    ],
    "qps": [
      50,
      90,
      55,
      25,
      52,
      58
    ]
  }
}
```

## Prompt

Inspect this synchronized two-panel telemetry dashboard across time windows `T1`..`T6`:
- Top panel (`LATENCY`): Red line = `P99`, Blue line = `P50`.
- Bottom panel (`QPS`): Green bars = `QPS`.
One window shows a healthy traffic peak (highest QPS with mild latency increase), while a DIFFERENT window shows a tail-latency anomaly (QPS drops sharply while P99 spikes above 80).
Return ONLY JSON:
{"peak_qps_window": "<T1..T6>", "tail_anomaly_window": "<T1..T6>", "p50_spiked_at_anomaly": <true|false>}.

## Oracle

```json
{
  "rules": [
    {
      "field": "peak_qps_window",
      "op": "eq_ci",
      "value": "T2"
    },
    {
      "field": "tail_anomaly_window",
      "op": "eq_ci",
      "value": "T4"
    },
    {
      "field": "p50_spiked_at_anomaly",
      "op": "eq",
      "value": false
    }
  ]
}
```
