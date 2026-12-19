---
id: t2i_red_circle_roundtrip
suite: t2i-vlm-loop
title: Solid red circle on white background roundtrip
grader: t2i_vlm
max_tokens: 512
size: "512*512"
tags: [t2i, vlm, roundtrip]
---

## Prompt

A single solid red circle centered on a pure white background, flat minimalist vector icon, no text

## Oracle

```json
{
  "judge_prompt": "Inspect this generated image. Return ONLY JSON: {\"has_red_circle\": <bool>, \"white_background\": <bool>, \"no_text\": <bool>}.",
  "rules": [
    {
      "field": "has_red_circle",
      "op": "eq",
      "value": true
    },
    {
      "field": "white_background",
      "op": "eq",
      "value": true
    },
    {
      "field": "no_text",
      "op": "eq",
      "value": true
    }
  ]
}
```
