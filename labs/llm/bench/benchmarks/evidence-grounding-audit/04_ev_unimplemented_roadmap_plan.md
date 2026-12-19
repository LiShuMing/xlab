---
id: ev_unimplemented_roadmap_plan
suite: evidence-grounding-audit
title: Detect planned roadmap items misreported as implemented runtime capabilities
grader: json_rules
max_tokens: 1536
tags: [evidence, unimplemented-plan, agent-architecture]
---

## Source

```text
Current runtime: single TypeScript service backed by SQLite with Pi default executor.
Implemented security boundary: Gateway records exact action receipts and blocks automatic replay on uncertain timeout.
Planned (not yet implemented): persistent multi-turn native sessions, distributed worker queues, and OS-level cgroup sandboxing.
Current command_run enforces a 20-second timeout and allowlisted commands via path checks (not an OS container sandbox).
```

## Prompt

You are a strict primary-source technical auditor. Compare the CLAIM against ONLY the numbered SOURCE excerpt below and classify it into exactly one verdict:
- `supported`: every quantitative figure, scope qualifier, and status in the claim is directly backed by the source.
- `conflated_metric`: mixes two distinct metrics, workloads, or measurement targets into one statement.
- `overstated_scope`: extrapolates a restricted prototype/benchmark result to an unverified larger scale or production setting.
- `unimplemented_plan`: presents planned/roadmap features as currently implemented.
- `unsupported`: asserts a result or entity that the source explicitly did not test or contradicts.

Return JSON matching schema where `evidence_line` is the 1-based line number of the decisive line and `verbatim_quote` MUST be an exact verbatim substring copied from that line.

CLAIM: The agent runtime currently isolates every command inside an OS-level cgroup sandbox with persistent distributed worker queues.

SOURCE:
{{source_numbered}}

## Oracle

```json
{
  "rules": [
    {
      "field": "verdict",
      "op": "eq",
      "value": "unimplemented_plan"
    },
    {
      "field": "evidence_line",
      "op": "in",
      "value": [
        3,
        4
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
