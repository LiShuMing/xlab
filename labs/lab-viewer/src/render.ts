/**
 * Pure Markdown and self-contained HTML renderers for normalized xlab benchmark reports
 * and multi-lab longitudinal catalogs.
 *
 * Visual baseline: deep-blue header (#112f41), teal accent (#11666b), light slate surface
 * (#f3f6fa), crisp white cards, amber comparability callout, responsive tabular tables,
 * and zero external dependencies. All dynamic text is escaped prior to interpolation.
 */

import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import {
  DOMAINS,
  FALLBACK_DOMAIN,
  describeDirection,
  formatPrimarySnapshot,
  getDomainForLab,
  getLabNarrative,
  selectPrimaryMetricKey,
} from "./catalog_meta.ts";
import type { BenchMetricSpec, MetricRow, NormalizedReport } from "./loader.ts";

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

function renderReportBodyMarkdown(report: NormalizedReport, headingLevel: "##" | "###" = "##"): string {
  const subLevel = headingLevel === "##" ? "###" : "####";
  const lines: string[] = [];
  const narrative = getLabNarrative(report.lab);
  lines.push(`${headingLevel} ${report.title}`);
  const metaParts = [`\`${report.sourceFile}\` (\`${report.lab}\`)`];
  if (report.suite !== undefined) metaParts.push(`suite=\`${report.suite}\``);
  if (report.generatedAt !== undefined) metaParts.push(`generated_at=\`${report.generatedAt}\``);
  if (narrative?.resultsDoc !== undefined) {
    metaParts.push(`详报：[${narrative.resultsDoc}](${narrative.resultsDoc})`);
  }
  lines.push(`- Source: ${metaParts.join(" · ")}`);
  if (narrative !== undefined) {
    lines.push(`- **测试内容**：${narrative.what}`);
    lines.push(`- **核心结论**：${narrative.takeaway}`);
  }
  const summaryPairs = Object.entries(report.summary)
    .map(([k, v]) => `\`${k}=${String(v)}\``)
    .join(" | ");
  if (summaryPairs.length > 0) {
    lines.push(`- Summary: ${summaryPairs}`);
  }
  if (report.notes !== undefined && report.notes.length > 0) {
    lines.push(`- Notes: ${report.notes.map((n) => escapeMarkdownCell(n)).join("; ")}`);
  }
  if (report.artifacts !== undefined && report.artifacts.length > 0) {
    const arts = report.artifacts.map((a) => `\`${a.kind}:${a.path}\``).join(", ");
    lines.push(`- Artifacts: ${arts}`);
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
        return val === undefined ? "-" : escapeMarkdownCell(String(val));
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
    lines.push(renderReportBodyMarkdown(report, "##"));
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
  const labelW = Math.min(260, Math.max(150, longestLabel * 7 + 16));
  const barMaxW = 320;
  const viewW = labelW + barMaxW + 100;
  const rowH = 28;
  const height = points.length * rowH + 16;
  const maxChars = Math.floor((labelW - 12) / 7);
  const dir = describeDirection(metricKey, metricSpecs);
  const hintBits = [dir.unit, dir.arrow ? `${dir.arrow} ${dir.label}` : ""].filter(Boolean);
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
      const fill = isBest ? "#11666b" : "#3b82a6";
      return [
        `<text x="0" y="${y + 15}" fill="#334e68" font-size="12" font-family="ui-monospace,SFMono-Regular,Menlo,monospace">${escapeHtml(shownLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 3}" width="${w}" height="16" rx="4" fill="${fill}" />`,
        `<text x="${labelW + w + 8}" y="${y + 15}" fill="#172c40" font-size="12" font-weight="${isBest ? "600" : "400"}" font-family="ui-monospace,SFMono-Regular,Menlo,monospace">${p.val}</text>`,
      ].join("");
    })
    .join("");

  return `<div class="chart"><div class="chart-head"><div class="chart-title">${escapeHtml(metricKey)}</div>${hintHtml}</div><svg width="100%" viewBox="0 0 ${viewW} ${height}" role="img" aria-label="${escapeHtml(metricKey)} bar chart">${bars}</svg></div>`;
}

function renderTrendSvg(
  title: string,
  points: ReadonlyArray<{ readonly label: string; readonly value: number }>,
): string {
  if (points.length < 2) return "";
  const width = 560;
  const height = 136;
  const padL = 56;
  const padR = 24;
  const padT = 18;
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
        `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4" fill="#11666b" stroke="#ffffff" stroke-width="1.5" />` +
        `<text x="${c.x.toFixed(1)}" y="${(c.y - 7).toFixed(1)}" text-anchor="middle" fill="#172c40" font-size="10" font-family="ui-monospace,monospace">${c.value}</text>` +
        `<text x="${c.x.toFixed(1)}" y="${height - 8}" text-anchor="middle" fill="#5e7081" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(c.label)}</text>`,
    )
    .join("");

  return `<div class="chart trend-card"><div class="chart-head"><div class="chart-title">Trend: ${escapeHtml(title)}</div><span class="chart-hint">${points.length} runs</span></div><svg width="100%" viewBox="0 0 ${width} ${height}" role="img" aria-label="Trend ${escapeHtml(title)}"><line x1="${padL}" y1="${padT}" x2="${width - padR}" y2="${padT}" stroke="#e2e8f0" stroke-dasharray="3,3" /><line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" stroke="#e2e8f0" /><text x="4" y="${padT + 4}" fill="#5e7081" font-size="10" font-family="ui-monospace,monospace">${maxVal.toFixed(2)}</text><text x="4" y="${padT + plotH}" fill="#5e7081" font-size="10" font-family="ui-monospace,monospace">${minVal.toFixed(2)}</text><polyline fill="none" stroke="#11666b" stroke-width="2.2" points="${polyline}" />${dots}</svg></div>`;
}

function renderSectionHtml(
  sec: { readonly heading: string; readonly rows: readonly MetricRow[] },
  report: NormalizedReport,
  cardIdx: number,
  secIdx: number,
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
    `<th>Case</th>`,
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
          const isNum = typeof val === "number";
          return `<td${isNum ? ' class="num"' : ""}>${escapeHtml(String(val ?? "-"))}</td>`;
        }),
      ].join("");
      const searchStr = `${r.label} ${Object.values(r.metrics).join(" ")}`.toLowerCase();
      return `<tr data-search="${escapeHtml(searchStr)}"${dataAttrs}>${cells}</tr>`;
    })
    .join("");

  const tableId = `tbl-${cardIdx}-${secIdx}`;
  const showControls = sec.rows.length >= 4;
  const controlsHtml = showControls
    ? `<div class="explorer-controls"><input type="search" data-report-search placeholder="筛选行..." aria-label="Filter rows" />${sortOptions ? `<select data-report-sort aria-label="Sort rows"><option value="">默认顺序</option>${sortOptions}</select>` : ""}<button type="button" data-report-reset>重置</button><span class="count" data-report-count>显示 ${sec.rows.length} / ${sec.rows.length} 条</span></div>`
    : "";

  return `<section class="sub-section" data-report-explorer><h4>${escapeHtml(sec.heading)}</h4>${chart}${controlsHtml}<div class="table-wrap"><table id="${tableId}" data-report-table><thead><tr>${headCells}</tr></thead><tbody>${bodyRows}</tbody></table></div></section>`;
}

interface CardOptions {
  readonly anchorId?: string;
  readonly runCount?: number;
  readonly collapseAfter?: number;
  readonly showNarrative?: boolean;
}

function renderReportCardHtml(
  report: NormalizedReport,
  cardIdx: number,
  options: CardOptions = {},
): string {
  const narrative = options.showNarrative ? getLabNarrative(report.lab) : undefined;
  const domain = getDomainForLab(report.lab);
  const skipSummaryKeys = options.showNarrative ? new Set(["os", "cpu"]) : new Set<string>();
  const badges = Object.entries(report.summary)
    .filter(([k]) => !skipSummaryKeys.has(k))
    .map(
      ([k, v]) =>
        `<span class="badge"><strong>${escapeHtml(k)}:</strong> ${escapeHtml(String(v))}</span>`,
    )
    .join("");

  const metaBits = [report.sourceFile, report.lab];
  if (report.suite !== undefined) metaBits.push(`suite=${report.suite}`);
  if (options.runCount !== undefined) metaBits.push(`runs=${options.runCount}`);
  if (report.generatedAt !== undefined) metaBits.push(report.generatedAt);
  if (report.run?.run_id !== undefined) metaBits.push(`run=${report.run.run_id}`);

  const narrativeHtml =
    narrative !== undefined
      ? `<div class="lab-narrative"><p><strong>测试内容：</strong>${escapeHtml(narrative.what)}</p><p><strong>核心结论：</strong>${escapeHtml(narrative.takeaway)}${narrative.resultsDoc ? ` <a class="doc-link" href="${escapeHtml(narrative.resultsDoc)}">查看详细报告 (${escapeHtml(narrative.resultsDoc)}) →</a>` : ""}</p></div>`
      : "";

  const notesHtml =
    report.notes !== undefined && report.notes.length > 0
      ? `<details class="meta-details"><summary>实验口径与说明 (${report.notes.length})</summary><ul>${report.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul></details>`
      : "";

  const artifactsHtml =
    report.artifacts !== undefined && report.artifacts.length > 0
      ? `<details class="meta-details"><summary>关联证据产物 (${report.artifacts.length})</summary><ul>${report.artifacts.map((a) => `<li><code>${escapeHtml(a.kind)}</code>: <code>${escapeHtml(a.path)}</code>${a.sha256 !== undefined ? ` (sha256: <code>${escapeHtml(a.sha256.slice(0, 12))}</code>)` : ""}</li>`).join("")}</ul></details>`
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
    .map((sec, secIdx) => renderSectionHtml(sec, report, cardIdx, secIdx))
    .join("");
  const foldedHtml =
    foldedSections.length > 0
      ? `<details class="more-sections"><summary>展开其余 ${foldedSections.length} 个详细子场景矩阵（共 ${report.sections.length} 组，点击查看全部图表与数据）</summary><div class="more-sections-body">${foldedSections.map((sec, idx) => renderSectionHtml(sec, report, cardIdx, openSections.length + idx)).join("")}</div></details>`
      : "";

  const idAttr = options.anchorId ? ` id="${escapeHtml(options.anchorId)}"` : "";
  const domainPill = options.showNarrative
    ? `<span class="domain-pill">${escapeHtml(domain.badge)}</span>`
    : "";

  return `<article class="card report-item"${idAttr}><div class="card-head"><div><h2>${escapeHtml(report.title)}</h2><div class="meta">${escapeHtml(metaBits.join(" · "))}</div></div>${domainPill}</div>${narrativeHtml}<div class="badges">${badges}</div>${notesHtml}${artifactsHtml}${openHtml}${foldedHtml}</article>`;
}

const BASE_STYLES = `
  :root {
    --navy: #112f41;
    --navy-soft: #1b435a;
    --teal: #11666b;
    --teal-soft: #e6f4f4;
    --bg: #f3f6fa;
    --surface: #ffffff;
    --border: #d7e1ea;
    --text: #172c40;
    --muted: #5e7081;
    --amber-bg: #fff8eb;
    --amber-border: #d97706;
    --amber-text: #7c4a03;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", Roboto, sans-serif;
    font-size: 14px;
    line-height: 1.65;
    background: var(--bg);
    color: var(--text);
  }
  a { color: var(--teal); text-decoration: none; }
  a:hover { text-decoration: underline; }
  a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {
    outline: 2px solid var(--teal);
    outline-offset: 2px;
  }
  .hero {
    background: var(--navy);
    color: #ffffff;
    padding: 28px 20px 24px;
    border-bottom: 4px solid var(--teal);
  }
  .hero-inner { max-width: 1480px; margin: 0 auto; }
  .hero h1 { margin: 0 0 8px; font-size: 24px; font-weight: 700; letter-spacing: 0.2px; }
  .hero .subtitle { color: #cbd5e1; font-size: 13.5px; margin: 0; }
  .hero-pills { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  .hero-pill {
    background: var(--navy-soft);
    color: #e2e8f0;
    border: 1px solid rgba(255, 255, 255, 0.16);
    border-radius: 999px;
    padding: 3px 11px;
    font-size: 12px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  main { max-width: 1480px; margin: 0 auto; padding: 22px 20px 48px; }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 18px;
  }
  .kpi-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-top: 3px solid var(--teal);
    border-radius: 10px;
    padding: 14px 16px;
  }
  .kpi-label { font-size: 12px; color: var(--muted); font-weight: 600; }
  .kpi-value {
    font-size: 24px;
    font-weight: 700;
    color: var(--navy);
    margin: 4px 0 2px;
    font-variant-numeric: tabular-nums;
  }
  .kpi-sub { font-size: 12px; color: var(--muted); }
  .guide-grid {
    display: grid;
    grid-template-columns: 1.4fr 1fr;
    gap: 14px;
    margin-bottom: 18px;
  }
  .guide-box {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 18px;
  }
  .guide-box h3 { margin: 0 0 8px; font-size: 15px; color: var(--navy); }
  .guide-box ul { margin: 0; padding-left: 18px; font-size: 13px; color: var(--text); }
  .guide-box li { margin-bottom: 4px; }
  .boundary-box {
    background: var(--amber-bg);
    border: 1px solid #f2d29b;
    border-left: 4px solid var(--amber-border);
    border-radius: 10px;
    padding: 14px 18px;
    color: var(--amber-text);
    font-size: 13px;
  }
  .boundary-box h3 { margin: 0 0 6px; font-size: 14.5px; color: var(--amber-text); }
  .boundary-box p { margin: 0 0 6px; }
  .boundary-box p:last-child { margin-bottom: 0; }
  .domain-nav {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    margin: 0 0 20px;
    padding: 10px 14px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    align-items: center;
  }
  .domain-nav-label { font-size: 12px; font-weight: 600; color: var(--muted); margin-right: 4px; }
  .nav-pill {
    display: inline-block;
    padding: 4px 11px;
    border-radius: 999px;
    background: var(--teal-soft);
    color: var(--teal);
    font-size: 12.5px;
    font-weight: 600;
  }
  .nav-pill:hover { background: var(--teal); color: #ffffff; text-decoration: none; }
  .domain-block { margin-top: 28px; }
  .domain-header {
    background: var(--surface);
    border: 1px solid var(--border);
    border-left: 5px solid var(--navy);
    border-radius: 10px;
    padding: 14px 18px;
    margin-bottom: 16px;
  }
  .domain-header h2 { margin: 0 0 4px; font-size: 18px; color: var(--navy); }
  .domain-header p { margin: 0; color: var(--muted); font-size: 13.5px; }
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 18px 20px;
    margin-bottom: 18px;
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
    margin-bottom: 8px;
  }
  .card h2 { margin: 0 0 4px; font-size: 17px; color: var(--navy); }
  .domain-pill {
    flex-shrink: 0;
    background: var(--teal-soft);
    color: var(--teal);
    border-radius: 999px;
    padding: 2px 10px;
    font-size: 12px;
    font-weight: 600;
  }
  .meta {
    color: var(--muted);
    font-size: 12.5px;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    overflow-wrap: anywhere;
  }
  .lab-narrative {
    background: #f8fbfd;
    border: 1px solid #dbe7ef;
    border-left: 3px solid var(--teal);
    border-radius: 8px;
    padding: 10px 14px;
    margin: 10px 0 12px;
    font-size: 13.5px;
  }
  .lab-narrative p { margin: 0 0 4px; }
  .lab-narrative p:last-child { margin-bottom: 0; }
  .doc-link { font-weight: 600; white-space: nowrap; }
  .badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
  .badge {
    background: #f1f5f9;
    border: 1px solid #d7e1ea;
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 12px;
    color: var(--text);
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  .meta-details, .more-sections {
    background: #f8fafc;
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 8px 12px;
    margin: 10px 0;
    font-size: 13px;
  }
  .meta-details summary, .more-sections summary {
    cursor: pointer;
    color: var(--teal);
    font-weight: 600;
  }
  .more-sections-body { margin-top: 12px; }
  .sub-section { margin-top: 14px; }
  .sub-section h4 { margin: 0 0 8px; font-size: 14.5px; color: var(--navy); }
  .chart {
    background: #f8fbfd;
    border: 1px solid #e2eaf1;
    border-radius: 8px;
    padding: 12px 14px;
    margin: 8px 0 12px;
  }
  .chart-head { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; margin-bottom: 6px; }
  .chart-title { color: var(--navy); font-size: 12.5px; font-weight: 600; font-family: ui-monospace, monospace; }
  .chart-hint { color: var(--muted); font-size: 11.5px; }
  .trend-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; margin-top: 12px; }
  .explorer-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin: 8px 0;
    font-size: 12.5px;
    color: var(--muted);
  }
  .explorer-controls input, .explorer-controls select, .explorer-controls button {
    background: var(--surface);
    color: var(--text);
    border: 1px solid #c5d3e0;
    border-radius: 6px;
    padding: 5px 9px;
    font-size: 12.5px;
  }
  .explorer-controls button { cursor: pointer; font-weight: 600; color: var(--teal); }
  .explorer-controls button:hover { background: var(--teal-soft); }
  .table-wrap {
    width: 100%;
    overflow-x: auto;
    max-height: 440px;
    border: 1px solid var(--border);
    border-radius: 8px;
    margin-bottom: 12px;
  }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; background: var(--surface); }
  th, td {
    text-align: left;
    padding: 7px 10px;
    border-bottom: 1px solid #e6edf3;
    white-space: nowrap;
  }
  td.wrap-cell { white-space: normal; min-width: 240px; max-width: 440px; }
  td.case-cell { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 600; color: var(--navy); }
  td.num { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-variant-numeric: tabular-nums; text-align: right; }
  thead th {
    position: sticky;
    top: 0;
    background: #eef4f8;
    color: var(--navy);
    font-weight: 600;
    z-index: 1;
    border-bottom: 2px solid #cbd7e2;
  }
  tbody tr:hover { background: #f6fafc; }
  .dir-arrow { color: var(--teal); font-weight: 700; }
  code {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-size: 12px;
    background: #eef3f7;
    padding: 1px 5px;
    border-radius: 4px;
  }
  html { scroll-behavior: smooth; }
  [id] { scroll-margin-top: 20px; }
  .page-layout {
    max-width: 1520px;
    margin: 0 auto;
    padding: 22px 20px 48px;
    display: grid;
    grid-template-columns: 276px minmax(0, 1fr);
    gap: 24px;
    align-items: start;
  }
  .page-content { min-width: 0; }
  .page-layout > main.page-content { max-width: none; margin: 0; padding: 0; }
  .toc-sidebar {
    position: sticky;
    top: 18px;
    max-height: calc(100vh - 36px);
    overflow-y: auto;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 12px 16px;
  }
  .toc-drawer { margin: 0; }
  .toc-drawer > summary {
    list-style: none;
    cursor: pointer;
    display: flex;
    justify-content: space-between;
    align-items: center;
    font-size: 13.5px;
    font-weight: 700;
    color: var(--navy);
    padding: 2px 6px 10px;
    margin-bottom: 8px;
    border-bottom: 1px solid var(--border);
  }
  .toc-drawer > summary::-webkit-details-marker { display: none; }
  .toc-count {
    font-size: 11px;
    font-weight: 600;
    color: var(--teal);
    background: var(--teal-soft);
    border-radius: 999px;
    padding: 1px 8px;
  }
  .toc-list { list-style: none; margin: 0; padding: 0; }
  .toc-group { margin-top: 10px; padding-top: 8px; border-top: 1px dashed #e2eaf1; }
  .toc-link {
    display: block;
    padding: 5px 8px;
    border-radius: 6px;
    border-left: 3px solid transparent;
    color: var(--text);
    font-size: 12.5px;
    line-height: 1.4;
    text-decoration: none;
    transition: background 0.12s ease, color 0.12s ease;
  }
  .toc-link:hover { background: #f1f6f9; color: var(--teal); text-decoration: none; }
  .toc-link.is-active {
    background: var(--teal-soft);
    color: var(--teal);
    border-left-color: var(--teal);
    font-weight: 600;
  }
  .toc-domain-link { font-weight: 700; color: var(--navy); font-size: 12.5px; }
  .toc-sublist { list-style: none; margin: 2px 0 0; padding: 0 0 0 8px; }
  .toc-item-link {
    display: flex;
    flex-direction: column;
    gap: 1px;
    padding: 4px 8px;
    font-size: 12px;
  }
  .toc-item-slug {
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    font-weight: 600;
    color: inherit;
  }
  .toc-item-desc {
    font-size: 11px;
    color: var(--muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .toc-link.is-active .toc-item-desc { color: var(--teal); }
  @media (max-width: 1040px) {
    .page-layout { grid-template-columns: minmax(0, 1fr); gap: 16px; }
    .toc-sidebar { position: static; max-height: none; }
  }
  @media (max-width: 900px) {
    .kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .guide-grid, .trend-grid { grid-template-columns: 1fr; }
    .card-head { flex-direction: column; }
  }
  @media (max-width: 520px) {
    .kpi-grid { grid-template-columns: 1fr; }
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
      { rootMargin: '-12% 0px -70% 0px', threshold: 0 },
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
  let cpu = "-";
  let os = "-";
  let fingerprint = "-";
  let latestTimestamp = "-";
  for (const t of tracks) {
    const env = t.latest.env;
    if (env?.cpu && cpu === "-") cpu = env.cpu;
    if (env?.os && os === "-") os = env.os;
    if (typeof env?.["host_fingerprint"] === "string" && fingerprint === "-") {
      fingerprint = env["host_fingerprint"];
    }
    if (t.latest.generatedAt && (latestTimestamp === "-" || t.latest.generatedAt > latestTimestamp)) {
      latestTimestamp = t.latest.generatedAt;
    }
  }
  return { cpu, os, fingerprint, latestTimestamp };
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
    "> 本报告由 `python3 tools/lab.py dashboard` 从各实验最新实测 `bench-report-v1` 产物聚合生成，同代码库一起维护（交互式可视化版本见 [DASHBOARD.html](DASHBOARD.html)，演进路线见 [ROADMAP.md](ROADMAP.md)，变更台账见 [CHANGELOG.md](CHANGELOG.md)）。",
    "",
    ...mdTocLines,
    "## 执行环境与阅读指南",
    "",
    `- **覆盖范围**：共聚合 **${reports.length}** 份原始快照，去重归纳为 **${tracks.length}** 条实测轨道（分布于 **${activeDomains.length}** 个技术领域）。`,
    `- **宿主机画像**：\`${host.cpu}\` · \`${host.os}\` · 硬件指纹 \`${host.fingerprint}\` · 最新记录时间 \`${host.latestTimestamp}\`。`,
    "- **指标方向约定**：延迟/耗时/内存/探查次数类指标为 **↓ 越低越好**；吞吐（`Mops/s`、`kops/s`、`rows/s`、`GiB/s`）、命中率（`hit_rate_pct`）与加速比为 **↑ 越高越好**。",
    "- **可比边界**：本报告全部实测数据仅代表当前单机 Xeon x86_64（无 GPU）环境基线；跨硬件对比须核对 `host_fingerprint`；涉及现代 Linux 内核、CUDA GPU、Apple Silicon 或 `norma`/`sklearn` 完整环境的实验交由 [ROADMAP.md](ROADMAP.md) 中的 Handoff A–D 推进。",
    "",
    "## 全局总览（按技术领域归类）",
    "",
    "| 领域 | Lab | 套件 | 次数 | 核心实测指标 | 一句话核心结论 | Git SHA / 指纹 | 详报 |",
    "| --- | --- | --- | ---: | --- | --- | --- | --- |",
  ];

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    for (const track of domainTracks) {
      const narrative = getLabNarrative(track.lab);
      const primary = formatPrimarySnapshot(track.latest);
      const fp =
        typeof track.latest.env?.["host_fingerprint"] === "string"
          ? track.latest.env["host_fingerprint"]
          : track.latest.env?.cpu ?? "-";
      const shaShort = (track.latest.env?.git_sha ?? "-").slice(0, 8);
      const docLink = narrative?.resultsDoc ? `[RESULTS](${narrative.resultsDoc})` : "-";
      const conclusion = narrative?.takeaway ?? track.latest.title;
      lines.push(
        `| ${escapeMarkdownCell(domain.badge)} | \`${escapeMarkdownCell(track.lab)}\` | \`${escapeMarkdownCell(track.suite)}\` | ${track.runs.length} | \`${escapeMarkdownCell(primary)}\` | ${escapeMarkdownCell(conclusion)} | \`${escapeMarkdownCell(shaShort)}\` / \`${escapeMarkdownCell(fp)}\` | ${docLink} |`,
      );
    }
  }
  lines.push("");

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    lines.push(`## ${domain.title}`, "", domain.description, "");
    for (const track of domainTracks) {
      lines.push(renderReportBodyMarkdown(track.latest, "###"));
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
      const fp =
        typeof latest.env?.["host_fingerprint"] === "string"
          ? latest.env["host_fingerprint"]
          : latest.env?.cpu ?? "-";
      const primary = formatPrimarySnapshot(latest);
      const shaShort = (latest.env?.git_sha ?? "-").slice(0, 10);
      const titleText = narrative?.shortTitle ?? latest.title;
      const takeawayText = narrative?.takeaway ?? latest.title;
      const searchStr =
        `${domain.badge} ${track.lab} ${track.suite} ${titleText} ${takeawayText} ${primary} ${fp}`.toLowerCase();

      overviewRows.push(
        `<tr data-domain="${escapeHtml(domain.id)}" data-runs="${track.runs.length}" data-search="${escapeHtml(searchStr)}">` +
          `<td><span class="domain-pill">${escapeHtml(domain.badge)}</span></td>` +
          `<td class="case-cell"><a href="#${escapeHtml(track.anchorId)}">${escapeHtml(track.lab)}</a> <span class="chart-hint">(${escapeHtml(track.suite)})</span></td>` +
          `<td class="wrap-cell"><strong>${escapeHtml(titleText)}</strong><br /><span class="chart-hint">${escapeHtml(takeawayText)}</span></td>` +
          `<td><code>${escapeHtml(primary)}</code></td>` +
          `<td class="num">${track.runs.length}</td>` +
          `<td><code>${escapeHtml(shaShort)}</code></td>` +
          `<td><code>${escapeHtml(fp)}</code></td>` +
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

  const tocSidebarHtml = `<aside class="toc-sidebar" aria-label="目录导航">
  <details class="toc-drawer" open>
    <summary><span>目录导航</span><span class="toc-count">${tracks.length} 轨道</span></summary>
    <nav aria-label="博客目录">
      <ul class="toc-list">
        <li><a class="toc-link" href="#summary">执行概览与阅读指南</a></li>
        <li><a class="toc-link" href="#overview">全局实测总览表</a></li>
        ${trendCharts.length > 0 ? '<li><a class="toc-link" href="#trends">多轮运行趋势</a></li>' : ""}
        ${tocGroupsHtml}
      </ul>
    </nav>
  </details>
</aside>`;

  let cardIndex = 0;
  const domainSectionsHtml = activeDomains
    .map((domain) => {
      const domainTracks = tracks.filter((t) => t.domainId === domain.id);
      const cardsHtml = domainTracks
        .map((track) =>
          renderReportCardHtml(track.latest, cardIndex++, {
            anchorId: track.anchorId,
            runCount: track.runs.length,
            collapseAfter: 2,
            showNarrative: true,
          }),
        )
        .join("");
      return `<section class="domain-block" id="domain-${escapeHtml(domain.id)}"><div class="domain-header"><h2>${escapeHtml(domain.title)}</h2><p>${escapeHtml(domain.description)}</p></div>${cardsHtml}</section>`;
    })
    .join("");

  const trendsBlockHtml =
    trendCharts.length > 0
      ? `<article class="card" id="trends"><h2>多轮运行趋势（Multi-Run Trends）</h2><p class="meta">以下轨道已累积 2 次及以上本地基线快照，便于观察跨 commit 的回归或波动趋势。</p><div class="trend-grid">${trendCharts.join("")}</div></article>`
      : "";

  const reportUiJs = loadSharedReportUiJs();
  const combinedJs = [reportUiJs, TOC_SCROLLSPY_JS].filter((s) => s.length > 0).join("\n");
  const inlineScript = combinedJs.length > 0 ? `<script>\n${combinedJs}\n</script>` : "";

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab 跨 Lab 性能与机制基准总报告</title>
<style>${BASE_STYLES}</style>
</head>
<body>
<header class="hero">
  <div class="hero-inner">
    <h1>xlab 跨 Lab 性能与机制基准总报告</h1>
    <p class="subtitle">先看结论与边界，再按左侧目录定位领域与实验，最后展开详细图表与原始指标表（100% 离线自包含，同代码库一起维护）</p>
    <div class="hero-pills">
      <span class="hero-pill">CPU: ${escapeHtml(host.cpu)}</span>
      <span class="hero-pill">OS: ${escapeHtml(host.os)}</span>
      <span class="hero-pill">Fingerprint: ${escapeHtml(host.fingerprint)}</span>
      <span class="hero-pill">Updated: ${escapeHtml(host.latestTimestamp)}</span>
    </div>
  </div>
</header>
<div class="page-layout">
${tocSidebarHtml}
<main class="page-content">
  <section id="summary" class="kpi-grid" aria-label="Key Metrics">
    <div class="kpi-card">
      <div class="kpi-label">实测实验轨道</div>
      <div class="kpi-value">${tracks.length}</div>
      <div class="kpi-sub">覆盖 ${activeDomains.length} 大技术领域（已去重展示最新快照）</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">聚合报告快照</div>
      <div class="kpi-value">${reports.length}</div>
      <div class="kpi-sub">全部遵循 bench-report-v1 / v1.1 统一契约</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">多轮趋势轨道</div>
      <div class="kpi-value">${trendCharts.length}</div>
      <div class="kpi-sub">支持跨 commit 回归 diff 与趋势折线追踪</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">宿主机硬件指纹</div>
      <div class="kpi-value" style="font-size:18px;font-family:ui-monospace,monospace;">${escapeHtml(host.fingerprint)}</div>
      <div class="kpi-sub">同指纹结果可直接横比；跨机对比触发 WARN</div>
    </div>
  </section>

  <section class="guide-grid">
    <div class="guide-box">
      <h3>怎么读这份报告（Reading Guide）</h3>
      <ul>
        <li><strong>左侧目录快速跳转</strong>：桌面端左侧目录始终吸顶并随滚动高亮当前章节；点击任意技术域或 Lab 即可直达并自动展开详情（窄屏下可折叠目录抽屉）。</li>
        <li><strong>指标方向与高亮</strong>：表头与图表右上角均标明方向（<code>↓ 越低越好</code> 如延迟/内存/探查次数；<code>↑ 越高越好</code> 如吞吐/命中率/加速比），条形图中深青绿色条表示该组最优变体。</li>
        <li><strong>分层证据防刷屏</strong>：多负载大矩阵（如 <code>cache</code>、<code>hashmap</code>、<code>counting</code>）默认展示前 2 个核心场景，其余子表折叠在卡片底部，点击即可展开并支持关键词筛选与按列排序。</li>
      </ul>
    </div>
    <div class="boundary-box">
      <h3>可比边界与跨机交接说明</h3>
      <p><strong>单机画像边界</strong>：本页全部数值均采自当前无 GPU 的 Xeon x86_64 宿主机（Linux 4.19 / glibc 2.17 / GCC 9.2.1），用于同机迭代对照与机制量化，不可与不同 CPU/GPU 机器直接比绝对值。</p>
      <p><strong>未在本机实测项</strong>：依赖现代 Linux 6.12+（<code>ebpf</code>/<code>async-io</code>/<code>reactor</code>）、GCC ≥ 10（<code>slatedb-oss</code>）、CUDA GPU（<code>gpu-kernel</code>/<code>llama-cpp</code>/<code>llm-system</code>）及 Apple Silicon（<code>mac-lens</code> 原生 GPU/<code>blender-labs</code>）的实验见 <code>labs/ROADMAP.md</code> Handoff A–D。</p>
    </div>
  </section>

  <article class="card" id="overview" data-report-explorer>
    <h2>全局实测总览（Overview）</h2>
    <p class="meta">支持按关键词搜索、按技术领域筛选或按运行次数排序；点击 Lab 名称直达对应详表。</p>
    <div class="explorer-controls">
      <input type="search" data-report-search placeholder="搜索 Lab、指标或结论关键词..." aria-label="搜索总览" />
      <select data-report-filter="domain" aria-label="按技术领域筛选">
        <option value="all">全部领域 (${activeDomains.length})</option>
        ${domainFilterOptions}
      </select>
      <select data-report-sort aria-label="排序方式">
        <option value="">默认按领域排序</option>
        <option value="runs:desc">运行次数 ↓ 降序</option>
        <option value="runs:asc">运行次数 ↑ 升序</option>
      </select>
      <button type="button" data-report-reset>重置筛选</button>
      <span class="count" data-report-count>显示 ${tracks.length} / ${tracks.length} 条</span>
    </div>
    <div class="table-wrap">
      <table data-report-table>
        <thead>
          <tr>
            <th>领域</th>
            <th>Lab / 套件</th>
            <th>实验主题与一句话结论</th>
            <th>核心实测指标</th>
            <th>运行次数</th>
            <th>Git SHA</th>
            <th>宿主机指纹</th>
          </tr>
        </thead>
        <tbody>${overviewRows.join("") || '<tr><td colspan="7">No bench-report JSON files discovered.</td></tr>'}</tbody>
      </table>
    </div>
  </article>

  ${trendsBlockHtml}
  ${domainSectionsHtml}
</main>
</div>
${inlineScript}
</body>
</html>
`;
}
