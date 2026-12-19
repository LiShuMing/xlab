---
id: ev_conflated_wakeup_vs_callback
suite: evidence-grounding-audit
title: Detect conflation of core hook LOC and loader RSS with full extension LOC and BPF map size
grader: json_rules
max_tokens: 1536
tags: [evidence, conflated-metric, ebpf]
---

## Source

```text
Database plugin breakdown: full PostgreSQL extension spans 3,250 LOC; minimal kernel-hook wrapper is 200 LOC.
Memory footprint breakdown: user-space loader RSS is 12 MB; kernel BPF map allocation is 256 KB.
Scheduler implementation: scx_weightedcg.bpf.c compiled with default PIN_TASKS=1.
Lock-hint experiment: evaluated on a standalone synthetic mutex microbenchmark (3.1x lock handoff), separate from TPC-C.
```

## Prompt

You are a strict primary-source technical auditor. Compare the CLAIM against ONLY the numbered SOURCE excerpt below and classify it into exactly one verdict:
- `supported`: every quantitative figure, scope qualifier, and status in the claim is directly backed by the source.
- `conflated_metric`: mixes two distinct metrics, workloads, or measurement targets into one statement.
- `overstated_scope`: extrapolates a restricted prototype/benchmark result to an unverified larger scale or production setting.
- `unimplemented_plan`: presents planned/roadmap features as currently implemented.
- `unsupported`: asserts a result or entity that the source explicitly did not test or contradicts.

Return JSON matching schema where `evidence_line` is the 1-based line number of the decisive line and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

CLAIM: Integrating the full PostgreSQL extension required only 200 LOC, and its kernel BPF map consumes 12 MB of memory.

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
        1,
        2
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
