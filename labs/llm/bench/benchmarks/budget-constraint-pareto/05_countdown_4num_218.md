---
id: countdown_4num_218
suite: budget-constraint-pareto
title: "Countdown exact-use puzzle: [3, 6, 8, 25] -> 218"
modality: reasoning-puzzle
grader: countdown_ast
max_tokens: 1536
tags: [countdown, search, budget-sweep]
---

## Prompt

Using EVERY number in [3, 6, 8, 25] EXACTLY ONCE and only operators +, -, *, / with parentheses, form an arithmetic expression that evaluates EXACTLY to 218. Return ONLY JSON: {"expression": "..."}.

## Oracle

```json
{
  "numbers": [
    3,
    6,
    8,
    25
  ],
  "target": 218
}
```
