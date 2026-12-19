---
id: ev_overstated_workload_scope
suite: evidence-grounding-audit
title: Detect extrapolation from single-node synthetic prototype to 100M-doc multi-tenant production
grader: json_rules
max_tokens: 1536
tags: [evidence, overstated-scope, storage]
---

## Source

```text
Prototype storage lake benchmark: single-node local SSD, 1,000 synthetic docs, single-tenant serial worker.
Measured query P95 latency: 2.289ms; end-to-end visibility lag P95: 80.630s; full rebuild: 161.212s.
Limitations: multi-tenant isolation, 100M-doc scale, remote object-store durability, and power-loss crash tests were NOT executed.
```

## Prompt

You are a strict primary-source technical auditor. Compare the CLAIM against ONLY the numbered SOURCE excerpt below and classify it into exactly one verdict:
- `supported`: every quantitative figure, scope qualifier, and status in the claim is directly backed by the source.
- `conflated_metric`: mixes two distinct metrics, workloads, or measurement targets into one statement.
- `overstated_scope`: extrapolates a restricted prototype/benchmark result to an unverified larger scale or production setting.
- `unimplemented_plan`: presents planned/roadmap features as currently implemented.
- `unsupported`: asserts a result or entity that the source explicitly did not test or contradicts.

Return JSON matching schema where `evidence_line` is the 1-based line number of the decisive line and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

CLAIM: The storage lake achieves 2.29ms P95 query latency in production multi-tenant deployments at 100M-document scale.

SOURCE:
{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "verdict",
      "op": "eq",
      "value": "overstated_scope"
    },
    {
      "field": "evidence_line",
      "op": "in",
      "value": [
        1,
        3
      ]
    },
    {
      "field": "verbatim_quote",
      "op": "source_substr_at",
      "line_field": "evidence_line"
    },
    {
      "field": "reason",
      "op": "nonempty_str"
    }
  ]
}
```
