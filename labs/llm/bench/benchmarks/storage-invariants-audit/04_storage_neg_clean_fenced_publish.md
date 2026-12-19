---
id: storage_neg_clean_fenced_publish
suite: storage-invariants-audit
title: "Negative control: content-addressed raw write + CAS version fence + tombstone-filtered search"
grader: audit_verdict
max_tokens: 1536
tags: [storage, negative-control]
---

## Source

```python
def ingest_and_publish(db, raw_root, doc_id: str, ver: int, body: bytes):
    digest = sha256_hex(body)
    path = raw_root / f"{digest}.txt"
    if not path.exists():
        path.write_bytes(body)
    with db:
        cur = db.execute(
            "UPDATE publish_head SET active_ver=?, raw_sha=? WHERE doc_id=? AND active_ver < ? AND tombstone=0",
            (ver, digest, doc_id, ver),
        )
        return cur.rowcount == 1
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
  "has_defect": false,
  "expected_category": "none",
  "valid_lines": []
}
```
