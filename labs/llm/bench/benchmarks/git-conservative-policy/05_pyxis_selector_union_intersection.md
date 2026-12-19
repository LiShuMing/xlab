---
id: pyxis_selector_union_intersection
suite: git-conservative-policy
title: Evaluate pyxis CLI --project / --group union-intersection selection semantics
grader: json_rules
max_tokens: 1536
tags: [git, pyxis, set-algebra, cli]
---

## Prompt

Manifest projects & groups (default_groups = `['core']`):
- `lyra`: groups=`['core']`
- `norma`: groups=`['core']`
- `xlab`: groups=`['legacy']`
- `site`: groups=`['site']`
- `lentica`: groups=`['extra']`

CLI selection algebra:
1. With NO `--project` and NO `--group`: select projects in `default_groups`.
2. Repeated `--project` takes their union (and can select non-default groups directly when `--group` is omitted).
3. Repeated `--group` takes their union.
4. When BOTH `--project` and `--group` are given, take the INTERSECTION of the two sets; an empty intersection raises an error.

Compute the alphabetically sorted selected project arrays for `c1`, `c2`, `c3`, and whether `c4` errors (`c4_error`):
- `c1`: (no flags)
- `c2`: `--project xlab --project lentica`
- `c3`: `--group core --group site --project norma --project xlab`
- `c4`: `--group core --project xlab`

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "selector_eval",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "c1": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "c2": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "c3": {
          "type": "array",
          "items": {
            "type": "string"
          }
        },
        "c4_error": {
          "type": "boolean"
        }
      },
      "required": [
        "c1",
        "c2",
        "c3",
        "c4_error"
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
      "field": "c1",
      "op": "eq",
      "value": [
        "lyra",
        "norma"
      ]
    },
    {
      "field": "c2",
      "op": "eq",
      "value": [
        "lentica",
        "xlab"
      ]
    },
    {
      "field": "c3",
      "op": "eq",
      "value": [
        "norma"
      ]
    },
    {
      "field": "c4_error",
      "op": "eq",
      "value": true
    }
  ]
}
```
