---
id: countdown_24_fraction
suite: budget-constraint-pareto
title: "Countdown exact-use puzzle: [3, 3, 8, 8] -> 24"
modality: reasoning-puzzle
grader: countdown_ast
max_tokens: 1536
tags: [countdown, search, budget-sweep]
---

## Prompt

Using EVERY number in [3, 3, 8, 8] EXACTLY ONCE and only operators +, -, *, / with parentheses, form an arithmetic expression that evaluates EXACTLY to 24. Return ONLY JSON: {"expression": "..."}.

## Oracle

```json
{
  "numbers": [
    3,
    3,
    8,
    8
  ],
  "target": 24
}
```
