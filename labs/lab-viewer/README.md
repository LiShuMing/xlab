# lab-viewer：TypeScript 离线实验报告聚合、回归对比与可视化工具

零第三方运行时依赖的 **TypeScript** 工具（仅使用 Node.js 22.18+ 原生类型剥离与内置模块，无需 `tsx` 或 `node_modules`），原生支持 `bench-report-v1`（`1.0` / `1.1`，规范见 `docs/contracts/bench-report-v1.schema.json`）并向下兼容 `labs/slatedb-oss` 与 `duckdb-oss-compare` 格式。

支持四种模式：
- **聚合报告**：将多个 JSON 基准报告渲染为 Markdown 汇总或单文件离线 HTML（内嵌 SVG 柱图 + `labs/libs/report_ui` 搜索/排序交互）。
- **回归门禁（`--baseline` / `--candidate`）**：按硬件指纹与 `metric_specs` 方向对比两次运行，输出正负双向 Δ% 图并在超阈值回归时返回非零退出码。
- **跨实验总看板（`--catalog`）**：递归扫描 `.local/runs/**/bench-report*.json`，输出暖色纸质书风格离线 HTML（`labs/DASHBOARD.html`），包含左侧目录、领域分组、核心指标条形图与多轮历史趋势图。
- **配套文档渲染（`--doc`）**：将 `labs/ROADMAP.md` 与 `labs/CHANGELOG.md` 渲染为同风格离线 HTML（`labs/ROADMAP.html`、`labs/CHANGELOG.html`），与总看板共用顶部导航与主题切换。

## 前置条件

- Node.js 22.18+、`tsc`（零外部 npm 运行依赖）。

## 使用与验证

```sh
# 类型检查与单元测试（零外部依赖，离线可跑）
npm run typecheck
npm test

# 聚合报告为 Markdown 或单文件离线 HTML
node src/cli.ts --input fixtures --format markdown
node src/cli.ts --input fixtures --format html --out .local/dashboard.html

# 两次运行回归对比（同硬件指纹校验 + 回归门禁）
node src/cli.ts --baseline base.json --candidate cand.json --format markdown --fail-on-regression 15

# 递归扫描全仓实验结果生成纵向总看板
node src/cli.ts --catalog --input .. --format html --out .local/catalog.html
```
