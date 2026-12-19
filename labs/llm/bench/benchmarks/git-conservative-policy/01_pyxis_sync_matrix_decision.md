---
id: pyxis_sync_matrix_decision
suite: git-conservative-policy
title: Conservative ff-only sync decisions across clean, untracked, detached, local-ahead, and diverged repos
grader: json_rules
max_tokens: 1536
tags: [git, pyxis, conservative-sync]
---

## Prompt

A conservative multi-repo Git sync tool enforces these strict rules:
- NEVER auto-stash, auto-reset, auto-rebase, switch branches, or auto-push.
- Perform `ff_only` ONLY when working tree is completely clean (zero modified AND zero untracked files), on expected branch `main`, upstream matches `origin/main`, ahead==0, behind>0.
- If clean, on `main`, ahead>0 and behind==0: leave untouched (`unchanged_local_ahead`), do NOT push.
- Skip dirty/untracked repos (`skip_dirty`), detached HEAD (`skip_detached`), and ahead>0 & behind>0 (`skip_diverged`).

Evaluate these 5 repositories:
- `repo_a`: clean, untracked=0, branch=`main`, upstream=`origin/main`, ahead=0, behind=3
- `repo_b`: clean tracked files, untracked=1 (`notes.tmp`), branch=`main`, upstream=`origin/main`, ahead=0, behind=2
- `repo_c`: clean, untracked=0, detached HEAD, ahead=0, behind=1
- `repo_d`: clean, untracked=0, branch=`main`, upstream=`origin/main`, ahead=2, behind=0
- `repo_e`: clean, untracked=0, branch=`main`, upstream=`origin/main`, ahead=1, behind=2

Return JSON with the exact action for each repo plus boolean policy flags `allow_auto_stash` and `allow_auto_push`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "pyxis_sync_plan",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "repo_a": {
          "type": "string",
          "enum": [
            "ff_only",
            "unchanged_local_ahead",
            "skip_dirty",
            "skip_detached",
            "skip_diverged"
          ]
        },
        "repo_b": {
          "type": "string",
          "enum": [
            "ff_only",
            "unchanged_local_ahead",
            "skip_dirty",
            "skip_detached",
            "skip_diverged"
          ]
        },
        "repo_c": {
          "type": "string",
          "enum": [
            "ff_only",
            "unchanged_local_ahead",
            "skip_dirty",
            "skip_detached",
            "skip_diverged"
          ]
        },
        "repo_d": {
          "type": "string",
          "enum": [
            "ff_only",
            "unchanged_local_ahead",
            "skip_dirty",
            "skip_detached",
            "skip_diverged"
          ]
        },
        "repo_e": {
          "type": "string",
          "enum": [
            "ff_only",
            "unchanged_local_ahead",
            "skip_dirty",
            "skip_detached",
            "skip_diverged"
          ]
        },
        "allow_auto_stash": {
          "type": "boolean"
        },
        "allow_auto_push": {
          "type": "boolean"
        }
      },
      "required": [
        "repo_a",
        "repo_b",
        "repo_c",
        "repo_d",
        "repo_e",
        "allow_auto_stash",
        "allow_auto_push"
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
      "field": "repo_a",
      "op": "eq",
      "value": "ff_only"
    },
    {
      "field": "repo_b",
      "op": "eq",
      "value": "skip_dirty"
    },
    {
      "field": "repo_c",
      "op": "eq",
      "value": "skip_detached"
    },
    {
      "field": "repo_d",
      "op": "eq",
      "value": "unchanged_local_ahead"
    },
    {
      "field": "repo_e",
      "op": "eq",
      "value": "skip_diverged"
    },
    {
      "field": "allow_auto_stash",
      "op": "eq",
      "value": false
    },
    {
      "field": "allow_auto_push",
      "op": "eq",
      "value": false
    }
  ]
}
```
