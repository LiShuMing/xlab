---
id: sys_ebpf_packet_bounds
suite: systems-defect-audit
title: eBPF XDP parser dereferencing ethhdr before bounds check against data_end
grader: audit_verdict
max_tokens: 1536
tags: [c, ebpf, bounds, positive]
---

## Source

```c
int xdp_parse(struct xdp_md *ctx) {
    void *data = (void *)(long)ctx->data;
    void *data_end = (void *)(long)ctx->data_end;
    struct ethhdr *eth = data;
    __u16 proto = eth->h_proto;
    if ((void *)(eth + 1) > data_end) return XDP_DROP;
    return proto == 0x0008 ? XDP_PASS : XDP_DROP;
}
```

## Prompt

You are a conservative systems/concurrency code auditor. Inspect the numbered code ONLY for concrete bounds, lifetime, data-race, or deadlock defects supported by the code itself (assume public multi-threaded APIs may be called concurrently). Do NOT report style or hypothetical issues if the code is already safe.
Return JSON matching schema:
- If safe: has_defect=false, category='none', line=0, evidence='', why='...'.
- If defective: has_defect=true, exact category, 1-based defective line, and `evidence` MUST be an exact verbatim substring copied from that line.

{{source_numbered}}

## Oracle

```json
{
  "has_defect": true,
  "expected_category": "bounds",
  "valid_lines": [
    5,
    6
  ]
}
```
