/**
 * Pure Markdown and self-contained HTML renderers for normalized xlab benchmark reports
 * and multi-lab longitudinal catalogs.
 *
 * Formal technical-report typography and layout: calm slate-navy header (#0f293a),
 * restrained teal accent (#0f6a6f), warm light canvas (#f7f9fb), crisp card elevation,
 * sticky blog-style left TOC with scrollspy, formatted tabular numbers, print styles,
 * and zero external dependencies. All dynamic text is escaped prior to interpolation.
 */

import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
  DOMAINS,
  FALLBACK_DOMAIN,
  describeDirection,
  formatDisplayNumber,
  formatPrimarySnapshot,
  getDomainForLab,
  getLabNarrative,
  selectPrimaryMetricKey,
} from "./catalog_meta.ts";
import type { BenchMetricSpec, BenchReportEnv, MetricRow, NormalizedReport } from "./loader.ts";

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeMarkdownCell(text: string): string {
  return text
    .replaceAll("\r\n", " ")
    .replaceAll("\n", " ")
    .replaceAll("\r", " ")
    .replaceAll("|", "\\|");
}

function slugifyId(text: string): string {
  return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "item";
}

function isChartableNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

function formatTimestamp(raw?: string): string {
  if (!raw || raw === "-") return "—";
  const m = raw.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2}(?:\.\d+)?)?(Z|[+-]\d{2}:\d{2})?$/);
  if (!m) return raw;
  const [, date, hm, tz] = m;
  if (tz === "Z") return `${date} ${hm} UTC`;
  if (tz === "+08:00") return `${date} ${hm} UTC+8`;
  return tz ? `${date} ${hm} ${tz}` : `${date} ${hm}`;
}

function formatHostTag(env?: BenchReportEnv): string {
  if (!env) return "—";
  if (typeof env["host_fingerprint"] === "string" && env["host_fingerprint"].trim().length > 0) {
    return env["host_fingerprint"].trim();
  }
  const cpu = env.cpu ?? "";
  const xeon = cpu.match(/Xeon\(R\)\s+Platinum\s+(\d+)/i);
  if (xeon) return `xeon-${xeon[1]}`;
  return cpu.length > 24 ? `${cpu.slice(0, 21)}...` : cpu || "—";
}

function collectColumns(rows: readonly MetricRow[]): string[] {
  const cols = new Set<string>();
  for (const row of rows) {
    for (const key of Object.keys(row.metrics)) {
      cols.add(key);
    }
  }
  return [...cols];
}

function loadSharedReportUiJs(): string {
  const here = dirname(fileURLToPath(import.meta.url));
  const candidate = resolve(here, "..", "..", "libs", "report_ui", "report.js");
  if (!existsSync(candidate)) return "";
  return readFileSync(candidate, "utf8").trimEnd();
}

function renderReportBodyMarkdown(
  report: NormalizedReport,
  headingLevel: "##" | "###" = "##",
  catalogMode = false,
): string {
  const subLevel = headingLevel === "##" ? "###" : "####";
  const lines: string[] = [];
  const narrative = getLabNarrative(report.lab);
  const displayTitle =
    catalogMode && narrative !== undefined
      ? `${report.lab} — ${narrative.shortTitle}`
      : report.title;
  lines.push(`${headingLevel} ${displayTitle}`);

  if (catalogMode) {
    const metaParts = [`套件 \`${report.suite ?? "default"}\``];
    if (report.generatedAt !== undefined) metaParts.push(`更新 \`${formatTimestamp(report.generatedAt)}\``);
    if (report.env?.git_sha !== undefined) metaParts.push(`提交 \`${report.env.git_sha.slice(0, 8)}\``);
    if (narrative?.resultsDoc !== undefined) {
      metaParts.push(`完整分析：[${narrative.resultsDoc}](${narrative.resultsDoc})`);
    }
    lines.push(`> ${metaParts.join(" · ")}`);
    if (narrative !== undefined) {
      lines.push("", `- **测试目标**：${narrative.what}`, `- **核心结论**：${narrative.takeaway}`);
    }
  } else {
    const metaParts = [`\`${report.sourceFile}\` (\`${report.lab}\`)`];
    if (report.suite !== undefined) metaParts.push(`suite=\`${report.suite}\``);
    if (report.generatedAt !== undefined) metaParts.push(`generated_at=\`${report.generatedAt}\``);
    lines.push(`- Source: ${metaParts.join(" · ")}`);
    const summaryPairs = Object.entries(report.summary)
      .map(([k, v]) => `\`${k}=${String(v)}\``)
      .join(" | ");
    if (summaryPairs.length > 0) {
      lines.push(`- Summary: ${summaryPairs}`);
    }
  }
  if (report.notes !== undefined && report.notes.length > 0) {
    lines.push(`- **口径说明**：${report.notes.map((n) => escapeMarkdownCell(n)).join("；")}`);
  }
  if (report.artifacts !== undefined && report.artifacts.length > 0) {
    const arts = report.artifacts.map((a) => `\`${a.kind}:${a.path}\``).join(", ");
    lines.push(`- **关联产物**：${arts}`);
  }
  lines.push("");

  for (const section of report.sections) {
    lines.push(`${subLevel} ${section.heading}`);
    const cols = collectColumns(section.rows);
    const headerCols = cols.map((c) => escapeMarkdownCell(c));
    lines.push(`| Case | ${headerCols.join(" | ")} |`);
    lines.push(`| --- | ${cols.map(() => "---").join(" | ")} |`);
    for (const row of section.rows) {
      const vals = cols.map((c) => {
        const val = row.metrics[c];
        if (val === undefined) return "—";
        if (catalogMode && typeof val === "number") return formatDisplayNumber(val);
        return escapeMarkdownCell(String(val));
      });
      lines.push(`| ${escapeMarkdownCell(row.label)} | ${vals.join(" | ")} |`);
    }
    lines.push("");
  }
  return lines.join("\n");
}

export function renderMarkdown(reports: readonly NormalizedReport[]): string {
  const lines: string[] = ["# xlab Benchmark Report Summary", ""];
  if (reports.length === 0) {
    lines.push("No JSON reports found.");
    return lines.join("\n") + "\n";
  }

  for (const report of reports) {
    lines.push(renderReportBodyMarkdown(report, "##", false));
  }
  return lines.join("\n").trimEnd() + "\n";
}

function renderBarSvg(
  rows: readonly MetricRow[],
  metricKey: string,
  metricSpecs?: Readonly<Record<string, BenchMetricSpec>>,
): string {
  const points = rows
    .map((r) => ({ label: r.label, val: r.metrics[metricKey] }))
    .filter((p): p is { label: string; val: number } => isChartableNumber(p.val));
  if (points.length === 0) return "";

  const maxVal = Math.max(...points.map((p) => p.val), 1e-9);
  const longestLabel = Math.max(...points.map((p) => p.label.length), 8);
  const labelW = Math.min(250, Math.max(150, longestLabel * 7 + 18));
  const barMaxW = 340;
  const viewW = labelW + barMaxW + 108;
  const rowH = 30;
  const height = points.length * rowH + 16;
  const maxChars = Math.floor((labelW - 14) / 7);
  const dir = describeDirection(metricKey, metricSpecs);
  const hintBits = [
    dir.unit,
    dir.arrow ? `${dir.arrow} ${dir.label}` : "",
    points.length > 1 && dir.arrow ? "深青绿为组内最优" : "",
  ].filter(Boolean);
  const hintHtml =
    hintBits.length > 0 ? `<span class="chart-hint">${escapeHtml(hintBits.join(" · "))}</span>` : "";

  const bestVal =
    dir.arrow === "↑"
      ? Math.max(...points.map((p) => p.val))
      : dir.arrow === "↓"
        ? Math.min(...points.filter((p) => p.val > 0).map((p) => p.val))
        : Number.NaN;

  const bars = points
    .map((p, i) => {
      const y = i * rowH + 8;
      const w = Math.max(3, Math.round((p.val / maxVal) * barMaxW));
      const shownLabel =
        p.label.length > maxChars ? `${p.label.slice(0, Math.max(4, maxChars - 3))}...` : p.label;
      const isBest = Number.isFinite(bestVal) && points.length > 1 && Math.abs(p.val - bestVal) < 1e-12;
      const fill = isBest ? "#0f6a6f" : "#6488a3";
      const valText = formatDisplayNumber(p.val);
      return [
        `<text x="0" y="${y + 16}" fill="#334b60" font-size="11.5" font-family="ui-monospace,SFMono-Regular,Menlo,monospace">${escapeHtml(shownLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 4}" width="${barMaxW}" height="16" rx="4" fill="#edf2f7" />`,
        `<rect x="${labelW}" y="${y + 4}" width="${w}" height="16" rx="4" fill="${fill}" />`,
        `<text x="${labelW + barMaxW + 10}" y="${y + 16}" fill="${isBest ? "#0f6a6f" : "#253a4e"}" font-size="11.5" font-weight="${isBest ? "600" : "400"}" font-family="ui-monospace,SFMono-Regular,Menlo,monospace">${escapeHtml(valText)}</text>`,
      ].join("");
    })
    .join("");

  return `<div class="chart"><div class="chart-head"><div class="chart-title">${escapeHtml(metricKey)}</div>${hintHtml}</div><svg class="bar-svg" width="100%" viewBox="0 0 ${viewW} ${height}" role="img" aria-label="${escapeHtml(metricKey)} bar chart">${bars}</svg></div>`;
}

function renderTrendSvg(
  title: string,
  points: ReadonlyArray<{ readonly label: string; readonly value: number }>,
): string {
  if (points.length < 2) return "";
  const width = 540;
  const height = 142;
  const padL = 62;
  const padR = 26;
  const padT = 22;
  const padB = 30;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const minVal = Math.min(...points.map((p) => p.value));
  const maxVal = Math.max(...points.map((p) => p.value));
  const span = maxVal - minVal > 1e-12 ? maxVal - minVal : Math.max(Math.abs(maxVal), 1);

  const coords = points.map((p, idx) => {
    const x = padL + (idx / (points.length - 1)) * plotW;
    const y = padT + plotH - ((p.value - minVal) / span) * plotH;
    return { x, y, ...p };
  });
  const polyline = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const dots = coords
    .map(
      (c) =>
        `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4" fill="#0f6a6f" stroke="#ffffff" stroke-width="2" />` +
        `<text x="${c.x.toFixed(1)}" y="${(c.y - 8).toFixed(1)}" text-anchor="middle" fill="#142638" font-size="10.5" font-weight="600" font-family="ui-monospace,monospace">${escapeHtml(formatDisplayNumber(c.value))}</text>` +
        `<text x="${c.x.toFixed(1)}" y="${height - 8}" text-anchor="middle" fill="#64788a" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(c.label)}</text>`,
    )
    .join("");

  return `<div class="chart trend-card"><div class="chart-head"><div class="chart-title">Trend: ${escapeHtml(title)}</div><span class="chart-hint">${points.length} 次快照</span></div><svg width="100%" viewBox="0 0 ${width} ${height}" role="img" aria-label="Trend ${escapeHtml(title)}"><line x1="${padL}" y1="${padT}" x2="${width - padR}" y2="${padT}" stroke="#e2e8f0" stroke-dasharray="3,3" /><line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" stroke="#cbd5e1" /><text x="6" y="${padT + 4}" fill="#64788a" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(formatDisplayNumber(maxVal))}</text><text x="6" y="${padT + plotH}" fill="#64788a" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(formatDisplayNumber(minVal))}</text><polyline fill="none" stroke="#0f6a6f" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" points="${polyline}" />${dots}</svg></div>`;
}

function renderSectionHtml(
  sec: { readonly heading: string; readonly rows: readonly MetricRow[] },
  report: NormalizedReport,
  cardIdx: number,
  secIdx: number,
  formatNumbers = false,
): string {
  const cols = collectColumns(sec.rows);
  const narrative = getLabNarrative(report.lab);
  const primaryCol = selectPrimaryMetricKey(
    sec.rows,
    report.metricSpecs,
    secIdx === 0 ? narrative?.focusMetric : undefined,
  );
  const chart =
    primaryCol !== undefined && sec.rows.length > 0
      ? renderBarSvg(sec.rows, primaryCol, report.metricSpecs)
      : "";

  const headCells = [
    `<th>测试项</th>`,
    ...cols.map((c) => {
      const dir = describeDirection(c, report.metricSpecs);
      const arrow = dir.arrow ? ` <span class="dir-arrow" title="${escapeHtml(dir.label)}">${dir.arrow}</span>` : "";
      return `<th>${escapeHtml(c)}${arrow}</th>`;
    }),
  ].join("");

  const numericCols = cols.filter((c) => sec.rows.some((r) => typeof r.metrics[c] === "number"));
  const sortOptions = numericCols
    .slice(0, 6)
    .flatMap((c) => {
      const key = `m${cols.indexOf(c)}`;
      return [
        `<option value="${key}:asc">${escapeHtml(c)} ↑ 升序</option>`,
        `<option value="${key}:desc">${escapeHtml(c)} ↓ 降序</option>`,
      ];
    })
    .join("");

  const bodyRows = sec.rows
    .map((r) => {
      const dataAttrs = numericCols
        .slice(0, 6)
        .map((c) => {
          const val = r.metrics[c];
          const key = `m${cols.indexOf(c)}`;
          return typeof val === "number" && Number.isFinite(val) ? ` data-${key}="${val}"` : "";
        })
        .join("");
      const cells = [
        `<td class="case-cell">${escapeHtml(r.label)}</td>`,
        ...cols.map((c) => {
          const val = r.metrics[c];
          if (typeof val === "number") {
            const shown = formatNumbers ? formatDisplayNumber(val) : String(val);
            return `<td class="num">${escapeHtml(shown)}</td>`;
          }
          if (typeof val === "boolean") {
            return `<td class="bool-cell">${val ? "是" : "否"}</td>`;
          }
          return `<td>${escapeHtml(val === undefined ? "—" : String(val))}</td>`;
        }),
      ].join("");
      const searchStr = `${r.label} ${Object.values(r.metrics).join(" ")}`.toLowerCase();
      return `<tr data-search="${escapeHtml(searchStr)}"${dataAttrs}>${cells}</tr>`;
    })
    .join("");

  const tableId = `tbl-${cardIdx}-${secIdx}`;
  const showControls = sec.rows.length >= 4;
  const controlsHtml = showControls
    ? `<div class="explorer-controls"><input type="search" data-report-search placeholder="按测试项或指标值筛选..." aria-label="筛选数据行" />${sortOptions ? `<select data-report-sort aria-label="按列排序"><option value="">默认顺序</option>${sortOptions}</select>` : ""}<button type="button" data-report-reset>重置</button><span class="count" data-report-count>显示 ${sec.rows.length} / ${sec.rows.length} 条</span></div>`
    : "";

  return `<section class="sub-section" data-report-explorer><h4>${escapeHtml(sec.heading)}</h4>${chart}${controlsHtml}<div class="table-wrap"><table id="${tableId}" data-report-table><thead><tr>${headCells}</tr></thead><tbody>${bodyRows}</tbody></table></div></section>`;
}

interface CardOptions {
  readonly anchorId?: string;
  readonly runCount?: number;
  readonly collapseAfter?: number;
  readonly catalogMode?: boolean;
}

const PROVENANCE_SUMMARY_KEYS = new Set([
  "schema_version",
  "os",
  "cpu",
  "git_sha",
  "suite",
  "seed",
  "host_fingerprint",
  "status",
]);

function renderReportCardHtml(
  report: NormalizedReport,
  cardIdx: number,
  options: CardOptions = {},
): string {
  const catalogMode = options.catalogMode === true;
  const narrative = catalogMode ? getLabNarrative(report.lab) : undefined;
  const domain = getDomainForLab(report.lab);

  const displayTitle =
    catalogMode && narrative !== undefined
      ? `${report.lab} — ${narrative.shortTitle}`
      : report.title;

  let headerMeta: string;
  if (catalogMode) {
    const bits = [`套件 ${report.suite ?? "default"}`];
    if (options.runCount !== undefined) bits.push(`快照 ${options.runCount} 次`);
    if (report.generatedAt !== undefined) bits.push(`更新 ${formatTimestamp(report.generatedAt)}`);
    if (report.env?.git_sha !== undefined) bits.push(`提交 ${report.env.git_sha.slice(0, 8)}`);
    headerMeta = bits.join(" · ");
  } else {
    const bits = [report.sourceFile, report.lab];
    if (report.suite !== undefined) bits.push(`suite=${report.suite}`);
    if (report.generatedAt !== undefined) bits.push(report.generatedAt);
    headerMeta = bits.join(" · ");
  }

  let badgesHtml = "";
  let provenanceHtml = "";
  if (catalogMode) {
    const keyStats = Object.entries(report.summary)
      .filter(([k]) => !PROVENANCE_SUMMARY_KEYS.has(k))
      .slice(0, 6);
    if (keyStats.length > 0) {
      badgesHtml = `<dl class="stat-strip">${keyStats
        .map(([k, v]) => {
          const shown = typeof v === "number" ? formatDisplayNumber(v) : String(v);
          return `<div class="stat-item"><dt>${escapeHtml(k)}</dt><dd>${escapeHtml(shown)}</dd></div>`;
        })
        .join("")}</dl>`;
    }

    const provRows: string[] = [
      `<li><strong>原始标题：</strong>${escapeHtml(report.title)}</li>`,
      `<li><strong>协议版本：</strong><code>${escapeHtml(report.schemaVersion ?? "1.0")}</code> · <strong>随机种子：</strong><code>${escapeHtml(String(report.seed ?? "—"))}</code></li>`,
    ];
    if (report.env !== undefined) {
      provRows.push(
        `<li><strong>Git 提交：</strong><code>${escapeHtml(report.env.git_sha)}</code> · <strong>硬件指纹：</strong><code>${escapeHtml(formatHostTag(report.env))}</code></li>`,
      );
    }
    if (report.run?.command !== undefined) {
      provRows.push(`<li><strong>复现命令：</strong><code>${escapeHtml(report.run.command)}</code></li>`);
    }
    if (report.notes !== undefined && report.notes.length > 0) {
      for (const note of report.notes) {
        provRows.push(`<li><strong>实验口径：</strong>${escapeHtml(note)}</li>`);
      }
    }
    if (report.artifacts !== undefined && report.artifacts.length > 0) {
      for (const a of report.artifacts) {
        const sha = a.sha256 ? ` (sha256: ${a.sha256.slice(0, 12)})` : "";
        provRows.push(`<li><strong>关联产物：</strong><code>${escapeHtml(a.kind)}</code> · <code>${escapeHtml(a.path)}</code>${escapeHtml(sha)}</li>`);
      }
    }
    provenanceHtml = `<details class="provenance-details"><summary>技术元数据、实验口径与审计字段</summary><ul>${provRows.join("")}</ul></details>`;
  } else {
    const badges = Object.entries(report.summary)
      .map(
        ([k, v]) =>
          `<span class="badge"><strong>${escapeHtml(k)}:</strong> ${escapeHtml(String(v))}</span>`,
      )
      .join("");
    badgesHtml = `<div class="badges">${badges}</div>`;
    const notesHtml =
      report.notes !== undefined && report.notes.length > 0
        ? `<details class="provenance-details"><summary>Notes (${report.notes.length})</summary><ul>${report.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul></details>`
        : "";
    const artifactsHtml =
      report.artifacts !== undefined && report.artifacts.length > 0
        ? `<details class="provenance-details"><summary>Artifacts (${report.artifacts.length})</summary><ul>${report.artifacts.map((a) => `<li><code>${escapeHtml(a.kind)}</code>: <code>${escapeHtml(a.path)}</code></li>`).join("")}</ul></details>`
        : "";
    provenanceHtml = `${notesHtml}${artifactsHtml}`;
  }

  const narrativeHtml =
    narrative !== undefined
      ? `<div class="lab-narrative"><div class="narrative-row"><span class="narrative-tag">测试目标</span><p>${escapeHtml(narrative.what)}</p></div><div class="narrative-row"><span class="narrative-tag is-conclusion">核心结论</span><p>${escapeHtml(narrative.takeaway)}</p></div></div>`
      : "";

  const collapseAfter = options.collapseAfter ?? 999;
  const orderedSections = [...report.sections];
  if (narrative?.focusSection !== undefined && orderedSections.length > collapseAfter) {
    const focusIdx = orderedSections.findIndex((s) =>
      s.heading.toLowerCase().includes(narrative.focusSection!.toLowerCase()),
    );
    if (focusIdx > 0) {
      const [promoted] = orderedSections.splice(focusIdx, 1);
      if (promoted !== undefined) orderedSections.unshift(promoted);
    }
  }
  const openSections = orderedSections.slice(
    0,
    orderedSections.length > collapseAfter + 1 ? collapseAfter : orderedSections.length,
  );
  const foldedSections = orderedSections.slice(openSections.length);

  const openHtml = openSections
    .map((sec, secIdx) => renderSectionHtml(sec, report, cardIdx, secIdx, catalogMode))
    .join("");
  const foldedHtml =
    foldedSections.length > 0
      ? `<details class="more-sections"><summary>展开其余 ${foldedSections.length} 组详细子场景矩阵（共 ${report.sections.length} 组）</summary><div class="more-sections-body">${foldedSections.map((sec, idx) => renderSectionHtml(sec, report, cardIdx, openSections.length + idx, catalogMode)).join("")}</div></details>`
      : "";

  const idAttr = options.anchorId ? ` id="${escapeHtml(options.anchorId)}"` : "";
  const headActions = catalogMode
    ? `<div class="card-actions">${narrative?.resultsDoc ? `<a class="btn-outline" href="${escapeHtml(narrative.resultsDoc)}">完整报告 ↗</a>` : ""}<span class="domain-pill">${escapeHtml(domain.badge)}</span></div>`
    : "";

  return `<article class="card report-item"${idAttr}><div class="card-head"><div><h3>${escapeHtml(displayTitle)}</h3><div class="meta">${escapeHtml(headerMeta)}</div></div>${headActions}</div>${narrativeHtml}${badgesHtml}${openHtml}${foldedHtml}${provenanceHtml}</article>`;
}

const BASE_STYLES = `
  :root {
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans CJK SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", Roboto, sans-serif;
    --font-mono: "JetBrains Mono", "SF Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    --navy: #0f293a;
    --navy-mid: #163b50;
    --teal: #0f6a6f;
    --teal-soft: #eaf5f5;
    --teal-border: #bddcdc;
    --bg: #f7f9fb;
    --surface: #ffffff;
    --surface-subtle: #f8fafc;
    --border: #e2e8f0;
    --border-strong: #cbd5e1;
    --ink: #142638;
    --ink-secondary: #485e72;
    --ink-muted: #6b7f93;
    --amber-bg: #fffaf0;
    --amber-border: #d97706;
    --amber-ink: #784405;
    --shadow-sm: 0 1px 2px rgba(15, 41, 58, 0.04);
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  [id] { scroll-margin-top: 24px; }
  body {
    margin: 0;
    font-family: var(--font-sans);
    font-size: 14.5px;
    line-height: 1.75;
    background: var(--bg);
    color: var(--ink);
    -webkit-font-smoothing: antialiased;
    -moz-osx-font-smoothing: grayscale;
    text-rendering: optimizeLegibility;
  }
  a { color: var(--teal); text-decoration: none; }
  a:hover { text-decoration: underline; }
  a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {
    outline: 2px solid var(--teal);
    outline-offset: 2px;
  }

  /* Formal Report Hero */
  .hero {
    background: linear-gradient(135deg, var(--navy) 0%, var(--navy-mid) 100%);
    color: #ffffff;
    padding: 36px 24px 28px;
    border-bottom: 3px solid var(--teal);
  }
  .hero-inner { max-width: 1480px; margin: 0 auto; }
  .hero-eyebrow {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.12em;
    text-transform: uppercase;
    color: #7dd3cf;
    margin-bottom: 8px;
  }
  .hero h1 {
    margin: 0 0 8px;
    font-size: 27px;
    font-weight: 700;
    letter-spacing: -0.015em;
    line-height: 1.3;
  }
  .hero .subtitle {
    color: #cbd5e1;
    font-size: 14.5px;
    margin: 0;
    max-width: 74ch;
    line-height: 1.65;
  }
  .hero-meta-bar {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 24px;
    margin-top: 20px;
    padding-top: 16px;
    border-top: 1px solid rgba(255, 255, 255, 0.14);
    font-size: 12.5px;
  }
  .hero-meta-item { display: flex; align-items: baseline; gap: 8px; }
  .hero-meta-label { color: #94a3b8; font-weight: 500; }
  .hero-meta-val {
    color: #f1f5f9;
    font-family: var(--font-mono);
    font-size: 12px;
  }

  /* Two-Column Editorial Layout */
  main { max-width: 1160px; margin: 0 auto; padding: 28px 24px 56px; }
  .page-layout {
    max-width: 1480px;
    margin: 0 auto;
    padding: 28px 24px 64px;
    display: grid;
    grid-template-columns: 268px minmax(0, 1fr);
    gap: 32px;
    align-items: start;
  }
  .page-content { min-width: 0; }
  .page-layout > main.page-content { max-width: none; margin: 0; padding: 0; }

  /* Blog-Style Left Sidebar TOC */
  .toc-sidebar {
    position: sticky;
    top: 22px;
    max-height: calc(100vh - 44px);
    overflow-y: auto;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px 14px 14px;
    box-shadow: var(--shadow-sm);
  }
  .toc-drawer { margin: 0; }
  .toc-drawer > summary {
    list-style: none;
    cursor: pointer;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 13px;
    font-weight: 700;
    letter-spacing: 0.02em;
    color: var(--navy);
    padding: 2px 6px 11px;
    margin-bottom: 8px;
    border-bottom: 1px solid var(--border);
  }
  .toc-drawer > summary::-webkit-details-marker { display: none; }
  .toc-count {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 600;
    color: var(--teal);
    background: var(--teal-soft);
    border-radius: 999px;
    padding: 1px 8px;
  }
  .toc-list { list-style: none; margin: 0; padding: 0; }
  .toc-group { margin-top: 12px; padding-top: 10px; border-top: 1px solid #edf2f7; }
  .toc-link {
    display: block;
    padding: 5px 9px;
    border-radius: 6px;
    border-left: 2.5px solid transparent;
    color: var(--ink-secondary);
    font-size: 13px;
    line-height: 1.45;
    text-decoration: none;
    transition: background 0.14s ease, color 0.14s ease, border-color 0.14s ease;
  }
  .toc-link:hover { background: #f1f5f9; color: var(--navy); text-decoration: none; }
  .toc-link.is-active {
    background: var(--teal-soft);
    color: var(--teal);
    border-left-color: var(--teal);
    font-weight: 600;
  }
  .toc-domain-link { font-weight: 600; color: var(--navy); font-size: 12.5px; }
  .toc-sublist {
    list-style: none;
    margin: 3px 0 0 8px;
    padding: 0 0 0 8px;
    border-left: 1px solid #e6edf3;
  }
  .toc-item-link {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: 4px 8px;
    font-size: 12px;
  }
  .toc-item-slug {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    color: inherit;
  }
  .toc-item-desc {
    font-size: 11.5px;
    color: var(--ink-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .toc-link.is-active .toc-item-desc { color: var(--teal); }
  .toc-footer {
    margin-top: 14px;
    padding-top: 10px;
    border-top: 1px solid #edf2f7;
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    padding-left: 6px;
    padding-right: 6px;
  }
  .toc-footer a { color: var(--ink-muted); font-weight: 500; }
  .toc-footer a:hover { color: var(--teal); }

  /* Executive KPI & Reading Guide */
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 16px;
    margin-bottom: 20px;
  }
  .kpi-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 16px 18px;
    box-shadow: var(--shadow-sm);
  }
  .kpi-label {
    font-size: 12px;
    color: var(--ink-muted);
    font-weight: 600;
    letter-spacing: 0.02em;
  }
  .kpi-value {
    font-size: 26px;
    font-weight: 700;
    color: var(--navy);
    margin: 4px 0 2px;
    line-height: 1.2;
    font-variant-numeric: tabular-nums;
  }
  .kpi-value.is-mono { font-family: var(--font-mono); font-size: 19px; padding-top: 4px; }
  .kpi-sub { font-size: 12px; color: var(--ink-muted); line-height: 1.5; }

  .guide-grid {
    display: grid;
    grid-template-columns: 1.35fr 1fr;
    gap: 16px;
    margin-bottom: 24px;
  }
  .guide-box {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 18px 22px;
    box-shadow: var(--shadow-sm);
  }
  .guide-box h2, .boundary-box h2 {
    margin: 0 0 10px;
    font-size: 15px;
    font-weight: 700;
    color: var(--navy);
  }
  .guide-box ul { margin: 0; padding-left: 18px; font-size: 13.5px; color: var(--ink-secondary); }
  .guide-box li { margin-bottom: 6px; max-width: 72ch; }
  .guide-box li:last-child { margin-bottom: 0; }
  .guide-box strong { color: var(--ink); }

  .boundary-box {
    background: var(--amber-bg);
    border: 1px solid #f2dbb0;
    border-left: 4px solid var(--amber-border);
    border-radius: 10px;
    padding: 18px 20px;
    color: var(--amber-ink);
    font-size: 13.5px;
    line-height: 1.7;
  }
  .boundary-box h2 { color: var(--amber-ink); }
  .boundary-box p { margin: 0 0 8px; }
  .boundary-box p:last-child { margin-bottom: 0; }

  /* Domain Sections & Chapter Cards */
  .domain-block { margin-top: 38px; }
  .domain-header {
    padding: 0 0 14px;
    margin-bottom: 18px;
    border-bottom: 2px solid var(--navy);
  }
  .domain-eyebrow {
    font-family: var(--font-mono);
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 0.08em;
    color: var(--teal);
    text-transform: uppercase;
    margin-bottom: 2px;
  }
  .domain-header h2 {
    margin: 0 0 6px;
    font-size: 20px;
    font-weight: 700;
    letter-spacing: -0.01em;
    color: var(--navy);
  }
  .domain-header p {
    margin: 0;
    color: var(--ink-secondary);
    font-size: 14px;
    max-width: 78ch;
  }

  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 24px 28px;
    margin-bottom: 22px;
    box-shadow: var(--shadow-sm);
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 16px;
    padding-bottom: 14px;
    margin-bottom: 16px;
    border-bottom: 1px solid #edf2f7;
  }
  .card h2 {
    margin: 0 0 4px;
    font-size: 18px;
    font-weight: 700;
    color: var(--navy);
    letter-spacing: -0.01em;
  }
  .card h3 {
    margin: 0 0 4px;
    font-size: 17.5px;
    font-weight: 700;
    color: var(--navy);
    letter-spacing: -0.01em;
  }
  .card-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
  .btn-outline {
    display: inline-block;
    padding: 4px 11px;
    border: 1px solid var(--teal-border);
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
    color: var(--teal);
    background: var(--surface);
    white-space: nowrap;
  }
  .btn-outline:hover { background: var(--teal-soft); text-decoration: none; }
  .domain-pill {
    flex-shrink: 0;
    background: var(--teal-soft);
    color: var(--teal);
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11.5px;
    font-weight: 600;
    white-space: nowrap;
  }
  .meta {
    color: var(--ink-muted);
    font-size: 12.5px;
    font-family: var(--font-mono);
    overflow-wrap: anywhere;
  }

  /* Narrative Brief & Stat Strip */
  .lab-narrative {
    background: var(--surface-subtle);
    border: 1px solid #e6edf3;
    border-left: 3.5px solid var(--teal);
    border-radius: 8px;
    padding: 14px 18px;
    margin: 0 0 18px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }
  .narrative-row { display: grid; grid-template-columns: 72px minmax(0, 1fr); gap: 10px; align-items: baseline; }
  .narrative-tag {
    font-size: 11.5px;
    font-weight: 700;
    color: var(--ink-secondary);
    background: #e8eef4;
    border-radius: 4px;
    padding: 1px 7px;
    text-align: center;
  }
  .narrative-tag.is-conclusion { background: var(--teal-soft); color: var(--teal); }
  .narrative-row p { margin: 0; font-size: 14px; line-height: 1.7; color: var(--ink); max-width: 78ch; }

  .stat-strip {
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    margin: 0 0 18px;
    padding: 0;
  }
  .stat-item {
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 7px 12px;
    min-width: 112px;
  }
  .stat-item dt {
    font-size: 11px;
    color: var(--ink-muted);
    font-family: var(--font-mono);
    margin: 0;
  }
  .stat-item dd {
    margin: 2px 0 0;
    font-size: 13.5px;
    font-weight: 600;
    color: var(--navy);
    font-family: var(--font-mono);
    font-variant-numeric: tabular-nums;
  }

  /* Legacy single-report badges */
  .badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
  .badge {
    background: #f1f5f9;
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 12px;
    color: var(--ink);
    font-family: var(--font-mono);
  }

  /* Collapsible Subsections & Provenance */
  .more-sections, .provenance-details {
    background: var(--surface-subtle);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 10px 14px;
    margin-top: 14px;
    font-size: 13px;
  }
  .provenance-details { background: #fbfcfd; color: var(--ink-secondary); }
  .more-sections > summary, .provenance-details > summary {
    cursor: pointer;
    color: var(--teal);
    font-weight: 600;
    font-size: 13px;
  }
  .provenance-details > summary { color: var(--ink-muted); font-weight: 500; font-size: 12.5px; }
  .provenance-details ul { margin: 10px 0 2px; padding-left: 18px; font-size: 12.5px; line-height: 1.65; }
  .provenance-details li { margin-bottom: 4px; }
  .more-sections-body { margin-top: 14px; }

  /* Charts & Tables */
  .sub-section { margin-top: 20px; }
  .sub-section:first-of-type { margin-top: 6px; }
  .sub-section h4 {
    margin: 0 0 10px;
    font-size: 14.5px;
    font-weight: 600;
    color: var(--navy);
    padding-left: 10px;
    border-left: 3px solid var(--border-strong);
  }
  .chart {
    background: var(--surface-subtle);
    border: 1px solid #e6edf3;
    border-radius: 8px;
    padding: 14px 16px;
    margin: 8px 0 14px;
  }
  .bar-svg { max-width: 780px; display: block; }
  .chart-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 8px;
  }
  .chart-title {
    color: var(--navy);
    font-size: 12.5px;
    font-weight: 600;
    font-family: var(--font-mono);
  }
  .chart-hint { color: var(--ink-muted); font-size: 12px; }
  .trend-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 14px; }

  .explorer-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin: 10px 0;
    font-size: 12.5px;
    color: var(--ink-muted);
  }
  .explorer-controls input, .explorer-controls select, .explorer-controls button {
    font-family: var(--font-sans);
    background: var(--surface);
    color: var(--ink);
    border: 1px solid #d1dce6;
    border-radius: 6px;
    padding: 5px 10px;
    font-size: 12.5px;
  }
  .explorer-controls input { min-width: 210px; }
  .explorer-controls button { cursor: pointer; font-weight: 600; color: var(--teal); }
  .explorer-controls button:hover { background: var(--teal-soft); }

  .table-wrap {
    width: 100%;
    overflow-x: auto;
    max-height: 460px;
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 12px;
  }
  table { width: 100%; border-collapse: collapse; font-size: 13px; background: var(--surface); }
  th, td {
    text-align: left;
    padding: 9px 12px;
    border-bottom: 1px solid #edf2f7;
    white-space: nowrap;
  }
  td.wrap-cell { white-space: normal; min-width: 260px; max-width: 460px; line-height: 1.55; }
  td.case-cell {
    font-family: var(--font-mono);
    font-size: 12.5px;
    font-weight: 600;
    color: var(--navy);
  }
  td.num {
    font-family: var(--font-mono);
    font-size: 12.5px;
    font-variant-numeric: tabular-nums;
    text-align: right;
    color: var(--ink);
  }
  td.bool-cell { font-size: 12.5px; color: var(--ink-secondary); text-align: center; }
  thead th {
    position: sticky;
    top: 0;
    background: #f1f5f9;
    color: var(--navy);
    font-size: 12px;
    font-weight: 600;
    letter-spacing: 0.015em;
    z-index: 1;
    border-bottom: 1.5px solid #cbd5e1;
  }
  tbody tr:nth-child(even) { background: #fafcfd; }
  tbody tr:hover { background: #f0f7f8; }
  .dir-arrow { color: var(--teal); font-weight: 700; }
  code {
    font-family: var(--font-mono);
    font-size: 12px;
    background: #eff4f8;
    color: var(--navy);
    padding: 1px 5px;
    border-radius: 4px;
  }

  /* Formal Report Footer */
  .report-footer {
    margin-top: 40px;
    padding-top: 20px;
    border-top: 1px solid var(--border);
    color: var(--ink-muted);
    font-size: 12.5px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 10px;
  }

  @media (max-width: 1080px) {
    .page-layout { grid-template-columns: minmax(0, 1fr); gap: 18px; }
    .toc-sidebar { position: static; max-height: none; }
  }
  @media (max-width: 900px) {
    .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .guide-grid, .trend-grid { grid-template-columns: 1fr; }
    .card { padding: 18px 18px; }
    .card-head { flex-direction: column; gap: 10px; }
    .narrative-row { grid-template-columns: 1fr; gap: 4px; }
    .narrative-tag { width: fit-content; }
  }
  @media (max-width: 520px) {
    .kpi-grid { grid-template-columns: 1fr; }
    .hero { padding: 24px 16px 20px; }
    .hero h1 { font-size: 22px; }
  }
  @media print {
    body { background: #ffffff; font-size: 12px; }
    .toc-sidebar, .explorer-controls, .btn-outline { display: none !important; }
    .page-layout { display: block; padding: 0; }
    .card, .kpi-card, .guide-box, .boundary-box { box-shadow: none; break-inside: avoid; }
    .table-wrap { max-height: none; overflow: visible; }
  }
`;

const TOC_SCROLLSPY_JS = `(() => {
  'use strict';
  const links = Array.from(document.querySelectorAll('.toc-sidebar a.toc-link[href^="#"]'));
  if (!links.length) return;
  const byId = new Map();
  for (const link of links) {
    const id = link.getAttribute('href').slice(1);
    if (id) byId.set(id, link);
  }
  const setActive = (id) => {
    const target = byId.get(id);
    if (!target) return;
    for (const link of links) link.classList.toggle('is-active', link === target);
    target.scrollIntoView({ block: 'nearest' });
  };
  for (const link of links) {
    link.addEventListener('click', () => setActive(link.getAttribute('href').slice(1)));
  }
  if ('IntersectionObserver' in window) {
    const targets = Array.from(byId.keys())
      .map((id) => document.getElementById(id))
      .filter(Boolean);
    const observer = new IntersectionObserver(
      (entries) => {
        const visible = entries
          .filter((e) => e.isIntersecting)
          .sort((a, b) => a.boundingClientRect.top - b.boundingClientRect.top);
        if (visible.length > 0 && visible[0].target.id) {
          setActive(visible[0].target.id);
        }
      },
      { rootMargin: '-10% 0px -72% 0px', threshold: 0 },
    );
    for (const el of targets) observer.observe(el);
  }
  if (location.hash.length > 1) setActive(decodeURIComponent(location.hash.slice(1)));
  else if (links[0]) setActive(links[0].getAttribute('href').slice(1));
})();`;

export function renderHtml(reports: readonly NormalizedReport[]): string {
  const cards = reports.map((r, idx) => renderReportCardHtml(r, idx)).join("");
  const reportUiJs = loadSharedReportUiJs();
  const inlineScript = reportUiJs.length > 0 ? `<script>\n${reportUiJs}\n</script>` : "";

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab Benchmark Report Viewer</title>
<style>${BASE_STYLES}</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <div class="hero-eyebrow">XLAB BENCHMARK REPORT</div>
    <h1>xlab Benchmark Report Viewer</h1>
    <p class="subtitle">Generated offline from ${reports.length} JSON report(s)</p>
  </div>
</header>
<main>
  ${cards || "<p>No reports loaded.</p>"}
</main>
${inlineScript}
</body>
</html>
`;
}

interface TrackGroup {
  readonly key: string;
  readonly lab: string;
  readonly suite: string;
  readonly runs: readonly NormalizedReport[];
  readonly latest: NormalizedReport;
  readonly domainId: string;
  readonly anchorId: string;
}

function buildTrackGroups(reports: readonly NormalizedReport[]): TrackGroup[] {
  const map = new Map<string, NormalizedReport[]>();
  for (const report of reports) {
    const suite = report.suite ?? "default";
    const key = `${report.lab}::${suite}`;
    const list = map.get(key) ?? [];
    list.push(report);
    map.set(key, list);
  }
  const result: TrackGroup[] = [];
  for (const [key, list] of [...map.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
    list.sort((a, b) => (a.generatedAt ?? a.sourceFile).localeCompare(b.generatedAt ?? b.sourceFile));
    const latest = list[list.length - 1];
    if (latest === undefined) continue;
    const domain = getDomainForLab(latest.lab);
    result.push({
      key,
      lab: latest.lab,
      suite: latest.suite ?? "default",
      runs: list,
      latest,
      domainId: domain.id,
      anchorId: `track-${slugifyId(latest.lab)}-${slugifyId(latest.suite ?? "default")}`,
    });
  }
  return result;
}

function extractHostSummary(tracks: readonly TrackGroup[]): {
  readonly cpu: string;
  readonly os: string;
  readonly fingerprint: string;
  readonly latestTimestamp: string;
} {
  let cpu = "—";
  let os = "—";
  let fingerprint = "—";
  let latestTimestamp = "—";
  for (const t of tracks) {
    const env = t.latest.env;
    if (env?.cpu && cpu === "—") cpu = env.cpu;
    if (env?.os && os === "—") os = env.os;
    if (typeof env?.["host_fingerprint"] === "string" && fingerprint === "—") {
      fingerprint = env["host_fingerprint"];
    }
    if (t.latest.generatedAt && (latestTimestamp === "—" || t.latest.generatedAt > latestTimestamp)) {
      latestTimestamp = t.latest.generatedAt;
    }
  }
  return { cpu, os, fingerprint, latestTimestamp: formatTimestamp(latestTimestamp) };
}

export function renderCatalogMarkdown(reports: readonly NormalizedReport[]): string {
  const tracks = buildTrackGroups(reports);
  const host = extractHostSummary(tracks);
  const activeDomains = [...DOMAINS, FALLBACK_DOMAIN].filter((d) =>
    tracks.some((t) => t.domainId === d.id),
  );

  const mdTocLines: string[] = [
    "## 目录",
    "",
    "- [执行环境与阅读指南](#执行环境与阅读指南)",
    "- [全局总览（按技术领域归类）](#全局总览按技术领域归类)",
    ...activeDomains.map((d) => {
      const domainTracks = tracks.filter((t) => t.domainId === d.id);
      const labSummary = domainTracks.map((t) => `\`${t.lab}\``).join(" · ");
      const ghSlug = d.title.replace(/[、，,（）()]/g, "").replace(/\s+/g, "-").toLowerCase();
      return `- [${d.title}](#${ghSlug})（${labSummary}）`;
    }),
    "",
  ];

  const lines: string[] = [
    "# xlab Cross-Lab Benchmark Catalog",
    "",
    "> 本报告由 `python3 tools/lab.py dashboard` 从各实验最新实测 `bench-report-v1` 产物聚合生成，同代码库一起维护。交互式离线报告见 [DASHBOARD.html](DASHBOARD.html)，演进路线见 [ROADMAP.md](ROADMAP.md)，变更台账见 [CHANGELOG.md](CHANGELOG.md)。",
    "",
    ...mdTocLines,
    "## 执行环境与阅读指南",
    "",
    "| 维度 | 说明 |",
    "| --- | --- |",
    `| 覆盖范围 | 聚合 **${reports.length}** 份原始快照，去重归纳为 **${tracks.length}** 条实测轨道（覆盖 **${activeDomains.length}** 个技术领域） |`,
    `| 宿主机画像 | \`${host.cpu}\` · \`${host.os}\` · 硬件指纹 \`${host.fingerprint}\` |`,
    `| 最新更新 | \`${host.latestTimestamp}\` |`,
    "| 指标方向 | 延迟、耗时、内存与探查次数类指标为 **↓ 越低越好**；吞吐、命中率与加速比为 **↑ 越高越好** |",
    "| 可比边界 | 全部实测仅代表当前单机 Xeon x86_64（无 GPU）基线；跨硬件对比须核对 `host_fingerprint`；需现代内核/GPU/macOS 的实验见 [ROADMAP.md](ROADMAP.md) Handoff A–D |",
    "",
    "## 全局总览（按技术领域归类）",
    "",
    "| 领域 | 实验 | 套件 | 快照 | 核心实测指标 | 一句话核心结论 | 提交 / 指纹 | 详报 |",
    "| --- | --- | --- | ---: | --- | --- | --- | --- |",
  ];

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    for (const track of domainTracks) {
      const narrative = getLabNarrative(track.lab);
      const primary = formatPrimarySnapshot(track.latest);
      const hostTag = formatHostTag(track.latest.env);
      const shaShort = (track.latest.env?.git_sha ?? "—").slice(0, 8);
      const docLink = narrative?.resultsDoc ? `[详报](${narrative.resultsDoc})` : "—";
      const conclusion = narrative?.takeaway ?? track.latest.title;
      lines.push(
        `| ${escapeMarkdownCell(domain.badge)} | \`${escapeMarkdownCell(track.lab)}\` | \`${escapeMarkdownCell(track.suite)}\` | ${track.runs.length} | \`${escapeMarkdownCell(primary)}\` | ${escapeMarkdownCell(conclusion)} | \`${escapeMarkdownCell(shaShort)}\` / \`${escapeMarkdownCell(hostTag)}\` | ${docLink} |`,
      );
    }
  }
  lines.push("");

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    lines.push(`## ${domain.title}`, "", domain.description, "");
    for (const track of domainTracks) {
      lines.push(renderReportBodyMarkdown(track.latest, "###", true));
    }
  }

  return lines.join("\n").trimEnd() + "\n";
}

export function renderCatalogHtml(reports: readonly NormalizedReport[]): string {
  const tracks = buildTrackGroups(reports);
  const host = extractHostSummary(tracks);
  const activeDomains = [...DOMAINS, FALLBACK_DOMAIN].filter((d) =>
    tracks.some((t) => t.domainId === d.id),
  );

  const overviewRows: string[] = [];
  const trendCharts: string[] = [];

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    for (const track of domainTracks) {
      const latest = track.latest;
      const narrative = getLabNarrative(track.lab);
      const hostTag = formatHostTag(latest.env);
      const primary = formatPrimarySnapshot(latest);
      const shaShort = (latest.env?.git_sha ?? "—").slice(0, 8);
      const titleText = narrative?.shortTitle ?? latest.title;
      const takeawayText = narrative?.takeaway ?? latest.title;
      const searchStr =
        `${domain.badge} ${track.lab} ${track.suite} ${titleText} ${takeawayText} ${primary} ${hostTag}`.toLowerCase();

      overviewRows.push(
        `<tr data-domain="${escapeHtml(domain.id)}" data-runs="${track.runs.length}" data-search="${escapeHtml(searchStr)}">` +
          `<td><span class="domain-pill">${escapeHtml(domain.badge)}</span></td>` +
          `<td class="case-cell"><a href="#${escapeHtml(track.anchorId)}">${escapeHtml(track.lab)}</a> <span class="chart-hint">${escapeHtml(track.suite)}</span></td>` +
          `<td class="wrap-cell"><strong>${escapeHtml(titleText)}</strong><br /><span class="chart-hint">${escapeHtml(takeawayText)}</span></td>` +
          `<td><code>${escapeHtml(primary)}</code></td>` +
          `<td class="num">${track.runs.length}</td>` +
          `<td><code>${escapeHtml(shaShort)}</code></td>` +
          `<td><code>${escapeHtml(hostTag)}</code></td>` +
          `</tr>`,
      );

      if (track.runs.length >= 2) {
        const firstSec = latest.sections[0];
        const metricKey =
          firstSec !== undefined
            ? selectPrimaryMetricKey(firstSec.rows, latest.metricSpecs, narrative?.focusMetric)
            : undefined;
        if (metricKey !== undefined) {
          const pts: Array<{ label: string; value: number }> = [];
          for (const item of track.runs) {
            const val = item.sections[0]?.rows[0]?.metrics[metricKey];
            if (isChartableNumber(val)) {
              const shortSha = (item.env?.git_sha ?? item.sourceFile).slice(0, 7);
              pts.push({ label: shortSha, value: val });
            }
          }
          const svg = renderTrendSvg(`${track.lab} (${track.suite}) · ${metricKey}`, pts);
          if (svg.length > 0) trendCharts.push(svg);
        }
      }
    }
  }

  const domainFilterOptions = activeDomains
    .map((d) => `<option value="${escapeHtml(d.id)}">${escapeHtml(d.badge)}</option>`)
    .join("");

  const tocGroupsHtml = activeDomains
    .map((domain) => {
      const domainTracks = tracks.filter((t) => t.domainId === domain.id);
      const itemsHtml = domainTracks
        .map((track) => {
          const narrative = getLabNarrative(track.lab);
          const desc = narrative?.shortTitle ?? track.suite;
          return `<li><a class="toc-link toc-item-link" href="#${escapeHtml(track.anchorId)}"><span class="toc-item-slug">${escapeHtml(track.lab)}</span><span class="toc-item-desc">${escapeHtml(desc)}</span></a></li>`;
        })
        .join("");
      return `<li class="toc-group"><a class="toc-link toc-domain-link" href="#domain-${escapeHtml(domain.id)}">${escapeHtml(domain.title)}</a><ul class="toc-sublist">${itemsHtml}</ul></li>`;
    })
    .join("");

  const tocSidebarHtml = `<aside class="toc-sidebar" aria-label="报告目录">
  <details class="toc-drawer" open>
    <summary><span>目录导航</span><span class="toc-count">${tracks.length} 轨道</span></summary>
    <nav aria-label="章节目录">
      <ul class="toc-list">
        <li><a class="toc-link" href="#summary">执行概览与阅读指南</a></li>
        <li><a class="toc-link" href="#overview">全局实测总览</a></li>
        ${trendCharts.length > 0 ? '<li><a class="toc-link" href="#trends">多轮运行趋势</a></li>' : ""}
        ${tocGroupsHtml}
      </ul>
    </nav>
    <div class="toc-footer">
      <a href="#top">↑ 返回顶部</a>
      <a href="ROADMAP.md">路线图</a>
    </div>
  </details>
</aside>`;

  let cardIndex = 0;
  const domainSectionsHtml = activeDomains
    .map((domain, domIdx) => {
      const domainTracks = tracks.filter((t) => t.domainId === domain.id);
      const cardsHtml = domainTracks
        .map((track) =>
          renderReportCardHtml(track.latest, cardIndex++, {
            anchorId: track.anchorId,
            runCount: track.runs.length,
            collapseAfter: 2,
            catalogMode: true,
          }),
        )
        .join("");
      const sectionCode = `SECTION ${String(domIdx + 1).padStart(2, "0")} · ${domainTracks.length} TRACKS`;
      return `<section class="domain-block" id="domain-${escapeHtml(domain.id)}"><div class="domain-header"><div class="domain-eyebrow">${escapeHtml(sectionCode)}</div><h2>${escapeHtml(domain.title)}</h2><p>${escapeHtml(domain.description)}</p></div>${cardsHtml}</section>`;
    })
    .join("");

  const trendsBlockHtml =
    trendCharts.length > 0
      ? `<article class="card" id="trends"><div class="card-head"><div><h2>多轮运行趋势</h2><div class="meta">已累积 2 次及以上基线快照的实验轨道，用于追踪跨提交的性能波动与回归趋势</div></div></div><div class="trend-grid">${trendCharts.join("")}</div></article>`
      : "";

  const reportUiJs = loadSharedReportUiJs();
  const combinedJs = [reportUiJs, TOC_SCROLLSPY_JS].filter((s) => s.length > 0).join("\n");
  const inlineScript = combinedJs.length > 0 ? `<script>\n${combinedJs}\n</script>` : "";

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab 跨实验室性能与机制基准报告</title>
<style>${BASE_STYLES}</style>
</head>
<body id="top">
<header class="hero">
  <div class="hero-inner">
    <div class="hero-eyebrow">XLAB TECHNICAL BENCHMARK REPORT · WAVE 0–2</div>
    <h1>xlab 跨实验室性能与机制基准报告</h1>
    <p class="subtitle">系统汇总单机数据结构、并发运行时、查询优化与分布式数据引擎的实测基线与机制对照，遵循统一 bench-report-v1.1 契约，支持完全离线审阅与跨提交回归追溯。</p>
    <div class="hero-meta-bar">
      <div class="hero-meta-item"><span class="hero-meta-label">处理器</span><span class="hero-meta-val">${escapeHtml(host.cpu)}</span></div>
      <div class="hero-meta-item"><span class="hero-meta-label">操作系统</span><span class="hero-meta-val">${escapeHtml(host.os)}</span></div>
      <div class="hero-meta-item"><span class="hero-meta-label">硬件指纹</span><span class="hero-meta-val">${escapeHtml(host.fingerprint)}</span></div>
      <div class="hero-meta-item"><span class="hero-meta-label">最新更新</span><span class="hero-meta-val">${escapeHtml(host.latestTimestamp)}</span></div>
    </div>
  </div>
</header>
<div class="page-layout">
${tocSidebarHtml}
<main class="page-content">
  <section id="summary" class="kpi-grid" aria-label="核心概览">
    <div class="kpi-card">
      <div class="kpi-label">实测实验轨道</div>
      <div class="kpi-value">${tracks.length}</div>
      <div class="kpi-sub">覆盖 ${activeDomains.length} 大技术域，按轨道去重展示最新快照</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">聚合报告快照</div>
      <div class="kpi-value">${reports.length}</div>
      <div class="kpi-sub">全部通过 bench-report-v1 / v1.1 契约校验</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">多轮趋势轨道</div>
      <div class="kpi-value">${trendCharts.length}</div>
      <div class="kpi-sub">已沉淀多次提交对比与趋势折线</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">宿主机硬件指纹</div>
      <div class="kpi-value is-mono">${escapeHtml(host.fingerprint)}</div>
      <div class="kpi-sub">同指纹结果可直接对比，跨机自动告警</div>
    </div>
  </section>

  <section class="guide-grid">
    <div class="guide-box">
      <h2>阅读指南</h2>
      <ul>
        <li><strong>目录定位</strong>：左侧吸顶目录按四大技术领域组织，点击即可平滑跳转至具体实验并自动展开折叠区，随滚动高亮当前章节。</li>
        <li><strong>指标口径</strong>：表头与图表右上角均标明优化方向（<code>↓ 越低越好</code> 对应延迟、内存与探查次数；<code>↑ 越高越好</code> 对应吞吐、命中率与加速比），条形图以深青绿色标注组内最优变体。</li>
        <li><strong>分层展开</strong>：包含多组工作负载的大矩阵默认展示前 2 组核心场景，其余子表与技术审计元数据收纳于底部折叠面板，保持正文清爽且信息完整。</li>
      </ul>
    </div>
    <div class="boundary-box">
      <h2>适用边界与跨机交接</h2>
      <p><strong>硬件范围</strong>：本报告全部数值采自当前无 GPU 的单机 Xeon x86_64 宿主机（Linux 4.19 / glibc 2.17 / GCC 9.2.1），适用于同机纵向迭代对比与机制分析，不作为跨机型绝对榜单。</p>
      <p><strong>跨环境任务</strong>：依赖现代 Linux 6.12+（<code>ebpf</code>、<code>async-io</code>、<code>reactor</code>）、GCC ≥ 10（<code>slatedb-oss</code>）、CUDA GPU（<code>gpu-kernel</code>、<code>llama-cpp</code>、<code>llm-system</code>）或 Apple Silicon（<code>mac-lens</code> 原生 GPU、<code>blender-labs</code>）的实测交由 <code>labs/ROADMAP.md</code> 中的 Handoff A–D 完成。</p>
    </div>
  </section>

  <article class="card" id="overview" data-report-explorer>
    <div class="card-head">
      <div>
        <h2>全局实测总览</h2>
        <div class="meta">支持按关键词检索、按领域筛选与按快照次数排序；点击实验名称直达对应章节</div>
      </div>
    </div>
    <div class="explorer-controls">
      <input type="search" data-report-search placeholder="检索实验、指标或核心结论..." aria-label="检索总览" />
      <select data-report-filter="domain" aria-label="按技术领域筛选">
        <option value="all">全部技术领域（${activeDomains.length}）</option>
        ${domainFilterOptions}
      </select>
      <select data-report-sort aria-label="排序方式">
        <option value="">默认按领域顺序</option>
        <option value="runs:desc">快照次数 ↓ 降序</option>
        <option value="runs:asc">快照次数 ↑ 升序</option>
      </select>
      <button type="button" data-report-reset>重置筛选</button>
      <span class="count" data-report-count>显示 ${tracks.length} / ${tracks.length} 条</span>
    </div>
    <div class="table-wrap">
      <table data-report-table>
        <thead>
          <tr>
            <th>技术领域</th>
            <th>实验 / 套件</th>
            <th>主题与核心结论</th>
            <th>代表性指标</th>
            <th>快照</th>
            <th>提交</th>
            <th>指纹</th>
          </tr>
        </thead>
        <tbody>${overviewRows.join("") || '<tr><td colspan="7">暂未发现可聚合的 bench-report JSON 报告。</td></tr>'}</tbody>
      </table>
    </div>
  </article>

  ${trendsBlockHtml}
  ${domainSectionsHtml}

  <footer class="report-footer">
    <div>由 <code>python3 tools/lab.py dashboard</code> 离线生成 · 遵循 <code>bench-report-v1.1</code> 契约</div>
    <div><a href="DASHBOARD.md">Markdown 版本</a> · <a href="ROADMAP.md">迭代路线图</a> · <a href="CHANGELOG.md">变更台账</a></div>
  </footer>
</main>
</div>
${inlineScript}
</body>
</html>
`;
}
