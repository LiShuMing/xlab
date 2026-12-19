---
id: ev_neg_clean_supported_claim
suite: evidence-grounding-audit
title: "Negative control: accurately qualified claim matching exact workload and caveats"
grader: json_rules
max_tokens: 1536
tags: [evidence, supported, negative-control]
---

## Source

```text
Benchmark environment: Linux 6.17, PostgreSQL 17.0, 8 dedicated CPU cores.
In the 8-core MIN:MAX mixed workload (Table 3), UFS reduced transaction P95 latency from 14.23ms (EEVDF) to 6.37ms.
Lock-hint improvements were measured in a separate synthetic lock microbenchmark and do not explain general mixed-workload gains.
Storage device model and MariaDB evaluations were omitted from the study.
```

## Prompt

You are a strict primary-source technical auditor. Compare the CLAIM against ONLY the numbered SOURCE excerpt below and classify it into exactly one verdict:
- `supported`: every quantitative figure, scope qualifier, and status in the claim is directly backed by the source.
- `conflated_metric`: mixes two distinct metrics, workloads, or measurement targets into one statement.
- `overstated_scope`: extrapolates a restricted prototype/benchmark result to an unverified larger scale or production setting.
- `unimplemented_plan`: presents planned/roadmap features as currently implemented.
- `unsupported`: asserts a result or entity that the source explicitly did not test or contradicts.

Return JSON matching schema where `evidence_line` is the 1-based line number of the decisive line and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

CLAIM: Under the 8-core MIN:MAX mixed PostgreSQL 17.0 workload in Table 3, UFS lowered transaction P95 latency from 14.23ms (EEVDF) to 6.37ms, while lock-hint gains were only established in a separate microbenchmark.

SOURCE:
{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "verdict",
      "op": "eq",
      "value": "supported"
    },
    {
      "field": "evidence_line",
      "op": "in",
      "value": [
        2,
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
