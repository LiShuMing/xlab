---
id: vlm_dense_5x5_table
suite: spatial-visual-critic
title: 5x5 labeled table OCR + coordinate lookup + row max + column sum
grader: json_rules
max_tokens: 1536
tags: [vision-hard, ocr, table]
---

## Image

```json
{
  "generator": "labeled_matrix",
  "params": {
    "matrix": [
      [
        4,
        8,
        1,
        9,
        2
      ],
      [
        7,
        3,
        6,
        5,
        4
      ],
      [
        2,
        9,
        4,
        8,
        1
      ],
      [
        6,
        5,
        3,
        2,
        7
      ],
      [
        8,
        1,
        7,
        4,
        6
      ]
    ]
  }
}
```

## Prompt

Read this 5x5 digit table (blue 1-based row labels 1..5 on the left, blue column labels 1..5 on the top). Return ONLY JSON: {"cell_r4_c2":<int>,"row3_max":<int>,"col5_sum":<int>}.

## Oracle

```json
{
  "rules": [
    {
      "field": "cell_r4_c2",
      "op": "eq",
      "value": 5
    },
    {
      "field": "row3_max",
      "op": "eq",
      "value": 9
    },
    {
      "field": "col5_sum",
      "op": "eq",
      "value": 20
    }
  ]
}
```
