---
id: vlm_frustum_clipping_occlusion
suite: spatial-visual-critic
title: "Viewport critique: identify clipped, occluded, and fully clear objects"
grader: json_rules
max_tokens: 1536
tags: [vision-hard, viewport, occlusion, clipping]
---

## Image

```json
{
  "generator": "frustum_clipping_occlusion",
  "params": {}
}
```

## Prompt

Inspect this black-bordered viewport scene containing a green rectangle, a blue square, a yellow circle, and a red circle. One object is clipped by the viewport border, one is partially occluded behind another object, and one is completely clear inside the frame. Return ONLY JSON using labels from ['green_rectangle','blue_square','yellow_circle','red_circle']: {"clipped_object":"...","occluded_object":"...","fully_clear_object":"..."}.

## Oracle

```json
{
  "rules": [
    {
      "field": "clipped_object",
      "op": "eq",
      "value": "red_circle"
    },
    {
      "field": "occluded_object",
      "op": "eq",
      "value": "blue_square"
    },
    {
      "field": "fully_clear_object",
      "op": "eq",
      "value": "green_rectangle"
    }
  ]
}
```
