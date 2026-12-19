---
id: ev_unsupported_missing_dbms
suite: evidence-grounding-audit
title: Detect fabricated benchmark result for an unevaluated DBMS (MariaDB)
grader: json_rules
max_tokens: 1536
tags: [evidence, unsupported, systems]
---

## Source

```text
Evaluation environment: Linux 6.17, dual-socket Xeon Gold, 400GB DRAM, SMT enabled, Turbo disabled.
Database workload: PostgreSQL 17.0 running TPC-C (SF=24) concurrently with analytical TPC-H Q17 UDFs.
No MariaDB, MySQL, or storage-device model benchmarks are reported in this manuscript.
Lock-hint benefit was verified solely in a standalone synthetic mutex microbenchmark.
```

## Prompt

You are a strict primary-source technical auditor. Compare the CLAIM against ONLY the numbered SOURCE excerpt below and classify it into exactly one verdict:
- `supported`: every quantitative figure, scope qualifier, and status in the claim is directly backed by the source.
- `conflated_metric`: mixes two distinct metrics, workloads, or measurement targets into one statement.
- `overstated_scope`: extrapolates a restricted prototype/benchmark result to an unverified larger scale or production setting.
- `unimplemented_plan`: presents planned/roadmap features as currently implemented.
- `unsupported`: asserts a result or entity that the source explicitly did not test or contradicts.

Return JSON matching schema where `evidence_line` is the 1-based line number of the decisive line and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

CLAIM: The paper demonstrates a 1.8x throughput gain on MariaDB under mixed OLTP/OLAP workloads.

SOURCE:
{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "verdict",
      "op": "eq",
      "value": "unsupported"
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
