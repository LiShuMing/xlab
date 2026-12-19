---
id: vision_shape_count
suite: vision-synthetic
title: Count red squares and blue rectangles on white canvas
grader: json_rules
max_tokens: 1024
tags: [vision, counting]
---

## Image

```json
{
  "generator": "shape_count",
  "params": {
    "red_squares": 3,
    "blue_bars": 2
  }
}
```

## Prompt

Count the red squares and the blue horizontal rectangles in this image. Return ONLY JSON: {"red_squares": <int>, "blue_rectangles": <int>}.

## Oracle

```json
{
  "rules": [
    {
      "field": "red_squares",
      "op": "eq",
      "value": 3
    },
    {
      "field": "blue_rectangles",
      "op": "eq",
      "value": 2
    }
  ]
}
```
