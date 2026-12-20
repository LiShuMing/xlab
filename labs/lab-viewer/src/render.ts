/**
 * Pure Markdown and self-contained HTML renderers for normalized xlab benchmark reports
 * and multi-lab longitudinal catalogs.
 *
 * Open-Design architecture inspired by Fumadocs / Starlight, Radix Colors / shadcn/ui
 * semantic tokens (native light & dark themes), ClickBench / Polars inline table bars,
 * and Observable Plot gridlined SVG charts with direct relative-ratio labels.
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

function formatShortCpu(cpu: string): string {
  const xeon = cpu.match(/Xeon\(R\)\s+Platinum\s+(\d+)/i);
  if (xeon) return `Xeon ${xeon[1]}`;
  return cpu.length > 26 ? `${cpu.slice(0, 23)}...` : cpu;
}

function formatRatio(val: number, bestVal: number, arrow: string): string {
  if (!(val > 0) || !(bestVal > 0)) return "";
  if (Math.abs(val - bestVal) / bestVal < 0.005) return "1.0×";
  const ratio = arrow === "↑" ? bestVal / val : val / bestVal;
  if (!Number.isFinite(ratio) || ratio < 1.01) return "1.0×";
  if (ratio >= 100) return `${Math.round(ratio).toLocaleString("en-US")}×`;
  if (ratio >= 10) return `${ratio.toFixed(1)}×`;
  return `${ratio.toFixed(2)}×`;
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
  const labelW = Math.min(248, Math.max(146, longestLabel * 6.8 + 18));
  const barMaxW = 330;
  const valColW = 148;
  const viewW = Math.round(labelW + barMaxW + valColW);
  const rowH = 29;
  const padT = 8;
  const height = points.length * rowH + padT + 8;
  const maxChars = Math.floor((labelW - 14) / 6.8);
  const dir = describeDirection(metricKey, metricSpecs);
  const hintBits = [dir.unit, dir.arrow ? `${dir.arrow} ${dir.label}` : ""].filter(Boolean);
  const hintHtml =
    hintBits.length > 0 ? `<span class="chart-hint">${escapeHtml(hintBits.join(" · "))}</span>` : "";

  const positiveVals = points.filter((p) => p.val > 0).map((p) => p.val);
  const bestVal =
    dir.arrow === "↑" && positiveVals.length > 0
      ? Math.max(...positiveVals)
      : dir.arrow === "↓" && positiveVals.length > 0
        ? Math.min(...positiveVals)
        : Number.NaN;
  const showRatios = Number.isFinite(bestVal) && points.length > 1;

  // Observable Plot style vertical guide gridlines (0%, 25%, 50%, 75%, 100%).
  const gridLines = [0, 0.25, 0.5, 0.75, 1]
    .map((frac) => {
      const gx = (labelW + frac * barMaxW).toFixed(1);
      return `<line x1="${gx}" y1="${padT}" x2="${gx}" y2="${height - 8}" class="svg-grid" />`;
    })
    .join("");

  const bars = points
    .map((p, i) => {
      const y = i * rowH + padT;
      const w = Math.max(3, Math.round((p.val / maxVal) * barMaxW));
      const shownLabel =
        p.label.length > maxChars ? `${p.label.slice(0, Math.max(4, maxChars - 3))}...` : p.label;
      const isBest = showRatios && Math.abs(p.val - bestVal) / Math.max(bestVal, 1e-12) < 1e-6;
      const valText = formatDisplayNumber(p.val);
      const ratioText = showRatios ? formatRatio(p.val, bestVal, dir.arrow) : "";
      const ratioSpan = ratioText
        ? `<tspan class="${isBest ? "svg-ratio-best" : "svg-ratio"}">  ${escapeHtml(ratioText)}</tspan>`
        : "";
      return [
        `<text x="0" y="${y + 15}" class="svg-label">${escapeHtml(shownLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 4}" width="${barMaxW}" height="14" rx="4" class="svg-track" />`,
        `<rect x="${labelW}" y="${y + 4}" width="${w}" height="14" rx="4" class="${isBest ? "svg-bar-best" : "svg-bar"}" />`,
        `<text x="${labelW + barMaxW + 10}" y="${y + 15}" class="${isBest ? "svg-val-best" : "svg-val"}">${escapeHtml(valText)}${ratioSpan}</text>`,
      ].join("");
    })
    .join("");

  return `<figure class="chart"><figcaption class="chart-head"><div class="chart-title">${escapeHtml(metricKey)}</div>${hintHtml}</figcaption><svg class="bar-svg" width="100%" viewBox="0 0 ${viewW} ${height}" role="img" aria-label="${escapeHtml(metricKey)}">${gridLines}${bars}</svg></figure>`;
}

function renderTrendSvg(
  title: string,
  points: ReadonlyArray<{ readonly label: string; readonly value: number }>,
): string {
  if (points.length < 2) return "";
  const width = 520;
  const height = 136;
  const padL = 62;
  const padR = 26;
  const padT = 22;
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
  const areaPoints = `${padL},${padT + plotH} ${polyline} ${(padL + plotW).toFixed(1)},${padT + plotH}`;
  const dots = coords
    .map(
      (c) =>
        `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4" class="svg-trend-dot" />` +
        `<text x="${c.x.toFixed(1)}" y="${(c.y - 9).toFixed(1)}" text-anchor="middle" class="svg-val-best" font-size="10.5">${escapeHtml(formatDisplayNumber(c.value))}</text>` +
        `<text x="${c.x.toFixed(1)}" y="${height - 7}" text-anchor="middle" class="svg-ratio" font-size="10">${escapeHtml(c.label)}</text>`,
    )
    .join("");

  return `<figure class="chart trend-card"><figcaption class="chart-head"><div class="chart-title">Trend: ${escapeHtml(title)}</div><span class="chart-hint">${points.length} 次记录</span></figcaption><svg width="100%" viewBox="0 0 ${width} ${height}" role="img" aria-label="Trend ${escapeHtml(title)}"><line x1="${padL}" y1="${padT}" x2="${width - padR}" y2="${padT}" class="svg-grid" /><line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" class="svg-grid-strong" /><polygon points="${areaPoints}" class="svg-trend-area" /><text x="4" y="${padT + 4}" class="svg-ratio" font-size="10">${escapeHtml(formatDisplayNumber(maxVal))}</text><text x="4" y="${padT + plotH}" class="svg-ratio" font-size="10">${escapeHtml(formatDisplayNumber(minVal))}</text><polyline fill="none" class="svg-trend-line" points="${polyline}" />${dots}</svg></figure>`;
}

function renderSectionHtml(
  sec: { readonly heading: string; readonly rows: readonly MetricRow[] },
  report: NormalizedReport,
  cardIdx: number,
  secIdx: number,
  catalogMode = false,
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

  // Compute max & optimal for primaryCol so we can draw ClickBench/Polars inline cell micro-bars.
  let primaryMax = 0;
  let primaryBest = Number.NaN;
  if (catalogMode && primaryCol !== undefined) {
    const dir = describeDirection(primaryCol, report.metricSpecs);
    const vals = sec.rows
      .map((r) => r.metrics[primaryCol])
      .filter((v): v is number => isChartableNumber(v) && v > 0);
    if (vals.length > 0) {
      primaryMax = Math.max(...vals);
      if (dir.arrow === "↑") primaryBest = Math.max(...vals);
      else if (dir.arrow === "↓") primaryBest = Math.min(...vals);
    }
  }

  const headCells = [
    `<th>Case</th>`,
    ...cols.map((c) => {
      const dir = describeDirection(c, report.metricSpecs);
      const arrow = dir.arrow ? ` <span class="dir-arrow" title="${escapeHtml(dir.label)}">${dir.arrow}</span>` : "";
      const isPrimary = catalogMode && c === primaryCol;
      return `<th${isPrimary ? ' class="col-primary"' : ""}>${escapeHtml(c)}${arrow}</th>`;
    }),
  ].join("");

  const numericCols = cols.filter((c) => sec.rows.some((r) => typeof r.metrics[c] === "number"));
  const sortOptions = numericCols
    .slice(0, 6)
    .flatMap((c) => {
      const key = `m${cols.indexOf(c)}`;
      return [
        `<option value="${key}:asc">${escapeHtml(c)} ↑</option>`,
        `<option value="${key}:desc">${escapeHtml(c)} ↓</option>`,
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
            const shown = catalogMode ? formatDisplayNumber(val) : String(val);
            if (catalogMode && c === primaryCol && primaryMax > 0 && val >= 0) {
              const pct = Math.min(100, Math.max(2, Math.round((val / primaryMax) * 100)));
              const isBest =
                Number.isFinite(primaryBest) &&
                sec.rows.length > 1 &&
                Math.abs(val - primaryBest) / Math.max(primaryBest, 1e-12) < 1e-6;
              return `<td class="num cell-bar${isBest ? " is-best" : ""}" style="--bar-pct:${pct}%">${escapeHtml(shown)}</td>`;
            }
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
  const domain = getDomainForLab(report.lab);

  const displayTitle =
    catalogMode && narrative !== undefined
      ? `${report.lab}：${narrative.shortTitle}`
      : report.title;

  let headHtml: string;
  if (catalogMode) {
    const bits: string[] = [`suite=${report.suite ?? "default"}`];
    if (options.runCount !== undefined && options.runCount > 1) bits.push(`${options.runCount} 次快照`);
    if (report.generatedAt !== undefined) bits.push(formatTimestamp(report.generatedAt));
    if (report.env?.git_sha !== undefined) bits.push(report.env.git_sha.slice(0, 8));
    const docBtn = narrative?.resultsDoc
      ? `<a class="btn-ghost" href="${escapeHtml(narrative.resultsDoc)}">完整记录 ↗</a>`
      : "";
    headHtml = `<div class="card-head"><div><h3><span class="accent-dot"></span>${escapeHtml(displayTitle)}</h3><div class="entry-meta">${escapeHtml(bits.join(" · "))}</div></div><div class="card-actions">${docBtn}</div></div>`;
  } else {
    const bits = [report.sourceFile, report.lab];
    if (report.suite !== undefined) bits.push(`suite=${report.suite}`);
    if (report.generatedAt !== undefined) bits.push(report.generatedAt);
    headHtml = `<div class="card-head"><div><h3>${escapeHtml(displayTitle)}</h3><div class="entry-meta">${escapeHtml(bits.join(" · "))}</div></div></div>`;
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
      ? `<details class="more-sections"><summary>展开其余 ${foldedSections.length} 组场景（共 ${report.sections.length} 组）</summary><div class="more-sections-body">${foldedSections.map((sec, idx) => renderSectionHtml(sec, report, cardIdx, openSections.length + idx, catalogMode)).join("")}</div></details>`
      : "";

  const idAttr = options.anchorId ? ` id="${escapeHtml(options.anchorId)}"` : "";
  return `<article class="bench-card report-item" data-accent="${escapeHtml(domain.accentKey)}"${idAttr}>${headHtml}${proseHtml}${badgesHtml}${openHtml}${foldedHtml}${provenanceHtml}</article>`;
}

const BASE_STYLES = `
  /* Radix / shadcn-inspired semantic design tokens (Light default + native Dark) */
  :root {
    --font-sans: "Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "Noto Sans CJK SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", sans-serif;
    --font-mono: "JetBrains Mono", "SF Mono", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;

    --bg: #fafafa;
    --card: #ffffff;
    --subtle: #f4f4f5;
    --hover: #f4f4f5;
    --border: #e4e4e7;
    --border-soft: #efefef;
    --ink: #09090b;
    --ink-2: #3f3f46;
    --muted: #71717a;
    --nav-bg: rgba(250, 250, 250, 0.84);
    --table-head: rgba(244, 244, 245, 0.92);

    --accent: #4f46e5;
    --accent-soft: rgba(79, 70, 229, 0.09);
    --accent-indigo: #4f46e5;
    --accent-emerald: #059669;
    --accent-amber: #d97706;
    --accent-sky: #0284c7;
    --accent-slate: #475569;

    --bar-track: #f4f4f5;
    --bar-muted: #a1a1aa;
    --chart-grid: #ececef;
    --chart-grid-strong: #d4d4d8;
    --cell-bar: rgba(79, 70, 229, 0.09);
    --shadow-xs: 0 1px 2px rgba(9, 9, 11, 0.04);
  }
  html[data-theme="dark"] {
    --bg: #09090b;
    --card: #111113;
    --subtle: #18181b;
    --hover: #1c1c20;
    --border: #27272a;
    --border-soft: #1f1f23;
    --ink: #fafafa;
    --ink-2: #d4d4d8;
    --muted: #a1a1aa;
    --nav-bg: rgba(9, 9, 11, 0.84);
    --table-head: rgba(24, 24, 27, 0.94);

    --accent: #818cf8;
    --accent-soft: rgba(129, 140, 248, 0.14);
    --accent-indigo: #818cf8;
    --accent-emerald: #34d399;
    --accent-amber: #fbbf24;
    --accent-sky: #38bdf8;
    --accent-slate: #94a3b8;

    --bar-track: #18181b;
    --bar-muted: #52525b;
    --chart-grid: #222226;
    --chart-grid-strong: #3f3f46;
    --cell-bar: rgba(129, 140, 248, 0.16);
    --shadow-xs: 0 1px 2px rgba(0, 0, 0, 0.35);
  }
  [data-accent="indigo"] { --domain-accent: var(--accent-indigo); --cell-bar: color-mix(in srgb, var(--accent-indigo) 12%, transparent); }
  [data-accent="emerald"] { --domain-accent: var(--accent-emerald); --cell-bar: color-mix(in srgb, var(--accent-emerald) 12%, transparent); }
  [data-accent="amber"] { --domain-accent: var(--accent-amber); --cell-bar: color-mix(in srgb, var(--accent-amber) 13%, transparent); }
  [data-accent="sky"] { --domain-accent: var(--accent-sky); --cell-bar: color-mix(in srgb, var(--accent-sky) 12%, transparent); }
  [data-accent="slate"] { --domain-accent: var(--accent-slate); --cell-bar: color-mix(in srgb, var(--accent-slate) 12%, transparent); }

  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  [id] { scroll-margin-top: 74px; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font-family: var(--font-sans);
    font-size: 14.5px;
    line-height: 1.72;
    -webkit-font-smoothing: antialiased;
    text-rendering: optimizeLegibility;
  }
  a { color: var(--accent); text-decoration: none; }
  a:hover { text-decoration: underline; }
  a:focus-visible, button:focus-visible, input:focus-visible, select:focus-visible, summary:focus-visible {
    outline: 2px solid var(--accent);
    outline-offset: 2px;
  }

  /* Sticky Frosted Docs Top Bar (Starlight / Fumadocs pattern) */
  .topbar {
    position: sticky;
    top: 0;
    z-index: 30;
    height: 54px;
    background: var(--nav-bg);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--border);
  }
  .topbar-inner {
    max-width: 1440px;
    height: 100%;
    margin: 0 auto;
    padding: 0 24px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 16px;
  }
  .brand {
    display: inline-flex;
    align-items: center;
    gap: 9px;
    color: var(--ink);
    font-weight: 700;
    font-size: 14.5px;
    letter-spacing: -0.015em;
  }
  .brand:hover { text-decoration: none; }
  .brand-sep { color: var(--border); font-weight: 400; }
  .brand-sub { color: var(--muted); font-weight: 500; font-size: 13.5px; }
  .topbar-right { display: flex; align-items: center; gap: 14px; font-size: 13px; }
  .topbar-chip {
    font-family: var(--font-mono);
    font-size: 11.5px;
    color: var(--muted);
    background: var(--subtle);
    border: 1px solid var(--border);
    border-radius: 999px;
    padding: 2px 10px;
    white-space: nowrap;
  }
  .topbar-nav { display: flex; align-items: center; gap: 14px; }
  .topbar-nav a { color: var(--muted); font-weight: 500; }
  .topbar-nav a:hover { color: var(--ink); text-decoration: none; }
  .theme-btn {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    background: var(--card);
    color: var(--ink-2);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 4px 10px;
    font-family: var(--font-sans);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
  }
  .theme-btn:hover { background: var(--hover); color: var(--ink); }

  /* Two-Column Docs Layout */
  .page-layout {
    max-width: 1440px;
    margin: 0 auto;
    padding: 28px 24px 80px;
    display: grid;
    grid-template-columns: 244px minmax(0, 1fr);
    gap: 36px;
    align-items: start;
  }
  .single-page {
    max-width: 1040px;
    margin: 0 auto;
    padding: 32px 24px 72px;
  }
  .page-content { min-width: 0; max-width: 1060px; }

  /* Sticky Left Sidebar (Fumadocs / VitePress craft) */
  .toc-sidebar {
    position: sticky;
    top: 76px;
    max-height: calc(100vh - 96px);
    overflow-y: auto;
    padding-right: 8px;
    font-size: 13px;
  }
  .toc-drawer { margin: 0; }
  .toc-drawer > summary {
    list-style: none;
    cursor: pointer;
    font-size: 11.5px;
    font-weight: 600;
    color: var(--muted);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    padding: 0 8px 8px;
  }
  .toc-drawer > summary::-webkit-details-marker { display: none; }
  .toc-filter {
    width: 100%;
    margin: 0 0 10px;
    padding: 5px 9px;
    font-size: 12px;
    font-family: var(--font-sans);
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 7px;
  }
  .toc-filter::placeholder { color: var(--muted); }
  .toc-list { list-style: none; margin: 0; padding: 0; }
  .toc-group { margin-top: 14px; }
  .toc-link {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 5px 9px;
    border-radius: 6px;
    color: var(--muted);
    line-height: 1.4;
    text-decoration: none;
    transition: background 0.12s ease, color 0.12s ease;
  }
  .toc-link:hover { background: var(--hover); color: var(--ink); text-decoration: none; }
  .toc-link.is-active {
    background: var(--accent-soft);
    color: var(--accent);
    font-weight: 600;
  }
  .toc-domain-link {
    color: var(--ink);
    font-weight: 600;
    font-size: 12.5px;
    margin-bottom: 2px;
  }
  .toc-sublist {
    list-style: none;
    margin: 2px 0 0 12px;
    padding: 0 0 0 8px;
    border-left: 1px solid var(--border);
  }
  .toc-item-link {
    font-family: var(--font-mono);
    font-size: 12px;
    padding: 4px 8px;
  }
  .toc-footer {
    margin-top: 16px;
    padding: 12px 8px 0;
    border-top: 1px solid var(--border-soft);
    display: flex;
    gap: 14px;
    font-size: 12px;
  }
  .toc-footer a { color: var(--muted); }
  .toc-footer a:hover { color: var(--ink); }

  .accent-dot {
    display: inline-block;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: var(--domain-accent, var(--accent));
    flex-shrink: 0;
  }

  /* Page Masthead & DuckDB/Polars Highlight Strip */
  .doc-header { margin-bottom: 28px; }
  .doc-header h1 {
    margin: 0 0 8px;
    font-size: 28px;
    font-weight: 700;
    letter-spacing: -0.025em;
    line-height: 1.25;
    color: var(--ink);
  }
  .doc-meta {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--muted);
    margin: 0 0 14px;
  }
  .doc-intro {
    margin: 0;
    max-width: 74ch;
    color: var(--ink-2);
    font-size: 14.5px;
    line-height: 1.75;
  }
  .doc-caveat {
    margin: 12px 0 0;
    padding: 10px 14px;
    max-width: 74ch;
    background: var(--card);
    border: 1px solid var(--border);
    border-left: 3px solid var(--muted);
    border-radius: 8px;
    font-size: 13px;
    color: var(--muted);
    line-height: 1.65;
  }

  .highlights-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 12px;
    margin: 22px 0 28px;
  }
  .highlight-card {
    display: flex;
    flex-direction: column;
    gap: 4px;
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 14px 16px;
    box-shadow: var(--shadow-xs);
    color: inherit;
    text-decoration: none;
    transition: border-color 0.14s ease, transform 0.14s ease;
  }
  .highlight-card:hover {
    border-color: var(--domain-accent, var(--accent));
    transform: translateY(-1px);
    text-decoration: none;
  }
  .highlight-top {
    display: flex;
    align-items: center;
    gap: 7px;
    font-family: var(--font-mono);
    font-size: 11.5px;
    font-weight: 600;
    color: var(--muted);
  }
  .highlight-stat {
    font-family: var(--font-mono);
    font-size: 24px;
    font-weight: 700;
    letter-spacing: -0.02em;
    color: var(--ink);
    font-variant-numeric: tabular-nums;
    line-height: 1.2;
  }
  .highlight-cap { font-size: 12px; color: var(--muted); line-height: 1.45; }

  /* Domain Sections & shadcn-style Elevated Cards */
  .section-block { margin-bottom: 32px; }
  .domain-block { margin-top: 44px; }
  .domain-head {
    display: flex;
    align-items: baseline;
    gap: 10px;
    margin-bottom: 6px;
  }
  .section-block > h2, .domain-head h2 {
    margin: 0;
    font-size: 19px;
    font-weight: 700;
    letter-spacing: -0.015em;
    color: var(--ink);
  }
  .domain-desc {
    margin: 4px 0 18px;
    max-width: 74ch;
    color: var(--muted);
    font-size: 14px;
  }

  .bench-card {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 12px;
    padding: 22px 24px;
    margin-bottom: 18px;
    box-shadow: var(--shadow-xs);
  }
  .card-head {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: 14px;
    padding-bottom: 12px;
    margin-bottom: 14px;
    border-bottom: 1px solid var(--border-soft);
  }
  .card-head h3 {
    margin: 0 0 3px;
    display: inline-flex;
    align-items: center;
    gap: 9px;
    font-size: 16.5px;
    font-weight: 650;
    letter-spacing: -0.01em;
    color: var(--ink);
  }
  .entry-meta {
    font-family: var(--font-mono);
    font-size: 12px;
    color: var(--muted);
  }
  .card-actions { display: flex; align-items: center; gap: 8px; flex-shrink: 0; }
  .btn-ghost {
    display: inline-block;
    padding: 4px 10px;
    border: 1px solid var(--border);
    border-radius: 7px;
    font-size: 12px;
    font-weight: 500;
    color: var(--ink-2);
    background: var(--subtle);
    white-space: nowrap;
  }
  .btn-ghost:hover { border-color: var(--domain-accent, var(--accent)); color: var(--ink); text-decoration: none; }
  .entry-prose {
    margin: 0 0 18px;
    max-width: 74ch;
    color: var(--ink-2);
    font-size: 14px;
    line-height: 1.75;
  }

  /* Subsections, Observable-Plot SVG Charts & ClickBench Tables */
  .sub-section { margin: 18px 0 22px; }
  .sub-section:last-of-type { margin-bottom: 8px; }
  .sub-section > h4 {
    margin: 0 0 10px;
    font-size: 13.5px;
    font-weight: 600;
    color: var(--ink);
  }
  figure.chart {
    margin: 6px 0 14px;
    padding: 14px 16px;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    border-radius: 9px;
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
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  .chart-hint { font-size: 11.5px; color: var(--muted); }
  .svg-grid { stroke: var(--chart-grid); stroke-width: 1; }
  .svg-grid-strong { stroke: var(--chart-grid-strong); stroke-width: 1; }
  .svg-label { fill: var(--ink-2); font-size: 11.5px; font-family: var(--font-mono); }
  .svg-track { fill: var(--bar-track); }
  .svg-bar { fill: var(--bar-muted); }
  .svg-bar-best { fill: var(--domain-accent, var(--accent)); }
  .svg-val { fill: var(--ink-2); font-size: 11.5px; font-family: var(--font-mono); }
  .svg-val-best { fill: var(--ink); font-size: 11.5px; font-weight: 600; font-family: var(--font-mono); }
  .svg-ratio { fill: var(--muted); font-size: 11px; font-family: var(--font-mono); }
  .svg-ratio-best { fill: var(--domain-accent, var(--accent)); font-size: 11px; font-weight: 600; font-family: var(--font-mono); }
  .svg-trend-line { stroke: var(--accent); stroke-width: 2; stroke-linecap: round; stroke-linejoin: round; }
  .svg-trend-area { fill: var(--accent-soft); }
  .svg-trend-dot { fill: var(--accent); stroke: var(--card); stroke-width: 2; }
  .trend-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin-top: 12px; }

  .explorer-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 8px;
    margin: 10px 0;
    font-size: 12px;
    color: var(--muted);
  }
  .explorer-controls input, .explorer-controls select, .explorer-controls button {
    font-family: var(--font-sans);
    background: var(--card);
    color: var(--ink);
    border: 1px solid var(--border);
    border-radius: 7px;
    padding: 5px 10px;
    font-size: 12.5px;
  }
  .explorer-controls input { min-width: 190px; }
  .explorer-controls button { cursor: pointer; color: var(--ink-2); }
  .explorer-controls button:hover { background: var(--hover); color: var(--ink); }

  .table-wrap {
    width: 100%;
    overflow-x: auto;
    max-height: 440px;
    border: 1px solid var(--border);
    border-radius: 9px;
    margin-bottom: 10px;
  }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; background: var(--card); }
  th, td {
    text-align: left;
    padding: 8px 11px;
    border-bottom: 1px solid var(--border-soft);
    white-space: nowrap;
  }
  td.wrap-cell { white-space: normal; min-width: 220px; max-width: 390px; color: var(--ink-2); }
  td.case-cell {
    font-family: var(--font-mono);
    font-size: 12px;
    font-weight: 600;
    color: var(--ink);
  }
  td.num {
    font-family: var(--font-mono);
    font-size: 12px;
    font-variant-numeric: tabular-nums;
    text-align: right;
    color: var(--ink-2);
  }
  td.cell-bar {
    background-image: linear-gradient(90deg, var(--cell-bar) var(--bar-pct), transparent var(--bar-pct));
    background-repeat: no-repeat;
  }
  td.cell-bar.is-best {
    color: var(--domain-accent, var(--accent));
    font-weight: 700;
  }
  td.bool-cell { font-family: var(--font-mono); font-size: 12px; color: var(--muted); }
  thead th {
    position: sticky;
    top: 0;
    background: var(--table-head);
    backdrop-filter: blur(8px);
    color: var(--muted);
    font-size: 11.5px;
    font-weight: 600;
    z-index: 1;
    border-bottom: 1px solid var(--border);
  }
  thead th.col-primary { color: var(--ink); }
  tbody tr:hover { background: var(--hover); }
  .dir-arrow { color: var(--domain-accent, var(--accent)); font-weight: 700; }

  .cat-tag {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 12px;
    color: var(--ink-2);
    font-weight: 500;
  }

  /* Collapsible Secondary Details */
  .more-sections, .quiet-details {
    margin-top: 12px;
    padding: 9px 13px;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    border-radius: 8px;
    font-size: 12.5px;
    color: var(--ink-2);
  }
  .more-sections > summary, .quiet-details > summary {
    cursor: pointer;
    color: var(--muted);
    font-weight: 500;
    user-select: none;
  }
  .more-sections > summary { color: var(--domain-accent, var(--accent)); font-weight: 600; }
  .more-sections-body { margin-top: 12px; }
  .quiet-details ul { margin: 8px 0 0; padding-left: 18px; color: var(--muted); line-height: 1.65; }
  .quiet-details li { margin-bottom: 3px; }

  .badges { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 14px; }
  .badge {
    background: var(--subtle);
    border: 1px solid var(--border);
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    font-family: var(--font-mono);
    color: var(--ink-2);
  }

  code {
    font-family: var(--font-mono);
    font-size: 12px;
    background: var(--subtle);
    border: 1px solid var(--border-soft);
    padding: 1px 5px;
    border-radius: 5px;
    color: var(--ink);
  }

  .report-footer {
    margin-top: 48px;
    padding-top: 18px;
    border-top: 1px solid var(--border);
    color: var(--muted);
    font-size: 12.5px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 10px;
  }

  @media (max-width: 1080px) {
    .page-layout { grid-template-columns: minmax(0, 1fr); gap: 20px; }
    .toc-sidebar {
      position: static;
      max-height: none;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 12px 14px;
    }
    .highlights-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  }
  @media (max-width: 720px) {
    .topbar-chip, .topbar-nav { display: none; }
    .trend-grid, .highlights-grid { grid-template-columns: 1fr; }
    .bench-card { padding: 16px 16px; }
    .card-head { flex-direction: column; gap: 8px; }
  }
  @media print {
    .topbar, .toc-sidebar, .explorer-controls, .btn-ghost { display: none !important; }
    .page-layout { display: block; padding: 0; }
    .bench-card { box-shadow: none; break-inside: avoid; }
    .table-wrap { max-height: none; overflow: visible; }
  }
`;

const ENHANCE_UI_JS = `(() => {
  'use strict';
  // 1. Light / Dark theme switcher with system preference + localStorage persistence.
  const root = document.documentElement;
  const themeBtn = document.querySelector('[data-theme-toggle]');
  const syncBtn = () => {
    if (!themeBtn) return;
    const isDark = root.dataset.theme === 'dark';
    themeBtn.textContent = isDark ? '☀ 浅色' : '☾ 深色';
    themeBtn.setAttribute('aria-pressed', String(isDark));
  };
  let saved = null;
  try { saved = localStorage.getItem('xlab-dashboard-theme'); } catch {}
  if (saved === 'dark' || saved === 'light') {
    root.dataset.theme = saved;
  } else if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    root.dataset.theme = 'dark';
  } else {
    root.dataset.theme = 'light';
  }
  syncBtn();
  themeBtn?.addEventListener('click', () => {
    root.dataset.theme = root.dataset.theme === 'dark' ? 'light' : 'dark';
    try { localStorage.setItem('xlab-dashboard-theme', root.dataset.theme); } catch {}
    syncBtn();
  });

  // 2. Sidebar quick filter.
  const tocFilter = document.querySelector('[data-toc-filter]');
  const tocItems = Array.from(document.querySelectorAll('.toc-sidebar .toc-sublist > li'));
  tocFilter?.addEventListener('input', () => {
    const q = (tocFilter.value || '').trim().toLocaleLowerCase();
    for (const li of tocItems) {
      li.hidden = q.length > 0 && !(li.textContent || '').toLocaleLowerCase().includes(q);
    }
  });

  // 3. Scrollspy active-section indicator.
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
<html lang="zh-CN" data-theme="light">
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
  const highlightCards: string[] = [];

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
        `<tr data-domain="${escapeHtml(domain.id)}" data-runs="${track.runs.length}" data-search="${escapeHtml(searchStr)}" data-accent="${escapeHtml(domain.accentKey)}">` +
          `<td class="case-cell"><a href="#${escapeHtml(track.anchorId)}">${escapeHtml(track.lab)}</a></td>` +
          `<td><span class="cat-tag"><span class="accent-dot"></span>${escapeHtml(domain.badge)}</span></td>` +
          `<td><code>${escapeHtml(primary)}</code></td>` +
          `<td class="wrap-cell">${escapeHtml(brief)}</td>` +
          `<td class="num">${track.runs.length}</td>` +
          `<td><code>${escapeHtml(shaShort)}</code></td>` +
          `<td><code>${escapeHtml(hostTag)}</code></td>` +
          `</tr>`,
      );

      if (narrative?.highlight !== undefined && highlightCards.length < 4) {
        highlightCards.push(
          `<a class="highlight-card" data-accent="${escapeHtml(domain.accentKey)}" href="#${escapeHtml(track.anchorId)}">` +
            `<span class="highlight-top"><span class="accent-dot"></span>${escapeHtml(track.lab)}</span>` +
            `<span class="highlight-stat">${escapeHtml(narrative.highlight.stat)}</span>` +
            `<span class="highlight-cap">${escapeHtml(narrative.highlight.caption)}</span>` +
            `</a>`,
        );
      }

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
      return `<li class="toc-group" data-accent="${escapeHtml(domain.accentKey)}"><a class="toc-link toc-domain-link" href="#domain-${escapeHtml(domain.id)}"><span class="accent-dot"></span>${escapeHtml(domain.title)}</a><ul class="toc-sublist">${itemsHtml}</ul></li>`;
    })
    .join("");

  const tocSidebarHtml = `<aside class="toc-sidebar" aria-label="目录">
  <details class="toc-drawer" open>
    <summary>On This Page</summary>
    <input class="toc-filter" type="search" data-toc-filter placeholder="筛选实验..." aria-label="筛选目录" />
    <nav aria-label="章节导航">
      <ul class="toc-list">
        <li><a class="toc-link" href="#intro">环境与说明</a></li>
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
      return `<section class="domain-block" data-accent="${escapeHtml(domain.accentKey)}" id="domain-${escapeHtml(domain.id)}"><div class="domain-head"><span class="accent-dot"></span><h2>${escapeHtml(domain.title)}</h2></div><p class="domain-desc">${escapeHtml(domain.description)}</p>${entriesHtml}</section>`;
    })
    .join("");

  const highlightsHtml =
    highlightCards.length > 0
      ? `<section class="highlights-grid" aria-label="关键提速">${highlightCards.join("")}</section>`
      : "";

  const trendsBlockHtml =
    trendCharts.length > 0
      ? `<section class="section-block" id="trends"><h2>历史趋势</h2><p class="domain-desc">同一轨道累积 2 次及以上快照时的指标走势。</p><div class="trend-grid">${trendCharts.join("")}</div></section>`
      : "";

  const reportUiJs = loadSharedReportUiJs();
  const combinedJs = [reportUiJs, ENHANCE_UI_JS].filter((s) => s.length > 0).join("\n");
  const inlineScript = combinedJs.length > 0 ? `<script>\n${combinedJs}\n</script>` : "";

  const brandIcon = `<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><path d="M14 17.5h7M17.5 14v7" /></svg>`;

  return `<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab 本机基准记录</title>
<style>${BASE_STYLES}</style>
</head>
<body id="top">
<header class="topbar">
  <div class="topbar-inner">
    <a class="brand" href="#top">${brandIcon}<span>xlab</span><span class="brand-sep">/</span><span class="brand-sub">Benchmarks</span></a>
    <div class="topbar-right">
      <span class="topbar-chip">${escapeHtml(formatShortCpu(host.cpu))} · ${tracks.length} tracks</span>
      <nav class="topbar-nav" aria-label="文档链接">
        <a href="DASHBOARD.md">Markdown</a>
        <a href="ROADMAP.md">Roadmap</a>
        <a href="CHANGELOG.md">Changelog</a>
      </nav>
      <button type="button" class="theme-btn" data-theme-toggle aria-pressed="false">☾ 深色</button>
    </div>
  </div>
</header>
<div class="page-layout">
${tocSidebarHtml}
<main class="page-content">
  <header class="doc-header" id="intro">
    <h1>xlab 本机基准记录</h1>
    <p class="doc-meta">${escapeHtml(host.cpu)} · ${escapeHtml(host.os)} · 指纹 ${escapeHtml(host.fingerprint)} · 更新于 ${escapeHtml(host.latestTimestamp)} · ${tracks.length} 项实验 / ${reports.length} 份快照</p>
    <p class="doc-intro">汇总 <code>labs/</code> 下目前能在本机跑通的 ${tracks.length} 项基准，按主题分成四个部分。每项展开最新快照和最关键的几组场景，条形图右侧直接标出相对最优项的倍率，表格主指标列带比例底条。</p>
    <p class="doc-caveat">硬件与口径：这台机器没有 GPU，系统为 Linux 4.19 / glibc 2.17 / GCC 9.2.1，数值只做同机纵向对照（跨机请先核对指纹）。表头 <code>↓</code> 越低越好，<code>↑</code> 越高越好；需现代内核、CUDA 或 Apple Silicon 的实验见 <a href="ROADMAP.md">ROADMAP.md</a>。</p>
  </header>

  ${highlightsHtml}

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
    <span>由 <code>python3 tools/lab.py dashboard</code> 生成 · <code>bench-report-v1.1</code></span>
    <span><a href="DASHBOARD.md">Markdown</a> · <a href="ROADMAP.md">Roadmap</a> · <a href="CHANGELOG.md">Changelog</a></span>
  </footer>
</main>
</div>
${inlineScript}
</body>
</html>
`;
}
