---
id: vlm_4image_telemetry_rca
suite: vision-boundary-hard
modality: vision
title: 4-image synchronized telemetry correlation (simultaneous root cause vs 1-tick downstream lag vs flat herring)
grader: json_rules
max_tokens: 4096
tags: [vision, multi-image, 4-panel, root-cause]
---

## Images
```json
[
  {
    "label": "Panel 1: P99 LATENCY (ms)",
    "generator": "telemetry_panel",
    "params": {
      "title": "P99 LATENCY",
      "values": [
        18,
        20,
        19,
        22,
        92,
        85,
        24,
        20
      ],
      "color": "red",
      "threshold": 70
    }
  },
  {
    "label": "Panel 2: CPU UTIL (%)",
    "generator": "telemetry_panel",
    "params": {
      "title": "CPU UTIL",
      "values": [
        44,
        46,
        45,
        47,
        46,
        45,
        44,
        46
      ],
      "color": "blue",
      "threshold": 80
    }
  },
  {
    "label": "Panel 3: GC PAUSE (ms)",
    "generator": "telemetry_panel",
    "params": {
      "title": "GC PAUSE",
      "values": [
        10,
        12,
        11,
        13,
        95,
        30,
        12,
        11
      ],
      "color": "purple",
      "threshold": 60
    }
  },
  {
    "label": "Panel 4: HTTP 5XX (%)",
    "generator": "telemetry_panel",
    "params": {
      "title": "HTTP 5XX",
      "values": [
        4,
        5,
        4,
        5,
        12,
        88,
        15,
        5
      ],
      "color": "green",
      "threshold": 50
    }
  }
]
```

## Prompt
You are given 4 separate synchronized telemetry panel images over identical time ticks `T0..T7` (dashed orange line = alert threshold):
- Panel 1: `p99_latency`
- Panel 2: `cpu_util`
- Panel 3: `gc_pause`
- Panel 4: `http_5xx`

Correlate timestamps across all 4 images to determine:
1. `latency_spike_tick`: tick (`T0..T7`) where `p99_latency` first spikes above the alert threshold.
2. `primary_root_cause_metric`: which other metric (`cpu_util` | `gc_pause` | `http_5xx`) spikes sharply at the EXACT SAME tick as `p99_latency`.
3. `downstream_lag_metric`: which metric stays below threshold at that tick and spikes sharply 1 tick later.
4. `downstream_lag_tick`: peak spike tick (`T0..T7`) of `downstream_lag_metric`.
5. `flat_baseline_metric`: which metric remains flat (~45) well below threshold across all ticks `T0..T7`.

Return JSON only:
`{"latency_spike_tick": "T...", "primary_root_cause_metric": "<name>", "downstream_lag_metric": "<name>", "downstream_lag_tick": "T...", "flat_baseline_metric": "<name>"}`

## Oracle
```json
{
  "rules": [
    {
      "field": "latency_spike_tick",
      "op": "eq_ci",
      "value": "T4"
    },
    {
      "field": "primary_root_cause_metric",
      "op": "eq_ci",
      "value": "gc_pause"
    },
    {
      "field": "downstream_lag_metric",
      "op": "eq_ci",
      "value": "http_5xx"
    },
    {
      "field": "downstream_lag_tick",
      "op": "eq_ci",
      "value": "T5"
    },
    {
      "field": "flat_baseline_metric",
      "op": "eq_ci",
      "value": "cpu_util"
    }
  ]
}
```
