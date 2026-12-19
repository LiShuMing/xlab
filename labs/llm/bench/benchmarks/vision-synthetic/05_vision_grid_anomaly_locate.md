---
id: vision_grid_anomaly_locate
suite: vision-synthetic
title: Locate single red anomaly tile in 1-indexed 4x4 blue grid
grader: json_rules
max_tokens: 1024
tags: [vision, grid, localization]
---

## Image

```json
{
  "generator": "anomaly_grid",
  "params": {
    "rows": 4,
    "cols": 4,
    "anomaly_row": 3,
    "anomaly_col": 2
  }
}
```

## Prompt

This 4x4 grid has 1-based row labels on the left (1..4) and column labels at the top (1..4). Exactly one tile is red while all others are blue. Return ONLY JSON with the red tile coordinates: {"row": <int>, "col": <int>}.

## Oracle

```json
{
  "rules": [
    {
      "field": "row",
      "op": "eq",
      "value": 3
    },
    {
      "field": "col",
      "op": "eq",
      "value": 2
    }
  ]
}
```
