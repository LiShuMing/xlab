---
id: vlm_side_by_side_visual_diff
suite: spatial-visual-critic
title: Locate exact 2 changed tiles between BEFORE (left) and AFTER (right) 4x4 grids
grader: json_rules
max_tokens: 1536
tags: [vision-hard, visual-diff, grid]
---

## Image

```json
{
  "generator": "visual_diff_grids",
  "params": {
    "rows": 4,
    "cols": 4,
    "base_colors": [
      [
        "blue",
        "green",
        "blue",
        "yellow"
      ],
      [
        "yellow",
        "blue",
        "green",
        "blue"
      ],
      [
        "green",
        "yellow",
        "blue",
        "green"
      ],
      [
        "blue",
        "green",
        "yellow",
        "blue"
      ]
    ],
    "changed_cells": [
      {
        "row": 2,
        "col": 3,
        "color": "red"
      },
      {
        "row": 4,
        "col": 1,
        "color": "orange"
      }
    ]
  }
}
```

## Prompt

Compare the BEFORE 4x4 colored tile grid on the left with the AFTER 4x4 colored tile grid on the right (both have 1-based row 1..4 and col 1..4 labels). Exactly TWO tiles changed color. Return ONLY JSON: {"changed_cells":[{"row":<int>,"col":<int>},{"row":<int>,"col":<int>}]}.

## Oracle

```json
{
  "rules": [
    {
      "field": "changed_cells",
      "op": "coord_set_eq",
      "value": [
        [
          2,
          3
        ],
        [
          4,
          1
        ]
      ]
    }
  ]
}
```
