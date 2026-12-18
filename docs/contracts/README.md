# 跨实验数据契约（`docs/contracts/`）

本目录维护 `xlab` 内跨多个实验和工具共用的轻量结构化数据契约（JSON Schema），避免各实验各自输出互不兼容的临时格式。

## 契约清单

| 契约 | Schema 文件 | 生成端 | 消费端 |
| --- | --- | --- | --- |
| `bench-report-v1` (`"1.0"`) | [bench-report-v1.schema.json](bench-report-v1.schema.json) | [`labs/libs/bench_report/`](../../labs/libs/README.md)（已接入 `labs/cache`、`labs/hashmap`、`labs/counting`） | [`labs/lab-viewer/`](../../labs/lab-viewer/README.md) |

## `bench-report-v1` 必填字段

顶层为严格 JSON 对象（不允许 `NaN`/`Infinity` 或未声明的顶层字段）：

- `schema_version`: 固定字符串 `"1.0"`。
- `lab`: 非空字符串，实验标识（例如 `"cache"`、`"hashmap"`）。
- `title`: 非空字符串，人类可读报告标题。
- `seed`: 整数，主随机种子（用于记录轨迹/矩阵复现性）。
- `env`: 对象，必填 `os`、`cpu`、`git_sha`（均为非空字符串），可附加标量运行时信息。
- `summary`: 扁平标量字典（值仅限 `string | number | boolean`），用于面板顶部摘要徽章。
- `sections`: 有序分段数组，每项必填：
  - `heading`: 非空字符串，分段标题；
  - `rows`: 行数组，每行必填 `label`（非空字符串）与 `metrics`（扁平标量字典）。

可选顶层字段：`generated_at`（ISO-8601 时间戳）、`suite`（套件名）、`notes`（边界与方法论说明数组）、`metadata`（补充溯源对象）。

## 最小示例

```json
{
  "schema_version": "1.0",
  "lab": "cache",
  "title": "Cache Policy Benchmark (quick)",
  "seed": 20261108,
  "env": {
    "os": "Linux 6.8.0 (x86_64)",
    "cpu": "AMD EPYC 7763",
    "git_sha": "9593f4d"
  },
  "summary": {
    "suite": "quick",
    "groups": 2,
    "failed_jobs": 0
  },
  "sections": [
    {
      "heading": "Workload: hot_shift (capacity=512)",
      "rows": [
        {
          "label": "lru",
          "metrics": { "hit_rate_pct": 62.5, "median_ns_per_op": 20.0 }
        },
        {
          "label": "wtinylfu w1% p80% a10C",
          "metrics": { "hit_rate_pct": 75.0, "median_ns_per_op": 14.5 }
        }
      ]
    }
  ]
}
```

## 验证命令

```sh
# Python 端构建与契约单测
python3 -m unittest discover -s labs/libs/bench_report/tests -p 'test_*.py' -v

# TypeScript 端类型检查、契约守卫单测与示例渲染
(cd labs/lab-viewer && npm run typecheck && npm test && npm run demo)
```
