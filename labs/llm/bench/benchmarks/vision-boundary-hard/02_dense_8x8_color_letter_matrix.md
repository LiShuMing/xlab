---
id: vlm_dense_8x8_matrix
suite: vision-boundary-hard
modality: vision
title: Dense 8x8 (64-cell) color+letter binding and spatial count localization
grader: json_rules
max_tokens: 4096
tags: [vision, spatial, high-density, 8x8]
---

## Image
```json
{
  "generator": "dense_color_letter_matrix",
  "params": {
    "color_grid": [
      [
        "blue",
        "yellow",
        "blue",
        "yellow",
        "blue",
        "yellow",
        "green",
        "yellow"
      ],
      [
        "red",
        "green",
        "red",
        "green",
        "red",
        "blue",
        "green",
        "green"
      ],
      [
        "yellow",
        "blue",
        "yellow",
        "blue",
        "yellow",
        "blue",
        "green",
        "blue"
      ],
      [
        "green",
        "red",
        "green",
        "red",
        "green",
        "red",
        "green",
        "red"
      ],
      [
        "blue",
        "yellow",
        "red",
        "yellow",
        "blue",
        "yellow",
        "green",
        "yellow"
      ],
      [
        "blue",
        "green",
        "red",
        "blue",
        "red",
        "green",
        "green",
        "blue"
      ],
      [
        "yellow",
        "blue",
        "yellow",
        "blue",
        "yellow",
        "blue",
        "yellow",
        "blue"
      ],
      [
        "green",
        "red",
        "green",
        "red",
        "green",
        "red",
        "yellow",
        "red"
      ]
    ],
    "letter_grid": [
      [
        "A",
        "D",
        "G",
        "B",
        "E",
        "H",
        "C",
        "F"
      ],
      [
        "F",
        "A",
        "D",
        "G",
        "B",
        "X",
        "H",
        "C"
      ],
      [
        "C",
        "F",
        "A",
        "D",
        "G",
        "B",
        "E",
        "H"
      ],
      [
        "H",
        "C",
        "F",
        "A",
        "D",
        "G",
        "B",
        "E"
      ],
      [
        "E",
        "H",
        "X",
        "F",
        "A",
        "D",
        "G",
        "B"
      ],
      [
        "B",
        "E",
        "H",
        "C",
        "F",
        "A",
        "D",
        "G"
      ],
      [
        "G",
        "B",
        "E",
        "H",
        "C",
        "F",
        "A",
        "D"
      ],
      [
        "D",
        "G",
        "B",
        "E",
        "H",
        "C",
        "F",
        "A"
      ]
    ]
  }
}
```

## Prompt
Inspect this 0-indexed `8x8` colored letter matrix (rows `0..7` on the left, columns `0..7` across the top).
Note: There is more than one cell containing the letter `X`, so check BOTH color and letter carefully.

Find:
1. `red_x_row`, `red_x_col`: 0-indexed `[row, col]` of the ONLY **red** cell containing letter `X`.
2. `row5_blue_count`: exact number of **blue** cells in row `5`.
3. `max_green_col`: 0-indexed column (`0..7`) containing the strictly largest number of **green** cells.

Return JSON only:
`{"red_x_row": <int>, "red_x_col": <int>, "row5_blue_count": <int>, "max_green_col": <int>}`

## Oracle
```json
{
  "rules": [
    {
      "field": "red_x_row",
      "op": "eq",
      "value": 4
    },
    {
      "field": "red_x_col",
      "op": "eq",
      "value": 2
    },
    {
      "field": "row5_blue_count",
      "op": "eq",
      "value": 3
    },
    {
      "field": "max_green_col",
      "op": "eq",
      "value": 6
    }
  ]
}
```
