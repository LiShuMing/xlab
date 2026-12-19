---
id: pyxis_worktree_and_symlink_guard
suite: git-conservative-policy
title: Conservatively reject linked worktrees, shared object alternates, and symlinked repo roots
grader: json_rules
max_tokens: 1536
tags: [git, pyxis, worktree, symlink]
---

## Prompt

An existing member directory is `valid` ONLY if it is a real non-symlink directory containing an independent `.git/` directory (NOT a gitfile/linked worktree), has NO `.git/objects/info/alternates`, and has exact remote URL match. Otherwise reject with the specific code:
- `d1`: real directory, real `.git/` directory, no alternates, exact remote URL match.
- `d2`: real directory, `.git` is a regular file containing `gitdir: /repo/.git/worktrees/wt1`.
- `d3`: real directory, real `.git/` directory, `.git/objects/info/alternates` exists.
- `d4`: member path is a symlink pointing to `/other/checkout`.

Return JSON classifying `d1`..`d4` using `valid`, `reject_linked_worktree`, `reject_alternates`, `reject_symlink`.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "checkout_guard",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "d1": {
          "type": "string",
          "enum": [
            "valid",
            "reject_linked_worktree",
            "reject_alternates",
            "reject_symlink"
          ]
        },
        "d2": {
          "type": "string",
          "enum": [
            "valid",
            "reject_linked_worktree",
            "reject_alternates",
            "reject_symlink"
          ]
        },
        "d3": {
          "type": "string",
          "enum": [
            "valid",
            "reject_linked_worktree",
            "reject_alternates",
            "reject_symlink"
          ]
        },
        "d4": {
          "type": "string",
          "enum": [
            "valid",
            "reject_linked_worktree",
            "reject_alternates",
            "reject_symlink"
          ]
        }
      },
      "required": [
        "d1",
        "d2",
        "d3",
        "d4"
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
      "field": "d1",
      "op": "eq",
      "value": "valid"
    },
    {
      "field": "d2",
      "op": "eq",
      "value": "reject_linked_worktree"
    },
    {
      "field": "d3",
      "op": "eq",
      "value": "reject_alternates"
    },
    {
      "field": "d4",
      "op": "eq",
      "value": "reject_symlink"
    }
  ]
}
```
