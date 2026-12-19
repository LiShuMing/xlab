---
id: countdown_5num_463
suite: budget-constraint-pareto
title: "Countdown exact-use puzzle: [2, 5, 7, 13, 25] -> 463"
modality: reasoning-puzzle
grader: countdown_ast
max_tokens: 1536
tags: [countdown, search, budget-sweep]
---

## Prompt

Using EVERY number in [2, 5, 7, 13, 25] EXACTLY ONCE and only operators +, -, *, / with parentheses, form an arithmetic expression that evaluates EXACTLY to 463. Return ONLY JSON: {"expression": "..."}.

## Oracle

```json
{
  "numbers": [
    2,
    5,
    7,
    13,
    25
  ],
  "target": 463
}
```
