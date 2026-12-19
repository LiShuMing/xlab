---
id: vlm_flamegraph_self_vs_total
suite: spatial-visual-critic
title: "CPU flamegraph critique: separate widest inclusive total-time from widest uncovered self-time"
grader: json_rules
max_tokens: 1536
tags: [vision-hard, flamegraph, profiling]
---

## Image

```json
{
  "generator": "flamegraph",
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
        60,
        "SCAN",
        "blue"
      ],
      [
        1,
        60,
        100,
        "SORT",
        "green"
      ],
      [
        2,
        0,
        20,
        "PARSE",
        "orange"
      ],
      [
        2,
        20,
        50,
        "HASH",
        "red"
      ]
    ]
  }
}
```

## Prompt

Inspect this bottom-up CPU flamegraph (`MAIN` at bottom is the root frame; callees stack upward). Bar width is inclusive total time; uncovered top width (portion with no callee stacked above it) is self-time.
Return ONLY JSON with uppercase function names:
{"largest_non_root_total": "<SCAN|SORT|PARSE|HASH>", "largest_self_time": "<SCAN|SORT|PARSE|HASH>", "widest_leaf_above_scan": "<PARSE|HASH>"}.

## Oracle

```json
{
  "rules": [
    {
      "field": "largest_non_root_total",
      "op": "eq_ci",
      "value": "SCAN"
    },
    {
      "field": "largest_self_time",
      "op": "eq_ci",
      "value": "SORT"
    },
    {
      "field": "widest_leaf_above_scan",
      "op": "eq_ci",
      "value": "HASH"
    }
  ]
}
```
