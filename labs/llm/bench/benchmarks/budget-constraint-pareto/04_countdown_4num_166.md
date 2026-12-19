---
id: countdown_4num_166
suite: budget-constraint-pareto
title: "Countdown exact-use puzzle: [4, 7, 9, 25] -> 166"
modality: reasoning-puzzle
grader: countdown_ast
max_tokens: 1536
tags: [countdown, search, budget-sweep]
---

## Prompt

Using EVERY number in [4, 7, 9, 25] EXACTLY ONCE and only operators +, -, *, / with parentheses, form an arithmetic expression that evaluates EXACTLY to 166. Return ONLY JSON: {"expression": "..."}.

## Oracle

```json
{
  "numbers": [
    4,
    7,
    9,
    25
  ],
  "target": 166
}
```
