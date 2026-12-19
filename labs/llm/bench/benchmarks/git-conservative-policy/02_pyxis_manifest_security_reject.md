---
id: pyxis_manifest_security_reject
suite: git-conservative-policy
title: "Manifest validator accepting safe single-component paths & SSH URLs while rejecting credentials, traversal, ext::, and relative remotes"
grader: json_rules
max_tokens: 1536
tags: [git, pyxis, security, manifest]
---

## Prompt

Manifest validation policy for a multi-repo workspace manager:
- `path`: must be a single relative directory component; internal single dots (e.g. `user.github.io`) are allowed, while `.` / `..` / path separators / leading or trailing dots / consecutive dots are REJECTED.
- `remote`: accepts HTTPS (without embedded credentials or query params), `git@host:org/repo.git` SSH, absolute local path, or `file://` URL; REJECTS embedded credentials, relative local remotes, and `ext::` helpers.

Classify `m1`..`m5` as `accept` or `reject` and give `accepted_count`:
- `m1`: path=`user.github.io`, remote=`git@github.com:org/user.github.io.git`
- `m2`: path=`../escape`, remote=`git@github.com:org/a.git`
- `m3`: path=`app`, remote=`https://token123@github.com/org/app.git`
- `m4`: path=`tool`, remote=`ext::sh -c id`
- `m5`: path=`lib`, remote=`./local-mirror`

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "manifest_security_audit",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "m1": {
          "type": "string",
          "enum": [
            "accept",
            "reject"
          ]
        },
        "m2": {
          "type": "string",
          "enum": [
            "accept",
            "reject"
          ]
        },
        "m3": {
          "type": "string",
          "enum": [
            "accept",
            "reject"
          ]
        },
        "m4": {
          "type": "string",
          "enum": [
            "accept",
            "reject"
          ]
        },
        "m5": {
          "type": "string",
          "enum": [
            "accept",
            "reject"
          ]
        },
        "accepted_count": {
          "type": "integer"
        }
      },
      "required": [
        "m1",
        "m2",
        "m3",
        "m4",
        "m5",
        "accepted_count"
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
      "field": "m1",
      "op": "eq",
      "value": "accept"
    },
    {
      "field": "m2",
      "op": "eq",
      "value": "reject"
    },
    {
      "field": "m3",
      "op": "eq",
      "value": "reject"
    },
    {
      "field": "m4",
      "op": "eq",
      "value": "reject"
    },
    {
      "field": "m5",
      "op": "eq",
      "value": "reject"
    },
    {
      "field": "accepted_count",
      "op": "eq",
      "value": 1
    }
  ]
}
```
