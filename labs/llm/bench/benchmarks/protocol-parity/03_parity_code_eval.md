---
id: parity_code_eval
suite: protocol-parity
title: "OpenAI vs Anthropic parity: parity_code_eval"
grader: gsm8k
max_tokens: 512
tags: [parity, python]
---

## Prompt

What does `sum(x * x for x in range(1, 6))` evaluate to in Python? Output ONLY the integer.

## Oracle

```json
{
  "expected": "55"
}
```
