/**
 * Pure Markdown and self-contained HTML renderers for normalized xlab benchmark reports
 * and multi-lab longitudinal catalogs.
 *
 * Uses the shared Anthropic warm-paper editorial theme from `./theme.ts`.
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
import {
  ENHANCE_UI_JS,
  PAPER_THEME_CSS,
  escapeHtml,
  renderFooterHtml,
  renderTopbarHtml,
} from "./theme.ts";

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
  const labelW = Math.min(268, Math.max(160, longestLabel * 9.0 + 18));
  const barMaxW = 265;
  const valColW = 185;
  const viewW = Math.round(labelW + barMaxW + valColW);
  const rowH = 42;
  const padT = 8;
  const height = points.length * rowH + padT + 10;
  const maxChars = Math.floor((labelW - 14) / 9.0);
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

  const gridLines = [0, 0.25, 0.5, 0.75, 1]
    .map((frac) => {
      const gx = (labelW + frac * barMaxW).toFixed(1);
      return `<line x1="${gx}" y1="${padT}" x2="${gx}" y2="${height - 10}" class="svg-grid" />`;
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
        `<text x="0" y="${y + 22}" class="svg-label">${escapeHtml(shownLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 6}" width="${barMaxW}" height="20" rx="4" class="svg-track" />`,
        `<rect x="${labelW}" y="${y + 6}" width="${w}" height="20" rx="4" class="${isBest ? "svg-bar-best" : "svg-bar"}" />`,
        `<text x="${labelW + barMaxW + 12}" y="${y + 22}" class="${isBest ? "svg-val-best" : "svg-val"}">${escapeHtml(valText)}${ratioSpan}</text>`,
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
  const width = 460;
  const height = 176;
  const padL = 74;
  const padR = 32;
  const padT = 28;
  const padB = 34;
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
        `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="4.8" class="svg-trend-dot" />` +
        `<text x="${c.x.toFixed(1)}" y="${(c.y - 11).toFixed(1)}" text-anchor="middle" class="svg-val-best" font-size="14">${escapeHtml(formatDisplayNumber(c.value))}</text>` +
        `<text x="${c.x.toFixed(1)}" y="${height - 8}" text-anchor="middle" class="svg-ratio" font-size="13.5">${escapeHtml(c.label)}</text>`,
    )
    .join("");

  return `<figure class="chart trend-card"><figcaption class="chart-head"><div class="chart-title">Trend: ${escapeHtml(title)}</div><span class="chart-hint">${points.length} 次记录</span></figcaption><svg width="100%" viewBox="0 0 ${width} ${height}" role="img" aria-label="Trend ${escapeHtml(title)}"><line x1="${padL}" y1="${padT}" x2="${width - padR}" y2="${padT}" class="svg-grid" /><line x1="${padL}" y1="${padT + plotH}" x2="${width - padR}" y2="${padT + plotH}" class="svg-grid-strong" /><polygon points="${areaPoints}" class="svg-trend-area" /><text x="4" y="${padT + 5}" class="svg-ratio" font-size="13">${escapeHtml(formatDisplayNumber(maxVal))}</text><text x="4" y="${padT + plotH}" class="svg-ratio" font-size="13">${escapeHtml(formatDisplayNumber(minVal))}</text><polyline fill="none" class="svg-trend-line" points="${polyline}" />${dots}</svg></figure>`;
}

function renderSectionHtml(
  sec: { readonly heading: string; readonly rows: readonly MetricRow[] },
  report: NormalizedReport,
  cardIdx: number,
  secIdx: number,
  catalogMode = false,
  includeChart = true,
): string {
  const cols = collectColumns(sec.rows);
  const narrative = getLabNarrative(report.lab);
  const primaryCol = selectPrimaryMetricKey(
    sec.rows,
    report.metricSpecs,
    secIdx === 0 ? narrative?.focusMetric : undefined,
  );
  const chart =
    includeChart && primaryCol !== undefined && sec.rows.length > 0
      ? renderBarSvg(sec.rows, primaryCol, report.metricSpecs)
      : "";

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
    headHtml = `<div class="card-head"><div><h3><span class="accent-dot"></span>${escapeHtml(displayTitle)}</h3><div class="entry-meta">${escapeHtml(bits.join(" · "))}</div></div></div>`;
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
  const maxCatalogSections = catalogMode ? 8 : Number.POSITIVE_INFINITY;
  const orderedSections = [...report.sections];
  if (
    catalogMode &&
    orderedSections.length > maxCatalogSections &&
    narrative?.focusSection !== undefined
  ) {
    const focusNeedle = narrative.focusSection.toLowerCase();
    const capNeedle = focusNeedle.match(/capacity=\d+/)?.[0];
    orderedSections.sort((a, b) => {
      const aLow = a.heading.toLowerCase();
      const bLow = b.heading.toLowerCase();
      const aScore =
        (aLow.includes(focusNeedle) ? 2 : 0) + (capNeedle && aLow.includes(capNeedle) ? 1 : 0);
      const bScore =
        (bLow.includes(focusNeedle) ? 2 : 0) + (capNeedle && bLow.includes(capNeedle) ? 1 : 0);
      return bScore - aScore;
    });
  } else if (narrative?.focusSection !== undefined && orderedSections.length > collapseAfter) {
    const focusIdx = orderedSections.findIndex((s) =>
      s.heading.toLowerCase().includes(narrative.focusSection!.toLowerCase()),
    );
    if (focusIdx > 0) {
      const [promoted] = orderedSections.splice(focusIdx, 1);
      if (promoted !== undefined) orderedSections.unshift(promoted);
    }
  }
  const visibleSections = orderedSections.slice(0, maxCatalogSections);
  const omittedSectionCount = orderedSections.length - visibleSections.length;
  const openSections = visibleSections.slice(
    0,
    visibleSections.length > collapseAfter + 1 ? collapseAfter : visibleSections.length,
  );
  const foldedSections = visibleSections.slice(openSections.length);

  const openHtml = openSections
    .map((sec, secIdx) => renderSectionHtml(sec, report, cardIdx, secIdx, catalogMode, true))
    .join("");
  const omittedNoteHtml =
    omittedSectionCount > 0
      ? `<p class="entry-prose">其余 ${omittedSectionCount} 组多容量/参数变体场景未内联到总览页，完整矩阵与机制分析见 <code>${escapeHtml(narrative?.resultsDoc ?? "RESULTS.md")}</code>。</p>`
      : "";
  const foldedHtml =
    foldedSections.length > 0 || omittedSectionCount > 0
      ? `<details class="more-sections"><summary>展开其余 ${foldedSections.length} 组代表场景（共 ${report.sections.length} 组）</summary><div class="more-sections-body">${foldedSections.map((sec, idx) => renderSectionHtml(sec, report, cardIdx, openSections.length + idx, catalogMode, false)).join("")}${omittedNoteHtml}</div></details>`
      : "";

  const idAttr = options.anchorId ? ` id="${escapeHtml(options.anchorId)}"` : "";
  return `<article class="bench-card report-item" data-accent="${escapeHtml(domain.accentKey)}"${idAttr}>${headHtml}${proseHtml}${badgesHtml}${openHtml}${foldedHtml}${provenanceHtml}</article>`;
}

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
<style>${PAPER_THEME_CSS}</style>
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

  const lines: string[] = [
    "# xlab Cross-Lab Benchmark Catalog",
    "",
    `> 运行环境：\`${host.cpu}\` · \`${host.os}\` · 指纹 \`${host.fingerprint}\` · 更新于 ${host.latestTimestamp}（共 ${tracks.length} 项实验，${reports.length} 份快照）。`,
    "",
    "| 实验 | 分类 | 代表指标 | 要点 | 快照 | 提交 / 指纹 |",
    "| --- | --- | --- | --- | ---: | --- |",
  ];

  for (const domain of activeDomains) {
    const domainTracks = tracks.filter((t) => t.domainId === domain.id);
    for (const track of domainTracks) {
      const narrative = getLabNarrative(track.lab);
      const primary = formatPrimarySnapshot(track.latest);
      const hostTag = formatHostTag(track.latest.env);
      const shaShort = (track.latest.env?.git_sha ?? "—").slice(0, 8);
      const brief = narrative?.brief ?? track.latest.title;
      lines.push(
        `| \`${escapeMarkdownCell(track.lab)}\` | ${escapeMarkdownCell(domain.badge)} | \`${escapeMarkdownCell(primary)}\` | ${escapeMarkdownCell(brief)} | ${track.runs.length} | \`${escapeMarkdownCell(shaShort)}\` / \`${escapeMarkdownCell(hostTag)}\` |`,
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
    <summary>目录</summary>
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
      <a href="ROADMAP.html">路线图</a>
      <a href="CHANGELOG.html">变更记录</a>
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

  const topbar = renderTopbarHtml("dashboard", `${formatShortCpu(host.cpu)} · ${tracks.length} tracks`);
  const footer = renderFooterHtml("由 <code>python3 tools/lab.py dashboard</code> 生成 · <code>bench-report-v1.1</code>");

  return `<!doctype html>
<html lang="zh-CN" data-theme="light">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab 本机基准记录</title>
<style>${PAPER_THEME_CSS}</style>
</head>
<body id="top">
${topbar}
<div class="page-layout">
${tocSidebarHtml}
<main class="page-content">
  <header class="doc-header" id="intro">
    <h1>xlab 本机基准记录</h1>
    <p class="doc-meta">${escapeHtml(host.cpu)} · ${escapeHtml(host.os)} · 指纹 ${escapeHtml(host.fingerprint)} · 更新于 ${escapeHtml(host.latestTimestamp)} · ${tracks.length} 项实验 / ${reports.length} 份快照</p>
    <p class="doc-intro">汇总 <code>labs/</code> 下目前能在本机跑通的 ${tracks.length} 项基准，按主题分成四个部分。每项展开最新快照和最关键的几组场景，条形图右侧标出相对最优项的倍率，表格主指标列带比例底条。</p>
    <p class="doc-caveat">硬件与口径：这台机器没有 GPU，系统为 Linux 4.19 / glibc 2.17 / GCC 9.2.1，数值只做同机纵向对照（跨机请先核对指纹）。表头 <code>↓</code> 越低越好，<code>↑</code> 越高越好；需现代内核、CUDA 或 Apple Silicon 的实验见 <a href="ROADMAP.html">路线图</a>，完整迭代记录见 <a href="CHANGELOG.html">变更记录</a>。</p>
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
  ${footer}
</main>
</div>
${inlineScript}
</body>
</html>
`;
}
