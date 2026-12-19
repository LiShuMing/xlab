---
id: vision_bar_chart_reading
suite: vision-synthetic
title: Read 4-bar chart values (A=30, B=85, C=55, D=20) and compute max-min diff
grader: json_rules
max_tokens: 1024
tags: [vision, chart, arithmetic]
---

## Image

```json
{
  "generator": "bar_chart",
  "params": {
    "bars": [
      [
        "A",
        30,
        "blue"
      ],
      [
        "B",
        85,
        "green"
      ],
      [
        "C",
        55,
        "orange"
      ],
      [
        "D",
        20,
        "red"
      ]
    ]
  }
}
```

## Prompt

Read this bar chart with categories A, B, C, D. Return ONLY JSON: {"tallest": "<A|B|C|D>", "shortest": "<A|B|C|D>", "difference": <int>} where difference = value(tallest) - value(shortest).

## Oracle

```json
{
  "rules": [
    {
      "field": "tallest",
      "op": "eq_ci",
      "value": "B"
    },
    {
      "field": "shortest",
      "op": "eq_ci",
      "value": "D"
    },
    {
      "field": "difference",
      "op": "eq",
      "value": 65
    }
  ]
}
```
