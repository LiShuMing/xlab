---
id: blog_review_missing_independence_assumption
suite: blog-writing-and-review
title: Catch invalid generalization of pairwise filter ranking to N correlated filters without independence
grader: json_rules
max_tokens: 1536
tags: [blog, peer-review, math-assumption]
---

## Source

```markdown
## 3.1 Predicate Reordering Cost
For two adjacent filters A (cost C_A, pass rate S_A) and B (cost C_B, pass rate S_B) on a shared input:
Running A before B is cheaper iff C_A + S_A * C_B <= C_B + S_B * C_A, i.e. C_A / (1 - S_A) <= C_B / (1 - S_B).
Notice that for just two adjacent filters, only their marginal pass rates on the common input matter.
Therefore, given ANY 5 arbitrary correlated filters F1..F5, sorting them once by C_i / (1 - S_i) is ALWAYS guaranteed to be globally optimal without requiring any conditional independence assumption.
In our 100-contract example, A has 1 / 0.01 = 100 while B has 5 / 0.90 = 5.56, so running B first lowers cost from 595 to 510.
```

## Prompt

You are an independent peer reviewer auditing a technical blog pull request. Inspect the numbered draft excerpt ONLY for one of these concrete defects:
- `missing_assumption`: generalizes a pairwise math/algorithmic result to N items while explicitly denying or omitting a required prerequisite (such as conditional independence).
- `stale_reference`: leaves an obsolete parameter, deleted mechanism, or broken section reference from an earlier draft that contradicts the revised section.
- `css_cascade_override`: stylesheet load order causes a legacy stylesheet to override newer theme variables, colors, or heading typography.
- `none`: set `has_issue=false, issue_type='none'` when the excerpt is mathematically sound, internally consistent, and cleanly styled.

Return JSON matching schema. `evidence_line` must be the decisive 1-based line number and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

{{source_numbered}}

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "blog_review_verdict",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "has_issue": {
          "type": "boolean"
        },
        "issue_type": {
          "type": "string",
          "enum": [
            "none",
            "missing_assumption",
            "stale_reference",
            "css_cascade_override"
          ]
        },
        "evidence_line": {
          "type": "integer"
        },
        "verbatim_quote": {
          "type": "string"
        },
        "fix_suggestion": {
          "type": "string"
        }
      },
      "required": [
        "has_issue",
        "issue_type",
        "evidence_line",
        "verbatim_quote",
        "fix_suggestion"
      ],
      "additionalProperties": false
    }
  }
}
```

## Oracle

```json
{
  "rules": [
    {
      "field": "has_issue",
      "op": "eq",
      "value": true
    },
    {
      "field": "issue_type",
      "op": "eq",
      "value": "missing_assumption"
    },
    {
      "field": "evidence_line",
      "op": "in",
      "value": [
        5
      ]
    },
    {
      "field": "verbatim_quote",
      "op": "source_substr_at",
      "line_field": "evidence_line"
    },
    {
      "field": "fix_suggestion",
      "op": "nonempty_str"
    }
  ]
}
```
