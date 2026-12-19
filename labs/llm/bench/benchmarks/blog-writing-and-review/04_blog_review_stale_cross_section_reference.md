---
id: blog_review_stale_cross_section_reference
suite: blog-writing-and-review
title: Catch stale SQL parameter and deleted mechanism left behind after rewriting section 3
grader: json_rules
max_tokens: 1536
tags: [blog, peer-review, consistency]
---

## Source

```markdown
## 2. Pipeline SQL Sketch
SELECT contract_id FROM contracts WHERE sem_filter(text, 'high risk', quality_target => 0.95);
## 3. Revised Cascade Calibration
Note: after revision, we removed the undefined `quality_target` parameter and dropped the unverified online self-distillation loop from this article; LOTUS calibrates precision/recall against a reference model with failure probability delta.
## 6. Summary
As shown in Section 3, setting `quality_target => 0.95` and enabling the online self-distillation loop automatically cuts batch LLM cost by an order of magnitude.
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
      "value": "stale_reference"
    },
    {
      "field": "evidence_line",
      "op": "in",
      "value": [
        2,
        6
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
