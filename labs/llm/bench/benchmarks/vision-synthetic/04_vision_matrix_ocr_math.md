---
id: vision_matrix_ocr_math
suite: vision-synthetic
title: Visual OCR on 3x3 digit grid + main diagonal sum
grader: json_rules
max_tokens: 1024
tags: [vision, ocr, matrix]
---

## Image

```json
{
  "generator": "digit_matrix",
  "params": {
    "matrix": [
      [
        2,
        7,
        6
      ],
      [
        9,
        5,
        1
      ],
      [
        4,
        3,
        8
      ]
    ]
  }
}
```

## Prompt

Read all digits in this 3x3 grid and compute the sum of the main diagonal (top-left + center + bottom-right) and the center digit. Return ONLY JSON: {"center": <int>, "main_diagonal_sum": <int>}.

## Oracle

```json
{
  "rules": [
    {
      "field": "center",
      "op": "eq",
      "value": 5
    },
    {
      "field": "main_diagonal_sum",
      "op": "eq",
      "value": 15
    }
  ]
}
```
