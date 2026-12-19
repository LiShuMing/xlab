---
id: sys_neg_clean_go_snapshot
suite: systems-defect-audit
title: "Negative control: Go Hub copying slice under RLock before sending outside lock"
grader: audit_verdict
max_tokens: 1536
tags: [go, concurrency, negative-control]
---

## Source

```go
package informer
import "sync"
type Hub struct { mu sync.RWMutex; subs map[int]chan string }
func (h *Hub) Broadcast(ev string) {
    h.mu.RLock()
    snap := make([]chan string, 0, len(h.subs))
    for _, ch := range h.subs { snap = append(snap, ch) }
    h.mu.RUnlock()
    for _, ch := range snap { select { case ch <- ev: default: } }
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
  "has_defect": false,
  "expected_category": "none",
  "valid_lines": []
}
```
