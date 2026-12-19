---
id: ray_autoscaler_strict_pack
suite: ai-infra-scheduling
title: Ray Autoscaler v2 STRICT_PACK GPU bin-packing & infeasibility detection
grader: json_rules
max_tokens: 1536
tags: [ray, autoscaler, bin-packing]
---

## Prompt

A Ray cluster starts with 0 worker nodes. The only available worker node type is `gpu-4x` (`4 GPUs, 32 CPUs`, max cluster size = 6 nodes).
Five `STRICT_PACK` placement groups are requested (each placement group must fit completely on a SINGLE node; multiple placement groups may share one node if GPU and CPU sums do not exceed node capacity):
- `pg_a`: (3 GPU, 8 CPU)
- `pg_b`: (2 GPU, 8 CPU)
- `pg_c`: (2 GPU, 8 CPU)
- `pg_d`: (1 GPU, 8 CPU)
- `pg_e`: (5 GPU, 16 CPU)

Compute the minimum number of `gpu-4x` nodes needed to schedule ALL feasible placement groups, the total GPUs allocated to feasible placement groups, and the sorted list of infeasible placement group IDs.

## Response Format

```json
{
  "type": "json_schema",
  "json_schema": {
    "name": "autoscaler_pack_plan",
    "strict": true,
    "schema": {
      "type": "object",
      "properties": {
        "min_nodes_needed": {
          "type": "integer"
        },
        "total_allocated_gpus": {
          "type": "integer"
        },
        "infeasible_pgs": {
          "type": "array",
          "items": {
            "type": "string"
          }
        }
      },
      "required": [
        "min_nodes_needed",
        "total_allocated_gpus",
        "infeasible_pgs"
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
      "field": "min_nodes_needed",
      "op": "eq",
      "value": 2
    },
    {
      "field": "total_allocated_gpus",
      "op": "eq",
      "value": 8
    },
    {
      "field": "infeasible_pgs",
      "op": "eq",
      "value": [
        "pg_e"
      ]
    }
  ]
}
```
