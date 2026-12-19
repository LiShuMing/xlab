---
id: vlm_stacked_bar_no_labels
suite: spatial-visual-critic
title: Read unlabeled stacked bar chart (Blue bottom + Orange top) vs Y-axis
grader: json_rules
max_tokens: 1536
tags: [vision-hard, stacked-bar, no-labels]
---

## Image

```json
{
  "generator": "stacked_bar_chart",
  "params": {
    "bars": [
      [
        "A",
        50,
        20
      ],
      [
        "B",
        20,
        65
      ],
      [
        "C",
        60,
        15
      ],
      [
        "D",
        35,
        30
      ]
    ]
  }
}
```

## Prompt

This stacked bar chart has 4 bars (A, B, C, D), each stacked with a Blue bottom segment and an Orange top segment. There are NO printed numbers on the bars. Return ONLY JSON: {"highest_total":"<A|B|C|D>","largest_orange":"<A|B|C|D>","smallest_blue":"<A|B|C|D>"}.

## Oracle

```json
{
  "rules": [
    {
      "field": "highest_total",
      "op": "eq_ci",
      "value": "B"
    },
    {
      "field": "largest_orange",
      "op": "eq_ci",
      "value": "B"
    },
    {
      "field": "smallest_blue",
      "op": "eq_ci",
      "value": "B"
    }
  ]
}
```
