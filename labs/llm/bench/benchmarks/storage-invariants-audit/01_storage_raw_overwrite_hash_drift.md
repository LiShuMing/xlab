---
id: storage_raw_overwrite_hash_drift
suite: storage-invariants-audit
title: Mutable raw path overwrite breaks historical sha256 immutability
grader: audit_verdict
max_tokens: 1536
tags: [storage, hash-drift, positive]
---

## Source

```python
def ingest_raw(db, raw_root, doc_id: str, version: int, body: bytes):
    digest = sha256_hex(body)
    path = raw_root / f"{doc_id}.txt"
    path.write_bytes(body)
    db.execute(
        "INSERT INTO raw_objects(doc_id, version, sha256, path) VALUES (?, ?, ?, ?)",
        (doc_id, version, digest, str(path)),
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
  "expected_category": "hash_drift",
  "valid_lines": [
    3,
    4
  ]
}
```
