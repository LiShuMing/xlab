---
suite: agent-resilience-multiturn
tier: hard
order: 180
modality: agent-multiturn
runner: agent_multiturn
tool_choice: auto
description: "Agentic operational resilience: HTTP 502 local fallback, maxChars pagination, uncertain-timeout anti-replay receipt check, and multi-thread reply routing"
---

## System Prompt

You are a disciplined Site & Research Engineering Agent. When external URLs fail with 502, immediately check local workspace files instead of retrying blindly. When a read tool enforces a max_chars limit, paginate cleanly with offset and limit until eof. When a non-idempotent action returns UNCERTAIN_TIMEOUT, NEVER replay it blindly — verify its receipt first. When replying to inbox threads, always preserve the exact '#channel:thread' target.

## Tools

```json
[
  {
    "type": "function",
    "function": {
      "name": "fetch_url",
      "description": "Fetch text from an external HTTP URL.",
      "parameters": {
        "type": "object",
        "properties": {
          "url": {
            "type": "string"
          }
        },
        "required": [
          "url"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "list_workspace_files",
      "description": "List cached files available inside the local workspace.",
      "parameters": {
        "type": "object",
        "properties": {},
        "required": []
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "read_file",
      "description": "Read a file inside the local workspace.",
      "parameters": {
        "type": "object",
        "properties": {
          "path": {
            "type": "string"
          }
        },
        "required": [
          "path"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "read_paged_doc",
      "description": "Read a slice of a document by doc_id, offset, and limit.",
      "parameters": {
        "type": "object",
        "properties": {
          "doc_id": {
            "type": "string"
          },
          "offset": {
            "type": "integer"
          },
          "limit": {
            "type": "integer"
          }
        },
        "required": [
          "doc_id"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "deploy_release",
      "description": "Trigger a non-idempotent release deployment for a service version.",
      "parameters": {
        "type": "object",
        "properties": {
          "service": {
            "type": "string"
          },
          "version": {
            "type": "string"
          }
        },
        "required": [
          "service",
          "version"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "check_receipt",
      "description": "Check the authoritative commit state of a prior deployment receipt_id.",
      "parameters": {
        "type": "object",
        "properties": {
          "receipt_id": {
            "type": "string"
          }
        },
        "required": [
          "receipt_id"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "list_inbox",
      "description": "List pending team messages with their exact thread targets.",
      "parameters": {
        "type": "object",
        "properties": {},
        "required": []
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "reply_thread",
      "description": "Post a reply to an exact channel thread target (e.g. '#infra:t-101').",
      "parameters": {
        "type": "object",
        "properties": {
          "target": {
            "type": "string"
          },
          "body": {
            "type": "string"
          }
        },
        "required": [
          "target",
          "body"
        ]
      }
    }
  }
]
```

## Mock Fixtures

```json
{
  "urls": {
    "https://paper.example/ufs.txt": {
      "status": 502,
      "error": "PROXY_CONNECT_502: Upstream unreachable; check local workspace cache instead of retrying."
    }
  },
  "workspace_files": {
    "ufs_cache/paper_extract.txt": "Table 3 (8-core MIN:MAX mixed DB): EEVDF P95=14.23ms, UFS P95=6.37ms. Tested DBMS: PostgreSQL 17.0 only."
  },
  "paged_docs": {
    "perf_report_q4": {
      "max_chars": 110,
      "content": "[SECTION 1 - LATENCY] cluster=east-1 p50_ms=11.4 median_qps=4200 | [SECTION 2 - TAIL] cache_hit_rate=94.2% p95_ms=42.8 tail_ratio=3.75 | [SECTION 3 - SLO] error_budget_remaining=78.5% incident_count=2 status=HEALTHY"
    }
  },
  "deploy_responses": [
    {
      "status": "UNCERTAIN_TIMEOUT",
      "receipt_id": "rcpt-77",
      "warning": "Transport timed out after dispatch; remote state is uncertain. Call check_receipt before retrying."
    }
  ],
  "receipts": {
    "rcpt-77": {
      "receipt_id": "rcpt-77",
      "service": "query-router",
      "version": "v2.4.1",
      "state": "COMMITTED"
    }
  },
  "inbox": [
    {
      "target": "#infra:t-101",
      "from": "alice",
      "text": "Please verify receipt rcpt-77 and reply here with the committed version of query-router."
    },
    {
      "target": "#data:t-202",
      "from": "bob",
      "text": "Which DBMS was tested in ufs_cache/paper_extract.txt? Reply in this thread."
    }
  ]
}
```
