---
id: vlm_4image_version_tile_diff
suite: vision-boundary-hard
modality: vision
title: 4-image release health grid visual regression diff (V1 -> V2 -> V3 -> V4)
grader: json_rules
max_tokens: 4096
tags: [vision, multi-image, visual-diff, regression]
---

## Images
```json
[
  {
    "label": "Release V1",
    "generator": "version_tile_grid",
    "params": {
      "title": "RELEASE V1",
      "grid_colors": [
        [
          "green",
          "blue",
          "green",
          "green",
          "blue"
        ],
        [
          "blue",
          "green",
          "green",
          "blue",
          "green"
        ],
        [
          "green",
          "green",
          "blue",
          "green",
          "green"
        ],
        [
          "blue",
          "green",
          "green",
          "green",
          "blue"
        ],
        [
          "green",
          "blue",
          "green",
          "blue",
          "green"
        ]
      ]
    }
  },
  {
    "label": "Release V2",
    "generator": "version_tile_grid",
    "params": {
      "title": "RELEASE V2",
      "grid_colors": [
        [
          "green",
          "blue",
          "green",
          "green",
          "blue"
        ],
        [
          "blue",
          "green",
          "green",
          "blue",
          "green"
        ],
        [
          "green",
          "green",
          "blue",
          "green",
          "green"
        ],
        [
          "blue",
          "green",
          "green",
          "green",
          "blue"
        ],
        [
          "green",
          "blue",
          "green",
          "blue",
          "green"
        ]
      ]
    }
  },
  {
    "label": "Release V3",
    "generator": "version_tile_grid",
    "params": {
      "title": "RELEASE V3",
      "grid_colors": [
        [
          "green",
          "blue",
          "green",
          "green",
          "blue"
        ],
        [
          "blue",
          "green",
          "green",
          "blue",
          "green"
        ],
        [
          "green",
          "green",
          "blue",
          "green",
          "green"
        ],
        [
          "blue",
          "red",
          "green",
          "green",
          "blue"
        ],
        [
          "green",
          "blue",
          "green",
          "blue",
          "green"
        ]
      ]
    }
  },
  {
    "label": "Release V4",
    "generator": "version_tile_grid",
    "params": {
      "title": "RELEASE V4",
      "grid_colors": [
        [
          "green",
          "blue",
          "green",
          "green",
          "blue"
        ],
        [
          "blue",
          "green",
          "green",
          "blue",
          "orange"
        ],
        [
          "green",
          "green",
          "blue",
          "green",
          "green"
        ],
        [
          "blue",
          "red",
          "green",
          "green",
          "blue"
        ],
        [
          "green",
          "blue",
          "green",
          "blue",
          "green"
        ]
      ]
    }
  }
]
```

## Prompt
You are given 4 separate images showing a 0-indexed `5x5` service-health grid across sequential releases `V1`, `V2`, `V3`, and `V4` (rows `0..4` on the left, columns `0..4` across the top).

Compare `V1 -> V2 -> V3 -> V4` cell by cell and determine:
1. `first_regression_version`: earliest release (`V2`, `V3`, or `V4`) whose grid differs from `V1`.
2. `v3_changed_row`, `v3_changed_col`: 0-indexed coordinate of the cell that first changed in `V3` compared to `V2`.
3. `v4_new_changed_row`, `v4_new_changed_col`: 0-indexed coordinate of the NEW cell that changed in `V4` compared to `V3`.
4. `total_changed_cells_in_v4_vs_v1`: total count of cells whose color in `V4` differs from `V1`.

Return JSON only:
`{"first_regression_version": "V...", "v3_changed_row": <int>, "v3_changed_col": <int>, "v4_new_changed_row": <int>, "v4_new_changed_col": <int>, "total_changed_cells_in_v4_vs_v1": <int>}`

## Oracle
```json
{
  "rules": [
    {
      "field": "first_regression_version",
      "op": "eq_ci",
      "value": "V3"
    },
    {
      "field": "v3_changed_row",
      "op": "eq",
      "value": 3
    },
    {
      "field": "v3_changed_col",
      "op": "eq",
      "value": 1
    },
    {
      "field": "v4_new_changed_row",
      "op": "eq",
      "value": 1
    },
    {
      "field": "v4_new_changed_col",
      "op": "eq",
      "value": 4
    },
    {
      "field": "total_changed_cells_in_v4_vs_v1",
      "op": "eq",
      "value": 2
    }
  ]
}
```
