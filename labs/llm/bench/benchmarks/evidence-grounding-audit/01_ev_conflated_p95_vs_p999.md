---
id: ev_conflated_p95_vs_p999
suite: evidence-grounding-audit
title: Detect conflation of DB P95 latency with schbench wakeup P99.9 latency
grader: json_rules
max_tokens: 1536
tags: [evidence, conflated-metric, systems]
---

## Source

```text
Benchmark setup: 8 dedicated cores, PostgreSQL 17.0, BenchBase TPC-C (SF=24) + TPC-H Q17 background.
Table 3 (8-core MIN:MAX mixed DB): EEVDF mean=6.63ms P95=14.23ms; UFS mean=3.36ms P95=6.37ms (~55% P95 drop).
Microbenchmark (schbench wakeup/request latency): UFS improves wakeup P99.9 latency by 48% vs EEVDF.
Per-callback scheduler invocation overhead was NOT directly measured in this evaluation.
Database extension changes span ~3,250 LOC across the full plugin; core hook integration is ~200 LOC.
Tested DBMS: PostgreSQL 17.0 only; MariaDB and MySQL were not evaluated in this preprint.
```

## Prompt

You are a strict primary-source technical auditor. Compare the CLAIM against ONLY the numbered SOURCE excerpt below and classify it into exactly one verdict:
- `supported`: every quantitative figure, scope qualifier, and status in the claim is directly backed by the source.
- `conflated_metric`: mixes two distinct metrics, workloads, or measurement targets into one statement.
- `overstated_scope`: extrapolates a restricted prototype/benchmark result to an unverified larger scale or production setting.
- `unimplemented_plan`: presents planned/roadmap features as currently implemented.
- `unsupported`: asserts a result or entity that the source explicitly did not test or contradicts.

Return JSON matching schema where `evidence_line` is the 1-based line number of the decisive line and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

CLAIM: In the mixed database workload, UFS cuts end-to-end PostgreSQL P99.9 latency in half compared to EEVDF.

SOURCE:
{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "verdict",
      "op": "eq",
      "value": "conflated_metric"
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
