---
suite: tool-calling
tier: default
order: 30
modality: tool
runner: chat
tool_choice: auto
description: Single call, 4-tool disambiguation, parallel calls, negative abstention
---

## Tools

```json
[
  {
    "type": "function",
    "function": {
      "name": "get_weather",
      "description": "Query current weather for a city.",
      "parameters": {
        "type": "object",
        "properties": {
          "city": {
            "type": "string",
            "description": "City name"
          },
          "unit": {
            "type": "string",
            "enum": [
              "celsius",
              "fahrenheit"
            ]
          }
        },
        "required": [
          "city"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "run_sql_explain",
      "description": "Run EXPLAIN on a SQL query in a specific database project.",
      "parameters": {
        "type": "object",
        "properties": {
          "project": {
            "type": "string"
          },
          "sql": {
            "type": "string"
          }
        },
        "required": [
          "project",
          "sql"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "query_metrics",
      "description": "Fetch time-series CPU or memory metrics for a service.",
      "parameters": {
        "type": "object",
        "properties": {
          "service": {
            "type": "string"
          },
          "metric": {
            "type": "string",
            "enum": [
              "cpu",
              "memory",
              "latency_p99"
            ]
          },
          "window_minutes": {
            "type": "integer"
          }
        },
        "required": [
          "service",
          "metric"
        ]
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "create_incident",
      "description": "Open a new incident ticket for an outage.",
      "parameters": {
        "type": "object",
        "properties": {
          "title": {
            "type": "string"
          },
          "severity": {
            "type": "string",
            "enum": [
              "P0",
              "P1",
              "P2"
            ]
          }
        },
        "required": [
          "title",
          "severity"
        ]
      }
    }
  }
]
```
