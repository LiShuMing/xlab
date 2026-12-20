/**
 * Pure Markdown and self-contained HTML renderers for normalized xlab benchmark reports
 * and multi-lab longitudinal catalogs.
 *
 * Editorial engineering-note aesthetic: crisp white paper surface (#ffffff), deep charcoal
 * ink (#1f2328), quiet ink-blue links (#0969da), hairline dividers, borderless sticky left
 * outline, unobtrusive Tufte-style SVG bars, and zero external dependencies.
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
  if (tz === "+08:00") return `${date} ${hm} +08:00`;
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
      ? `${report.lab}：${narrative.shortTitle}`
      : report.title;
  lines.push(`${headingLevel} ${displayTitle}`);

  if (catalogMode) {
    const metaParts = [`套件 \`${report.suite ?? "default"}\``];
    if (report.generatedAt !== undefined) metaParts.push(formatTimestamp(report.generatedAt));
    if (report.env?.git_sha !== undefined) metaParts.push(`\`${report.env.git_sha.slice(0, 8)}\``);
    if (narrative?.resultsDoc !== undefined) {
      metaParts.push(`[完整记录](${narrative.resultsDoc})`);
    }
    lines.push("", `_${metaParts.join(" · ")}_`);
    if (narrative !== undefined) {
      lines.push("", narrative.note);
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
    if (report.notes !== undefined && report.notes.length > 0) {
      lines.push(`- Notes: ${report.notes.map((n) => escapeMarkdownCell(n)).join("; ")}`);
    }
    if (report.artifacts !== undefined && report.artifacts.length > 0) {
      const arts = report.artifacts.map((a) => `\`${a.kind}:${a.path}\``).join(", ");
      lines.push(`- Artifacts: ${arts}`);
    }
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
  const rowH = 27;
  const height = points.length * rowH + 10;
  const maxChars = Math.floor((labelW - 14) / 7);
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
      const y = i * rowH + 5;
      const w = Math.max(2, Math.round((p.val / maxVal) * barMaxW));
      const shownLabel =
        p.label.length > maxChars ? `${p.label.slice(0, Math.max(4, maxChars - 3))}...` : p.label;
      const isBest = Number.isFinite(bestVal) && points.length > 1 && Math.abs(p.val - bestVal) < 1e-12;
      const fill = isBest ? "#1f2937" : "#9ca3af";
      const valText = formatDisplayNumber(p.val);
      return [
        `<text x="0" y="${y + 13}" fill="#374151" font-size="11.5" font-family="ui-monospace,SFMono-Regular,Menlo,monospace">${escapeHtml(shownLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 3}" width="${barMaxW}" height="12" rx="2" fill="#f3f4f6" />`,
        `<rect x="${labelW}" y="${y + 3}" width="${w}" height="12" rx="2" fill="${fill}" />`,
        `<text x="${labelW + barMaxW + 10}" y="${y + 13}" fill="${isBest ? "#111827" : "#4b5563"}" font-size="11.5" font-weight="${isBest ? "600" : "400"}" font-family="ui-monospace,SFMono-Regular,Menlo,monospace">${escapeHtml(valText)}</text>`,
      ].join("");
    })
    .join("");

  return `<figure class="chart"><figcaption class="chart-head"><div class="chart-title">${escapeHtml(metricKey)}</div>${hintHtml}</figcaption><svg class="bar-svg" width="100%" viewBox="0 0 ${viewW} ${height}" role="img" aria-label="${escapeHtml(metricKey)}">${bars}</svg></figure>`;
}

function renderTrendSvg(
  title: string,
  points: ReadonlyArray<{ readonly label: string; readonly value: number }>,
): string {
  if (points.length < 2) return "";
  const width = 520;
  const height = 132;
  const padL = 62;
  const padR = 24;
  const padT = 20;
  const padB = 28;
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
        `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3.5" fill="#1f2937" stroke="#ffffff" stroke-width="1.5" />` +
        `<text x="${c.x.toFixed(1)}" y="${(c.y - 8).toFixed(1)}" text-anchor="middle" fill="#111827" font-size="10.5" font-family="ui-monospace,monospace">${escapeHtml(formatDisplayNumber(c.value))}</text>` +
        `<text x="${c.x.toFixed(1)}" y="${height - 7}" text-anchor="middle" fill="#6b7280" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(c.label)}</text>`,
    )
    .join("");

  return `<figure class="chart"><figcaption class="chart-head"><div class="chart-title">Trend: ${escapeHtml(title)}</div><span class="chart-hint">${points.length} 次记录</span></figcaption><svg width="100%" viewBox="0 0 ${width} ${height}" role="img" aria-label="Trend ${escapeHtml(title)}"><line x1="${padL}" y1="${padT}" x2="${width - padR}" y2="${padT}" stroke="#e5e7eb" stroke-dasharray="2,3" /><line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" stroke="#d1d5db" /><text x="4" y="${padT + 4}" fill="#6b7280" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(formatDisplayNumber(maxVal))}</text><text x="4" y="${padT + plotH}" fill="#6b7280" font-size="10" font-family="ui-monospace,monospace">${escapeHtml(formatDisplayNumber(minVal))}</text><polyline fill="none" stroke="#1f2937" stroke-width="1.8" points="${polyline}" />${dots}</svg></figure>`;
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
        `<option value="${key}:asc">${escapeHtml(c)} 升序</option>`,
        `<option value="${key}:desc">${escapeHtml(c)} 降序</option>`,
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
            return `<td class="bool-cell">${val ? "true" : "false"}</td>`;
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
    ? `<div class="explorer-controls"><input type="search" data-report-search placeholder="过滤行..." aria-label="过滤数据行" />${sortOptions ? `<select data-report-sort aria-label="按列排序"><option value="">原顺序</option>${sortOptions}</select>` : ""}<button type="button" data-report-reset>重置</button><span class="count" data-report-count>共 ${sec.rows.length} 条</span></div>`
    : "";

  return `<section class="sub-section" data-report-explorer><h4>${escapeHtml(sec.heading)}</h4>${chart}${controlsHtml}<div class="table-wrap"><table id="${tableId}" data-report-table><thead><tr>${headCells}</tr></thead><tbody>${bodyRows}</tbody></table></div></section>`;
}

interface CardOptions {
  readonly anchorId?: string;
  readonly runCount?: number;
  readonly collapseAfter?: number;
  readonly catalogMode?: boolean;
}

function renderReportCardHtml(
  report: NormalizedReport,
  cardIdx: number,
  options: CardOptions = {},
): string {
  const catalogMode = options.catalogMode === true;
  const narrative = catalogMode ? getLabNarrative(report.lab) : undefined;

  const displayTitle =
    catalogMode && narrative !== undefined
      ? `${report.lab}：${narrative.shortTitle}`
      : report.title;

  let metaHtml: string;
  if (catalogMode) {
    const bits: string[] = [`suite=${report.suite ?? "default"}`];
    if (options.runCount !== undefined && options.runCount > 1) bits.push(`${options.runCount} 次快照`);
    if (report.generatedAt !== undefined) bits.push(formatTimestamp(report.generatedAt));
    if (report.env?.git_sha !== undefined) bits.push(report.env.git_sha.slice(0, 8));
    const docLink = narrative?.resultsDoc
      ? ` · <a href="${escapeHtml(narrative.resultsDoc)}">完整记录 →</a>`
      : "";
    metaHtml = `<div class="entry-meta">${escapeHtml(bits.join(" · "))}${docLink}</div>`;
  } else {
    const bits = [report.sourceFile, report.lab];
    if (report.suite !== undefined) bits.push(`suite=${report.suite}`);
    if (report.generatedAt !== undefined) bits.push(report.generatedAt);
    metaHtml = `<div class="entry-meta">${escapeHtml(bits.join(" · "))}</div>`;
  }

  let badgesHtml = "";
  let provenanceHtml = "";
  if (catalogMode) {
    const provRows: string[] = [
      `<li>原始标题：${escapeHtml(report.title)}</li>`,
      `<li>schema=${escapeHtml(report.schemaVersion ?? "1.0")} · seed=${escapeHtml(String(report.seed ?? "—"))}</li>`,
    ];
    if (report.env !== undefined) {
      provRows.push(
        `<li>commit=<code>${escapeHtml(report.env.git_sha)}</code> · host=<code>${escapeHtml(formatHostTag(report.env))}</code></li>`,
      );
    }
    if (report.run?.command !== undefined) {
      provRows.push(`<li>命令：<code>${escapeHtml(report.run.command)}</code></li>`);
    }
    if (report.notes !== undefined && report.notes.length > 0) {
      for (const note of report.notes) {
        provRows.push(`<li>口径：${escapeHtml(note)}</li>`);
      }
    }
    if (report.artifacts !== undefined && report.artifacts.length > 0) {
      for (const a of report.artifacts) {
        const sha = a.sha256 ? ` (${a.sha256.slice(0, 12)})` : "";
        provRows.push(`<li>产物：<code>${escapeHtml(a.kind)}</code> · <code>${escapeHtml(a.path)}</code>${escapeHtml(sha)}</li>`);
      }
    }
    provenanceHtml = `<details class="quiet-details"><summary>运行元信息与口径说明</summary><ul>${provRows.join("")}</ul></details>`;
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
        ? `<details class="quiet-details"><summary>Notes (${report.notes.length})</summary><ul>${report.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul></details>`
        : "";
    const artifactsHtml =
      report.artifacts !== undefined && report.artifacts.length > 0
        ? `<details class="quiet-details"><summary>Artifacts (${report.artifacts.length})</summary><ul>${report.artifacts.map((a) => `<li><code>${escapeHtml(a.kind)}</code>: <code>${escapeHtml(a.path)}</code></li>`).join("")}</ul></details>`
        : "";
    provenanceHtml = `${notesHtml}${artifactsHtml}`;
  }

  const proseHtml =
    narrative !== undefined ? `<p class="entry-prose">${escapeHtml(narrative.note)}</p>` : "";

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
      ? `<details class="more-sections"><summary>其余 ${foldedSections.length} 组场景（共 ${report.sections.length} 组）</summary><div class="more-sections-body">${foldedSections.map((sec, idx) => renderSectionHtml(sec, report, cardIdx, openSections.length + idx, catalogMode)).join("")}</div></details>`
      : "";

  const idAttr = options.anchorId ? ` id="${escapeHtml(options.anchorId)}"` : "";
  return `<article class="lab-entry report-item"${idAttr}><h3>${escapeHtml(displayTitle)}</h3>${metaHtml}${proseHtml}${badgesHtml}${openHtml}${foldedHtml}${provenanceHtml}</article>`;
}

const BASE_STYLES = `
  :root {
    --font-sans: -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans CJK SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", Helvetica, Arial, sans-serif;
    --font-mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
    --bg: #ffffff;
    --subtle: #f6f8fa;
    --border: #d8dee4;
    --border-light: #eaeef2;
    --ink: #1f2328;
    --ink-2: #424a53;
    --muted: #656d76;
    --link: #0969da;
    --link-bg: #eef5ff;
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  [id] { scroll-margin-top: 24px; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: 15px;
    line-height: 1.75;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }
  a { color: var(--link); text-decoration: none; }
  a:hover { text-decoration: underline; }
  a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {
    outline: 2px solid var(--link);
    outline-offset: 2px;
  }

  /* Two-Column Blog Layout */
  .page-layout {
    max-width: 1380px;
    margin: 0 auto;
    padding: 36px 28px 80px;
    display: grid;
    grid-template-columns: 236px minmax(0, 1fr);
    gap: 48px;
    align-items: start;
  }
  .single-page {
    max-width: 1020px;
    margin: 0 auto;
    padding: 36px 24px 72px;
  }
  .page-content { min-width: 0; max-width: 980px; }

  /* Quiet Sticky Left TOC (Docs / Engineering Blog Style) */
  .toc-sidebar {
    position: sticky;
    top: 28px;
    max-height: calc(100vh - 56px);
    overflow-y: auto;
    padding-right: 12px;
    border-right: 1px solid var(--border-light);
    font-size: 13px;
  }
  .toc-drawer { margin: 0; }
  .toc-drawer > summary {
    list-style: none;
    cursor: pointer;
    font-size: 12px;
    font-weight: 600;
    color: var(--muted);
    letter-spacing: 0.04em;
    padding: 0 8px 10px;
    margin-bottom: 6px;
  }
  .toc-drawer > summary::-webkit-details-marker { display: none; }
  .toc-list { list-style: none; margin: 0; padding: 0; }
  .toc-group { margin-top: 14px; }
  .toc-link {
    display: block;
    padding: 4px 8px;
    border-left: 2px solid transparent;
    color: var(--muted);
    line-height: 1.45;
    text-decoration: none;
  }
  .toc-link:hover { color: var(--ink); text-decoration: none; }
  .toc-link.is-active {
    color: var(--link);
    border-left-color: var(--link);
    background: var(--link-bg);
    border-radius: 0 4px 4px 0;
    font-weight: 600;
  }
  .toc-domain-link {
    color: var(--ink);
    font-weight: 600;
    font-size: 13px;
    margin-bottom: 2px;
  }
  .toc-sublist { list-style: none; margin: 0; padding: 0 0 0 10px; }
  .toc-item-link {
    font-family: var(--font-mono);
    font-size: 12px;
    padding: 3px 8px;
  }
  .toc-footer {
    margin-top: 18px;
    padding: 12px 8px 0;
    border-top: 1px solid var(--border-light);
    display: flex;
    gap: 14px;
    font-size: 12px;
  }
  .toc-footer a { color: var(--muted); }
  .toc-footer a:hover { color: var(--link); }

  /* Plain Editorial Masthead */
  .doc-header {
    padding-bottom: 22px;
    margin-bottom: 28px;
    border-bottom: 1px solid var(--border);
  }
  .doc-header h1 {
    margin: 0 0 10px;
    font-size: 28px;
    font-weight: 700;
    letter-spacing: -0.02em;
    line-height: 1.3;
    color: var(--ink);
  }
  .doc-meta {
    font-family: var(--font-mono);
    font-size: 12.5px;
    color: var(--muted);
    margin: 0 0 16px;
  }
  .doc-intro {
    margin: 0;
    max-width: 72ch;
    color: var(--ink-2);
    font-size: 15px;
    line-height: 1.8;
  }
  .doc-intro + .doc-intro { margin-top: 10px; }
  .doc-note {
    margin: 14px 0 0;
    padding: 10px 14px;
    max-width: 72ch;
    background: var(--subtle);
    border-left: 3px solid #9ca3af;
    font-size: 13.5px;
    color: var(--ink-2);
    line-height: 1.7;
  }

  /* Sections & Entries */
  .section-block { margin-top: 40px; }
  .section-block > h2, .domain-block > h2 {
    margin: 0 0 8px;
    font-size: 21px;
    font-weight: 700;
    letter-spacing: -0.015em;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border);
    color: var(--ink);
  }
  .domain-block { margin-top: 52px; }
  .domain-desc {
    margin: 0 0 24px;
    max-width: 72ch;
    color: var(--ink-2);
    font-size: 14.5px;
  }

  .lab-entry {
    padding-top: 26px;
    margin-top: 26px;
    border-top: 1px solid var(--border-light);
  }
  .domain-block > .lab-entry:first-of-type {
    padding-top: 4px;
    margin-top: 8px;
    border-top: none;
  }
  .lab-entry > h3 {
    margin: 0 0 4px;
    font-size: 18px;
    font-weight: 600;
    color: var(--ink);
  }
  .entry-meta {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--muted);
    margin-bottom: 12px;
  }
  .entry-prose {
    margin: 0 0 18px;
    max-width: 72ch;
    color: var(--ink-2);
    font-size: 14.5px;
    line-height: 1.8;
  }

  /* Subsections, Charts & Tables */
  .sub-section { margin: 20px 0 24px; }
  .sub-section > h4 {
    margin: 0 0 10px;
    font-size: 14px;
    font-weight: 600;
    color: var(--ink);
  }
  figure.chart {
    margin: 8px 0 14px;
    padding: 12px 14px;
    background: #fbfcfd;
    border: 1px solid var(--border-light);
    border-radius: 6px;
  }
  .bar-svg { max-width: 760px; display: block; }
  .chart-head {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 8px;
    margin-bottom: 6px;
  }
  .chart-title {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  .chart-hint { font-size: 12px; color: var(--muted); }
  .trend-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; margin-top: 14px; }

  .explorer-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin: 10px 0;
    font-size: 12.5px;
    color: var(--muted);
  }
  .explorer-controls input, .explorer-controls select, .explorer-controls button {
    font-family: var(--font-sans);
    background: var(--bg);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 5px;
    padding: 4px 9px;
    font-size: 12.5px;
  }
  .explorer-controls input { min-width: 190px; }
  .explorer-controls button { cursor: pointer; color: var(--ink-2); }
  .explorer-controls button:hover { background: var(--subtle); }

  .table-wrap {
    width: 100%;
    overflow-x: auto;
    max-height: 440px;
    margin-bottom: 10px;
    border-top: 1px solid var(--border);
    border-bottom: 1px solid var(--border);
  }
  table { width: 100%; border-collapse: collapse; font-size: 13px; background: var(--bg); }
  th, td {
    text-align: left;
    padding: 8px 11px;
    border-bottom: 1px solid var(--border-light);
    white-space: nowrap;
  }
  td.wrap-cell { white-space: normal; min-width: 220px; max-width: 380px; color: var(--ink-2); }
  td.case-cell {
    font-family: var(--font-mono);
    font-size: 12.5px;
    font-weight: 600;
    color: var(--ink);
  }
  td.num {
    font-family: var(--font-mono);
    font-size: 12.5px;
    font-variant-numeric: tabular-nums;
    text-align: right;
  }
  td.bool-cell { font-family: var(--font-mono); font-size: 12px; color: var(--muted); }
  thead th {
    position: sticky;
    top: 0;
    background: var(--subtle);
    color: var(--ink-2);
    font-size: 12px;
    font-weight: 600;
    z-index: 1;
    border-bottom: 1px solid var(--border);
  }
  tbody tr:hover { background: #f9fafb; }
  .dir-arrow { color: var(--muted); font-weight: 600; }

  /* Collapsible Secondary Details */
  .more-sections, .quiet-details {
    margin-top: 12px;
    font-size: 13px;
    color: var(--ink-2);
  }
  .more-sections > summary, .quiet-details > summary {
    cursor: pointer;
    color: var(--muted);
    font-size: 12.5px;
    user-select: none;
  }
  .more-sections > summary { color: var(--link); font-weight: 500; }
  .more-sections-body { margin-top: 12px; padding-left: 12px; border-left: 2px solid var(--border-light); }
  .quiet-details ul { margin: 8px 0 0; padding-left: 18px; font-size: 12.5px; color: var(--muted); line-height: 1.65; }
  .quiet-details li { margin-bottom: 3px; }

  .badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
  .badge {
    background: var(--subtle);
    border: 1px solid var(--border-light);
    border-radius: 4px;
    padding: 2px 8px;
    font-size: 12px;
    font-family: var(--font-mono);
    color: var(--ink-2);
  }

  code {
    font-family: var(--font-mono);
    font-size: 12.5px;
    background: var(--subtle);
    padding: 1px 5px;
    border-radius: 4px;
    color: var(--ink);
  }

  .report-footer {
    margin-top: 56px;
    padding-top: 18px;
    border-top: 1px solid var(--border-light);
    color: var(--muted);
    font-size: 12.5px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 10px;
  }

  @media (max-width: 1024px) {
    .page-layout { grid-template-columns: minmax(0, 1fr); gap: 24px; padding: 24px 18px 56px; }
    .toc-sidebar {
      position: static;
      max-height: none;
      border-right: none;
      border-bottom: 1px solid var(--border-light);
      padding: 0 0 14px;
    }
  }
  @media (max-width: 760px) {
    .trend-grid { grid-template-columns: 1fr; }
    .doc-header h1 { font-size: 23px; }
  }
  @media print {
    .toc-sidebar, .explorer-controls { display: none !important; }
    .page-layout { display: block; padding: 0; }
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
      { rootMargin: '-8% 0px -74% 0px', threshold: 0 },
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
<title>xlab Benchmark Report</title>
<style>${BASE_STYLES}</style>
</head>
<body>
<main class="single-page">
  <header class="doc-header">
    <h1>xlab Benchmark Report</h1>
    <p class="doc-meta">${reports.length} JSON report(s)</p>
  </header>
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
    "- [总览](#总览)",
    ...activeDomains.map((d) => {
      const domainTracks = tracks.filter((t) => t.domainId === d.id);
      const labSummary = domainTracks.map((t) => `\`${t.lab}\``).join(" / ");
      const ghSlug = d.title.replace(/[、，,（）()]/g, "").replace(/\s+/g, "-").toLowerCase();
      return `- [${d.title}](#${ghSlug})（${labSummary}）`;
    }),
    "",
  ];

  const lines: string[] = [
    "# xlab Cross-Lab Benchmark Catalog",
    "",
    `> 运行环境：\`${host.cpu}\` · \`${host.os}\` · 指纹 \`${host.fingerprint}\` · 更新于 ${host.latestTimestamp}（共 ${tracks.length} 项实验，${reports.length} 份快照）。网页版见 [DASHBOARD.html](DASHBOARD.html)，规划与变更见 [ROADMAP.md](ROADMAP.md) / [CHANGELOG.md](CHANGELOG.md)。`,
    "",
    "这台机器没有 GPU，系统是 Linux 4.19 / glibc 2.17 / GCC 9.2.1，因此这里的数字只用于同机纵向对比，不直接拿去跟其他硬件比绝对值。需要现代 Linux 内核、CUDA、Apple Silicon 或外部依赖的实验记在 [ROADMAP.md](ROADMAP.md) 的交接清单里。表格中延迟/内存/探查次数类指标越低越好（`↓`），吞吐/命中率越高越好（`↑`）。",
    "",
    ...mdTocLines,
    "## 总览",
    "",
    "| 实验 | 分类 | 代表指标 | 要点 | 快照 | 提交 / 指纹 | 详报 |",
    "| --- | --- | --- | --- | ---: | --- | --- |",
  ];

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    for (const track of domainTracks) {
      const narrative = getLabNarrative(track.lab);
      const primary = formatPrimarySnapshot(track.latest);
      const hostTag = formatHostTag(track.latest.env);
      const shaShort = (track.latest.env?.git_sha ?? "—").slice(0, 8);
      const docLink = narrative?.resultsDoc ? `[详报](${narrative.resultsDoc})` : "—";
      const brief = narrative?.brief ?? track.latest.title;
      lines.push(
        `| \`${escapeMarkdownCell(track.lab)}\` | ${escapeMarkdownCell(domain.badge)} | \`${escapeMarkdownCell(primary)}\` | ${escapeMarkdownCell(brief)} | ${track.runs.length} | \`${escapeMarkdownCell(shaShort)}\` / \`${escapeMarkdownCell(hostTag)}\` | ${docLink} |`,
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
      const brief = narrative?.brief ?? latest.title;
      const searchStr =
        `${domain.badge} ${domain.title} ${track.lab} ${track.suite} ${narrative?.shortTitle ?? ""} ${brief} ${primary} ${hostTag}`.toLowerCase();

      overviewRows.push(
        `<tr data-domain="${escapeHtml(domain.id)}" data-runs="${track.runs.length}" data-search="${escapeHtml(searchStr)}">` +
          `<td class="case-cell"><a href="#${escapeHtml(track.anchorId)}">${escapeHtml(track.lab)}</a></td>` +
          `<td>${escapeHtml(domain.badge)}</td>` +
          `<td><code>${escapeHtml(primary)}</code></td>` +
          `<td class="wrap-cell">${escapeHtml(brief)}</td>` +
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
    .map((d) => `<option value="${escapeHtml(d.id)}">${escapeHtml(d.title)}</option>`)
    .join("");

  const tocGroupsHtml = activeDomains
    .map((domain) => {
      const domainTracks = tracks.filter((t) => t.domainId === domain.id);
      const itemsHtml = domainTracks
        .map(
          (track) =>
            `<li><a class="toc-link toc-item-link" href="#${escapeHtml(track.anchorId)}">${escapeHtml(track.lab)}</a></li>`,
        )
        .join("");
      return `<li class="toc-group"><a class="toc-link toc-domain-link" href="#domain-${escapeHtml(domain.id)}">${escapeHtml(domain.title)}</a><ul class="toc-sublist">${itemsHtml}</ul></li>`;
    })
    .join("");

  const tocSidebarHtml = `<aside class="toc-sidebar" aria-label="目录">
  <details class="toc-drawer" open>
    <summary>目录</summary>
    <nav aria-label="章节导航">
      <ul class="toc-list">
        <li><a class="toc-link" href="#intro">说明与环境</a></li>
        <li><a class="toc-link" href="#overview">总览</a></li>
        ${trendCharts.length > 0 ? '<li><a class="toc-link" href="#trends">历史趋势</a></li>' : ""}
        ${tocGroupsHtml}
      </ul>
    </nav>
    <div class="toc-footer">
      <a href="#top">↑ 顶部</a>
      <a href="ROADMAP.md">Roadmap</a>
      <a href="CHANGELOG.md">Changelog</a>
    </div>
  </details>
</aside>`;

  let cardIndex = 0;
  const domainSectionsHtml = activeDomains
    .map((domain) => {
      const domainTracks = tracks.filter((t) => t.domainId === domain.id);
      const entriesHtml = domainTracks
        .map((track) =>
          renderReportCardHtml(track.latest, cardIndex++, {
            anchorId: track.anchorId,
            runCount: track.runs.length,
            collapseAfter: 2,
            catalogMode: true,
          }),
        )
        .join("");
      return `<section class="domain-block" id="domain-${escapeHtml(domain.id)}"><h2>${escapeHtml(domain.title)}</h2><p class="domain-desc">${escapeHtml(domain.description)}</p>${entriesHtml}</section>`;
    })
    .join("");

  const trendsBlockHtml =
    trendCharts.length > 0
      ? `<section class="section-block" id="trends"><h2>历史趋势</h2><p class="domain-desc">同一轨道累积 2 次及以上快照时的指标走势。</p><div class="trend-grid">${trendCharts.join("")}</div></section>`
      : "";

  const reportUiJs = loadSharedReportUiJs();
  const combinedJs = [reportUiJs, TOC_SCROLLSPY_JS].filter((s) => s.length > 0).join("\n");
  const inlineScript = combinedJs.length > 0 ? `<script>\n${combinedJs}\n</script>` : "";

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab 本机基准记录</title>
<style>${BASE_STYLES}</style>
</head>
<body id="top">
<div class="page-layout">
${tocSidebarHtml}
<main class="page-content">
  <header class="doc-header" id="intro">
    <h1>xlab 本机基准记录</h1>
    <p class="doc-meta">${escapeHtml(host.cpu)} · ${escapeHtml(host.os)} · 指纹 ${escapeHtml(host.fingerprint)} · 更新于 ${escapeHtml(host.latestTimestamp)} · ${tracks.length} 项实验 / ${reports.length} 份快照</p>
    <p class="doc-intro">这份记录汇总了 <code>labs/</code> 下目前能在本机直接跑通的 ${tracks.length} 项基准，按主题分成四个部分。每项只展开最新快照和最关键的几组场景，其余长表和原始元信息折叠在底部，方便直接读数字而不被界面打断。</p>
    <p class="doc-note">说明：这台机器没有 GPU，环境为 Linux 4.19 / glibc 2.17 / GCC 9.2.1，结果仅用于同机对比（跨硬件请先核对指纹）。表头中 <code>↓</code> 表示越低越好，<code>↑</code> 表示越高越好，条形图里深色条是该组最优项。需要现代内核、CUDA 或 Apple Silicon 的实验见 <a href="ROADMAP.md">ROADMAP.md</a>。</p>
  </header>

  <section class="section-block" id="overview" data-report-explorer>
    <h2>总览</h2>
    <div class="explorer-controls">
      <input type="search" data-report-search placeholder="过滤实验或关键词..." aria-label="过滤总览" />
      <select data-report-filter="domain" aria-label="按分类筛选">
        <option value="all">全部分类</option>
        ${domainFilterOptions}
      </select>
      <select data-report-sort aria-label="排序">
        <option value="">默认顺序</option>
        <option value="runs:desc">快照数从多到少</option>
        <option value="runs:asc">快照数从少到多</option>
      </select>
      <button type="button" data-report-reset>重置</button>
      <span class="count" data-report-count>共 ${tracks.length} 项</span>
    </div>
    <div class="table-wrap">
      <table data-report-table>
        <thead>
          <tr>
            <th>实验</th>
            <th>分类</th>
            <th>代表指标</th>
            <th>要点</th>
            <th>快照</th>
            <th>提交</th>
            <th>指纹</th>
          </tr>
        </thead>
        <tbody>${overviewRows.join("") || '<tr><td colspan="7">未找到基准报告。</td></tr>'}</tbody>
      </table>
    </div>
  </section>

  ${trendsBlockHtml}
  ${domainSectionsHtml}

  <footer class="report-footer">
    <span>由 <code>python3 tools/lab.py dashboard</code> 生成 · 数据格式 <code>bench-report-v1.1</code></span>
    <span><a href="DASHBOARD.md">Markdown</a> · <a href="ROADMAP.md">Roadmap</a> · <a href="CHANGELOG.md">Changelog</a></span>
  </footer>
</main>
</div>
${inlineScript}
</body>
</html>
`;
}
