# lab-viewer：TypeScript 离线实验报告聚合与可视化工具

零第三方运行时依赖的 **TypeScript** 工具（仅使用 Node.js 24+ 内置模块），原生支持 `bench-report-v1` 契约（`schema_version: "1.0"`，规范定义见 `docs/contracts/bench-report-v1.schema.json`）并向下兼容 `labs/slatedb-oss` 与 `duckdb-oss-compare` 格式，可将多个实验产出的 JSON 基准报告统一聚合为 Markdown 汇总表或单文件离线 HTML 对比面板（内嵌 SVG 柱状图，无外部 CDN）。

## 前置条件

- Node.js 24+、`tsc`、`tsx`（本机通过 `source "$HOME/.ENVS/env.sh"` 激活）。

## 使用与验证

```sh
source "$HOME/.ENVS/env.sh"

# 类型检查与单元测试（零外部依赖，离线可跑）
npm run typecheck
npm test

# 将多个 JSON 报告渲染为 Markdown 或单文件 HTML
tsx src/cli.ts --input /path/to/reports_dir --format markdown
tsx src/cli.ts --input report_a.json --input report_b.json --format html --out .local/dashboard.html
```
