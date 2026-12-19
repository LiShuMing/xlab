---
id: vlm_dual_series_crossing
suite: spatial-visual-critic
title: Read dual-series line chart (Blue A vs Red B) and crossing interval
grader: json_rules
max_tokens: 1536
tags: [vision-hard, line-chart, crossing]
---

## Image

```json
{
  "generator": "dual_series_line_chart",
  "params": {
    "series_a": [
      20,
      35,
      50,
      65,
      80,
      95
    ],
    "series_b": [
      90,
      75,
      60,
      45,
      30,
      15
    ]
  }
}
```

## Prompt

This line chart plots two series over X=1..6: Blue is A, Red is B. Return ONLY JSON: {"higher_at_x2":"<A|B>","higher_at_x5":"<A|B>","crossing_between_x":[<int_low>,<int_high>]} where crossing_between_x is the adjacent integer pair [i, i+1] where A and B cross.

## Oracle

```json
{
  "rules": [
    {
      "field": "higher_at_x2",
      "op": "eq_ci",
      "value": "B"
    },
    {
      "field": "higher_at_x5",
      "op": "eq_ci",
      "value": "A"
    },
    {
      "field": "crossing_between_x",
      "op": "eq",
      "value": [
        3,
        4
      ]
    }
  ]
}
```
