---
id: vlm_dense_flamegraph_6level
suite: vision-boundary-hard
modality: vision
title: 6-level 17-span CPU flamegraph (widest parent vs highest self-time leaf vs deepest frame)
grader: json_rules
max_tokens: 4096
tags: [vision, flamegraph, high-density]
---

## Image
```json
{
  "generator": "dense_flamegraph",
  "params": {
    "frames": [
      [
        0,
        0,
        100,
        "MAIN",
        "gray"
      ],
      [
        1,
        0,
        56,
        "JOIN",
        "blue"
      ],
      [
        1,
        56,
        86,
        "SCAN",
        "green"
      ],
      [
        1,
        86,
        100,
        "NET",
        "purple"
      ],
      [
        2,
        0,
        38,
        "PROBE",
        "yellow"
      ],
      [
        2,
        38,
        54,
        "BUILD",
        "orange"
      ],
      [
        2,
        56,
        76,
        "ZSTD",
        "red"
      ],
      [
        2,
        76,
        86,
        "PARSE",
        "blue"
      ],
      [
        2,
        86,
        98,
        "TLS",
        "yellow"
      ],
      [
        3,
        0,
        26,
        "HASH",
        "green"
      ],
      [
        3,
        26,
        36,
        "BLOOM",
        "purple"
      ],
      [
        3,
        38,
        52,
        "SORT",
        "blue"
      ],
      [
        3,
        76,
        86,
        "JSON",
        "orange"
      ],
      [
        4,
        0,
        14,
        "CRC",
        "red"
      ],
      [
        4,
        14,
        24,
        "SIMD",
        "yellow"
      ],
      [
        4,
        38,
        48,
        "MERGE",
        "green"
      ],
      [
        5,
        14,
        22,
        "ARENA",
        "purple"
      ]
    ]
  }
}
```

## Prompt
Inspect this bottom-up CPU flamegraph (`MAIN` is at level 0 at the bottom; callees stack upward to higher levels):
- **Total inclusive width** = horizontal width of a frame's bar.
- **Self-time width** = horizontal width of a frame's top edge NOT covered by child frames directly above it.

Determine:
1. `widest_non_root_frame`: the non-root frame (level >= 1) with the largest total inclusive width.
2. `highest_self_time_frame`: the frame with the largest uncovered self-time width (do not confuse wide parents whose top is mostly covered by children with true self-time hot leaves!).
3. `deepest_frame`: the frame label at the highest stack level.
4. `max_stack_level`: integer level index of `deepest_frame` (`MAIN` = level 0).

Return JSON only:
`{"widest_non_root_frame": "<NAME>", "highest_self_time_frame": "<NAME>", "deepest_frame": "<NAME>", "max_stack_level": <int>}`

## Oracle
```json
{
  "rules": [
    {
      "field": "widest_non_root_frame",
      "op": "eq_ci",
      "value": "JOIN"
    },
    {
      "field": "highest_self_time_frame",
      "op": "eq_ci",
      "value": "ZSTD"
    },
    {
      "field": "deepest_frame",
      "op": "eq_ci",
      "value": "ARENA"
    },
    {
      "field": "max_stack_level",
      "op": "eq",
      "value": 5
    }
  ]
}
```
