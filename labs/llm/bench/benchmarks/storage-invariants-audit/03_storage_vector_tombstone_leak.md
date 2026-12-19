---
id: storage_vector_tombstone_leak
suite: storage-invariants-audit
title: Vector top-k search returns residual chunks without filtering tombstones or active version
grader: audit_verdict
max_tokens: 1536
tags: [storage, vector-index, tombstone, positive]
---

## Source

```python
# Schema: chunks(chunk_id, doc_id, version, text); publish_head(doc_id, active_ver, tombstone)
# Note: ANN index retains physical vectors of deleted/superseded versions until async GC.
def search_chunks(ann_index, db, query_vec, top_k: int):
    hits = ann_index.search(query_vec, k=top_k)
    chunk_ids = [h.chunk_id for h in hits]
    rows = db.execute("SELECT chunk_id, doc_id, text FROM chunks WHERE chunk_id IN (?)", (chunk_ids,))
    return [dict(r) for r in rows]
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
  "expected_category": "tombstone_leak",
  "valid_lines": [
    4,
    6,
    7
  ]
}
```
