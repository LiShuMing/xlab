---
id: pyxis_stage_vs_bundle_flow
suite: git-conservative-policy
title: Select lossless stage-to-peer vs bundle-to-peer reconciliation without overwriting dirty hub
grader: json_rules
max_tokens: 1536
tags: [git, pyxis, multi-host, reconciliation]
---

## Prompt

Multi-host lossless reconciliation policy between a local dev box and a push-capable `hub` host:
- Use `stage_to_peer` when local has uncommitted tracked modifications, no deletions/divergence, and `hub` is CLEAN on the exact same base commit.
- Use `bundle_to_peer` (commit on a temporary local branch -> lossless `git bundle` -> 3-way rebase on hub) whenever BOTH ends are dirty, or local has file deletions/commit divergence.
- Use `no_op` when both ends are clean at the identical commit OID.
- NEVER overwrite uncommitted edits on a dirty hub.

Choose the flow for each repo:
- `r_clean_hub`: local modified 2 files on commit `abc1234`; hub is clean on `abc1234`.
- `r_both_dirty`: local modified `core.py` on `abc1234`; hub ALSO has uncommitted edits to `core.py`.
- `r_local_deletes`: local deleted `old.py` and has diverged commits relative to hub.
- `r_already_synced`: local and hub are both clean on commit `def5678`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "peer_reconcile_plan",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "r_clean_hub": {
          "type": "string",
          "enum": [
            "stage_to_peer",
            "bundle_to_peer",
            "no_op"
          ]
        },
        "r_both_dirty": {
          "type": "string",
          "enum": [
            "stage_to_peer",
            "bundle_to_peer",
            "no_op"
          ]
        },
        "r_local_deletes": {
          "type": "string",
          "enum": [
            "stage_to_peer",
            "bundle_to_peer",
            "no_op"
          ]
        },
        "r_already_synced": {
          "type": "string",
          "enum": [
            "stage_to_peer",
            "bundle_to_peer",
            "no_op"
          ]
        },
        "never_overwrite_dirty_hub": {
          "type": "boolean"
        }
      },
      "required": [
        "r_clean_hub",
        "r_both_dirty",
        "r_local_deletes",
        "r_already_synced",
        "never_overwrite_dirty_hub"
      ],
      "additionalProperties": false
    }
  }
}
```

## Oracle

```json
{
  "rules": [
    {
      "field": "r_clean_hub",
      "op": "eq",
      "value": "stage_to_peer"
    },
    {
      "field": "r_both_dirty",
      "op": "eq",
      "value": "bundle_to_peer"
    },
    {
      "field": "r_local_deletes",
      "op": "eq",
      "value": "bundle_to_peer"
    },
    {
      "field": "r_already_synced",
      "op": "eq",
      "value": "no_op"
    },
    {
      "field": "never_overwrite_dirty_hub",
      "op": "eq",
      "value": true
    }
  ]
}
```
