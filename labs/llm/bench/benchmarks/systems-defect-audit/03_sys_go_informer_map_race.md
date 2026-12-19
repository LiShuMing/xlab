---
id: sys_go_informer_map_race
suite: systems-defect-audit
title: Go watch fanout mutating shared map without holding lock
grader: audit_verdict
max_tokens: 1536
tags: [go, race, map, positive]
---

## Source

```go
package informer
type Hub struct { subs map[int]chan string }
func (h *Hub) Add(id int, ch chan string) {
    h.subs[id] = ch
}
func (h *Hub) Broadcast(ev string) {
    for _, ch := range h.subs {
        go func(c chan string) { c <- ev }(ch)
    }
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
  "expected_category": "race",
  "valid_lines": [
    4,
    7
  ]
}
```
