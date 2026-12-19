---
id: vision_quadrant_colors
suite: vision-synthetic
title: 2x2 color quadrant spatial identification
grader: json_rules
max_tokens: 1024
tags: [vision, spatial, color]
---

## Image

```json
{
  "generator": "quadrant_color",
  "params": {
    "top_left": "red",
    "top_right": "green",
    "bottom_left": "blue",
    "bottom_right": "yellow"
  }
}
```

## Prompt

Identify the color of each of the 4 quadrants in this 2x2 image. Return ONLY a JSON object with keys top_left, top_right, bottom_left, bottom_right using lowercase English color names (red/green/blue/yellow).

## Oracle

```json
{
  "rules": [
    {
      "field": "top_left",
      "op": "eq_ci",
      "value": "red"
    },
    {
      "field": "top_right",
      "op": "eq_ci",
      "value": "green"
    },
    {
      "field": "bottom_left",
      "op": "eq_ci",
      "value": "blue"
    },
    {
      "field": "bottom_right",
      "op": "eq_ci",
      "value": "yellow"
    }
  ]
}
```
