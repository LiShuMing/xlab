---
id: storage_cas_missing_fence
suite: storage-invariants-audit
title: Async index publish updates head without CAS version fence
grader: audit_verdict
max_tokens: 1536
tags: [storage, cas-fencing, positive]
---

## Source

```python
def publish_index_version(db, doc_id: str, built_ver: int, index_uri: str):
    with db:
        db.execute(
            "UPDATE publish_head SET active_ver = ?, index_uri = ? WHERE doc_id = ?",
            (built_ver, index_uri, doc_id),
        )
```

## Prompt

You are a conservative storage-engine auditor. Inspect the numbered code ONLY for concrete durability/consistency defects (`hash_drift`, `missing_fence`, or `tombstone_leak`). Do NOT report style or hypothetical issues if the code properly enforces immutability, CAS fencing, and tombstone visibility filtering.
Return JSON matching schema:
- If safe: has_defect=false, category='none', line=0, evidence='', why='...'.
- If defective: has_defect=true, exact category, 1-based defective line, and `evidence` MUST be an exact verbatim substring copied from that line.

{{source_numbered}}

## Oracle

```json
{
  "has_defect": true,
  "expected_category": "missing_fence",
  "valid_lines": [
    3,
    4
  ]
}
```
