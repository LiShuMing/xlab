# AGENTS.md — labs/lab-viewer（Tier 1 离线报告聚合面板）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是 `xlab` 跨实验基准报告的 Tier 1 TypeScript 工具。

## 定位与 Non-Goals

- 零运行时依赖的 TypeScript CLI，将多个实验产出的 `bench-report-v1`（及兼容旧格式）JSON 聚合为 Markdown 或单文件离线 HTML（内嵌 SVG）。
- **Non-Goals**：不引入外部 CDN、前端框架打包链或后端服务；不修改源实验报告文件。

## 架构与依赖方向

- `src/` 按「契约解析/适配器 → 聚合模型 → Markdown/HTML 渲染 → CLI」单向分层。
- 仅使用 Node.js 内置模块与 `tsconfig.json` `strict: true`；不得反向读取某个 lab 的私有源码。

## 硬性不变量

1. **离线单文件 HTML**：渲染结果必须完全自包含，不得引用外部 CSS/JS/字体 CDN。
2. **契约向后兼容**：以 `docs/contracts/bench-report-v1.schema.json` 为主契约，并保持对历史 `slatedb-oss` / `duckdb-oss-compare` 格式的解析兼容。
3. **输出隔离**：示例或本地生成报告只写入 `.local/`，不得提交生成物。

## 验证命令

```bash
source "$HOME/.ENVS/env.sh"
python3 tools/lab.py test lab-viewer
python3 tools/lab.py lint lab-viewer
```

## 已知陷阱

- 变更 HTML 转义或 SVG 数值格式化时，必须覆盖空报告、负数/零值与含特殊 HTML 字符的用例，避免 XSS 或 `NaN` 坐标破坏图形。
