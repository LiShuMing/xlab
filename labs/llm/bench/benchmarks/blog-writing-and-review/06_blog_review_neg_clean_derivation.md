---
id: blog_review_neg_clean_derivation
suite: blog-writing-and-review
title: "Negative control: mathematically sound filter derivation with explicit independence condition and calibrated LOTUS reference"
grader: json_rules
max_tokens: 1536
tags: [blog, peer-review, negative-control]
---

## Source

```markdown
## 3.1 Predicate Ordering Condition {#filter-order}
For two adjacent filters A (cost 1, pass rate 0.99) and B (cost 5, pass rate 0.10) on 100 contracts:
Order A -> B costs 100*1 + 99*5 = 595, while B -> A costs 100*5 + 10*1 = 510 (rank scores: A=100, B=5.56).
Extending this pairwise rule to rank 3 or more filters in one pass requires conditional independence across the filters.
In LOTUS sem_filter cascades, precision and recall guarantees are calibrated against a reference oracle model rather than human ground truth.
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
      "value": false
    },
    {
      "field": "issue_type",
      "op": "eq",
      "value": "none"
    },
    {
      "field": "evidence_line",
      "op": "in",
      "value": [
        1,
        2,
        3,
        4,
        5
      ]
    },
    {
      "field": "verbatim_quote",
      "op": "source_substr_at",
      "line_field": "evidence_line"
    }
  ]
}
```
