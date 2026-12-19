/**
 * Pure Markdown and self-contained HTML renderers for normalized xlab benchmark reports
 * and multi-lab longitudinal catalogs.
 *
 * All dynamic text is escaped prior to interpolation so untrusted labels cannot inject markup.
 */

import { existsSync, readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import type { MetricRow, NormalizedReport } from "./loader.ts";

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
  return readFileSync(candidate, "utf8");
}

export function renderMarkdown(reports: readonly NormalizedReport[]): string {
  const lines: string[] = ["# xlab Benchmark Report Summary", ""];
  if (reports.length === 0) {
    lines.push("No JSON reports found.");
    return lines.join("\n") + "\n";
  }

  for (const report of reports) {
    lines.push(`## ${report.title}`);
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
    lines.push("");

    for (const section of report.sections) {
      lines.push(`### ${section.heading}`);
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
  }
  return lines.join("\n");
}

function renderBarSvg(rows: readonly MetricRow[], metricKey: string): string {
  const points = rows
    .map((r) => ({ label: r.label, val: r.metrics[metricKey] }))
    .filter((p): p is { label: string; val: number } => isChartableNumber(p.val));
  if (points.length === 0) return "";

  const maxVal = Math.max(...points.map((p) => p.val), 1);
  const longestLabel = Math.max(...points.map((p) => p.label.length), 8);
  const labelW = Math.min(280, Math.max(150, longestLabel * 7 + 16));
  const barMaxW = 300;
  const viewW = labelW + barMaxW + 90;
  const rowH = 28;
  const height = points.length * rowH + 16;
  const maxChars = Math.floor((labelW - 12) / 7);

  const bars = points
    .map((p, i) => {
      const y = i * rowH + 8;
      const w = Math.max(2, Math.round((p.val / maxVal) * barMaxW));
      const shownLabel =
        p.label.length > maxChars ? `${p.label.slice(0, Math.max(4, maxChars - 3))}...` : p.label;
      return [
        `<text x="0" y="${y + 15}" fill="#cbd5e1" font-size="12">${escapeHtml(shownLabel)}</text>`,
        `<rect x="${labelW}" y="${y + 3}" width="${w}" height="16" rx="4" fill="#38bdf8" />`,
        `<text x="${labelW + w + 8}" y="${y + 15}" fill="#e2e8f0" font-size="12">${p.val}</text>`,
      ].join("");
    })
    .join("");

  return `<div class="chart"><div class="chart-title">${escapeHtml(metricKey)}</div><svg width="100%" viewBox="0 0 ${viewW} ${height}">${bars}</svg></div>`;
}

function renderTrendSvg(
  title: string,
  points: ReadonlyArray<{ readonly label: string; readonly value: number }>,
): string {
  if (points.length < 2) return "";
  const width = 560;
  const height = 130;
  const padL = 48;
  const padR = 20;
  const padT = 16;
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
        `<circle cx="${c.x.toFixed(1)}" cy="${c.y.toFixed(1)}" r="3.5" fill="#38bdf8" />` +
        `<text x="${c.x.toFixed(1)}" y="${height - 8}" text-anchor="middle" fill="#94a3b8" font-size="10">${escapeHtml(c.label)}</text>`,
    )
    .join("");

  return `<div class="chart"><div class="chart-title">Trend: ${escapeHtml(title)}</div><svg width="100%" viewBox="0 0 ${width} ${height}"><text x="4" y="${padT + 8}" fill="#94a3b8" font-size="10">${maxVal.toFixed(2)}</text><text x="4" y="${padT + plotH}" fill="#94a3b8" font-size="10">${minVal.toFixed(2)}</text><polyline fill="none" stroke="#38bdf8" stroke-width="2" points="${polyline}" />${dots}</svg></div>`;
}

function renderReportCardHtml(report: NormalizedReport, cardIdx: number): string {
  const badges = Object.entries(report.summary)
    .map(
      ([k, v]) =>
        `<span class="badge"><strong>${escapeHtml(k)}:</strong> ${escapeHtml(String(v))}</span>`,
    )
    .join("");

  const metaBits = [report.sourceFile, report.lab];
  if (report.suite !== undefined) metaBits.push(`suite=${report.suite}`);
  if (report.generatedAt !== undefined) metaBits.push(report.generatedAt);
  if (report.run?.run_id !== undefined) metaBits.push(`run=${report.run.run_id}`);

  const notesHtml =
    report.notes !== undefined && report.notes.length > 0
      ? `<details class="meta-details"><summary>Notes (${report.notes.length})</summary><ul>${report.notes.map((n) => `<li>${escapeHtml(n)}</li>`).join("")}</ul></details>`
      : "";

  const artifactsHtml =
    report.artifacts !== undefined && report.artifacts.length > 0
      ? `<details class="meta-details"><summary>Artifacts (${report.artifacts.length})</summary><ul>${report.artifacts.map((a) => `<li><code>${escapeHtml(a.kind)}</code>: <code>${escapeHtml(a.path)}</code>${a.sha256 !== undefined ? ` (sha256: <code>${escapeHtml(a.sha256.slice(0, 12))}</code>)` : ""}</li>`).join("")}</ul></details>`
      : "";

  const sectionsHtml = report.sections
    .map((sec, secIdx) => {
      const cols = collectColumns(sec.rows);
      const firstNumericCol = cols.find((c) => sec.rows.some((r) => isChartableNumber(r.metrics[c])));
      const chart = firstNumericCol !== undefined ? renderBarSvg(sec.rows, firstNumericCol) : "";
      const headCells = [
        `<th data-sort-col="0" data-sort-type="text">Case</th>`,
        ...cols.map((c, idx) => {
          const numeric = sec.rows.some((r) => typeof r.metrics[c] === "number");
          return `<th data-sort-col="${idx + 1}" data-sort-type="${numeric ? "num" : "text"}">${escapeHtml(c)}</th>`;
        }),
      ].join("");
      const bodyRows = sec.rows
        .map((r) => {
          const cells = [
            `<td>${escapeHtml(r.label)}</td>`,
            ...cols.map((c) => `<td>${escapeHtml(String(r.metrics[c] ?? "-"))}</td>`),
          ].join("");
          return `<tr data-row data-search="${escapeHtml(`${r.label} ${Object.values(r.metrics).join(" ")}`.toLowerCase())}">${cells}</tr>`;
        })
        .join("");
      const tableId = `tbl-${cardIdx}-${secIdx}`;
      return `<section data-report-explorer data-table-id="${tableId}"><h3>${escapeHtml(sec.heading)}</h3>${chart}<div class="explorer-controls"><input type="search" data-search-input placeholder="Filter rows..." /> <span class="count" data-visible-count>${sec.rows.length} / ${sec.rows.length}</span></div><table id="${tableId}"><thead><tr>${headCells}</tr></thead><tbody>${bodyRows}</tbody></table></section>`;
    })
    .join("");

  return `<article class="card"><h2>${escapeHtml(report.title)}</h2><div class="meta">${escapeHtml(metaBits.join(" · "))}</div><div class="badges">${badges}</div>${notesHtml}${artifactsHtml}${sectionsHtml}</article>`;
}

const BASE_STYLES = `
  body { margin: 0; font-family: ui-sans-serif, system-ui, sans-serif; background: #0f172a; color: #e2e8f0; }
  main { max-width: 1120px; margin: 0 auto; padding: 32px 20px; }
  h1 { margin: 0 0 8px; font-size: 26px; }
  .subtitle { color: #94a3b8; margin-bottom: 24px; }
  .card { background: #1e293b; border: 1px solid #334155; border-radius: 12px; padding: 20px; margin-bottom: 24px; }
  .meta { color: #94a3b8; font-size: 13px; margin-bottom: 12px; }
  .badges { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }
  .badge { background: #0f172a; border: 1px solid #334155; border-radius: 999px; padding: 4px 10px; font-size: 12px; }
  .meta-details { background: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 8px 12px; margin-bottom: 10px; font-size: 13px; }
  .meta-details summary { cursor: pointer; color: #94a3b8; }
  .chart { background: #0f172a; border-radius: 8px; padding: 12px; margin: 10px 0 14px; }
  .chart-title { color: #94a3b8; font-size: 12px; margin-bottom: 6px; }
  .explorer-controls { display: flex; align-items: center; gap: 10px; margin: 6px 0 8px; font-size: 12px; color: #94a3b8; }
  .explorer-controls input { background: #0f172a; color: #e2e8f0; border: 1px solid #334155; border-radius: 6px; padding: 4px 8px; font-size: 12px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; margin-bottom: 16px; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #334155; }
  th { color: #94a3b8; font-weight: 600; cursor: pointer; }
`;

export function renderHtml(reports: readonly NormalizedReport[]): string {
  const cards = reports.map((r, idx) => renderReportCardHtml(r, idx)).join("");
  const reportUiJs = loadSharedReportUiJs();
  const inlineScript = reportUiJs.length > 0 ? `<script>\n${reportUiJs}\n</script>` : "";

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab Benchmark Report Viewer</title>
<style>${BASE_STYLES}</style>
</head>
<body>
<main>
  <h1>xlab Benchmark Report Viewer</h1>
  <div class="subtitle">Generated offline from ${reports.length} JSON report(s)</div>
  ${cards || "<p>No reports loaded.</p>"}
</main>
${inlineScript}
</body>
</html>
`;
}

function groupByLabSuite(reports: readonly NormalizedReport[]): Map<string, NormalizedReport[]> {
  const groups = new Map<string, NormalizedReport[]>();
  for (const report of reports) {
    const key = `${report.lab}::${report.suite ?? "default"}`;
    const list = groups.get(key) ?? [];
    list.push(report);
    groups.set(key, list);
  }
  for (const list of groups.values()) {
    list.sort((a, b) => (a.generatedAt ?? a.sourceFile).localeCompare(b.generatedAt ?? b.sourceFile));
  }
  return groups;
}

export function renderCatalogMarkdown(reports: readonly NormalizedReport[]): string {
  const groups = groupByLabSuite(reports);
  const lines: string[] = [
    "# xlab Cross-Lab Benchmark Catalog",
    "",
    `Total discovered reports: **${reports.length}** across **${groups.size}** lab/suite tracks.`,
    "",
    "| Lab | Suite | Runs | Latest Timestamp | Latest Git SHA | Host Fingerprint | Primary Metric |",
    "| --- | --- | ---: | --- | --- | --- | --- |",
  ];
  for (const [, list] of [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
    const latest = list[list.length - 1];
    if (latest === undefined) continue;
    const fp =
      typeof latest.env?.["host_fingerprint"] === "string"
        ? latest.env["host_fingerprint"]
        : latest.env?.cpu ?? "-";
    const firstRow = latest.sections[0]?.rows[0];
    const primary =
      firstRow !== undefined
        ? Object.entries(firstRow.metrics)
            .filter(([, v]) => typeof v === "number")
            .slice(0, 2)
            .map(([k, v]) => `${k}=${v}`)
            .join(", ") || "-"
        : "-";
    lines.push(
      `| ${escapeMarkdownCell(latest.lab)} | ${escapeMarkdownCell(latest.suite ?? "default")} | ${list.length} | ${escapeMarkdownCell(latest.generatedAt ?? "-")} | ${escapeMarkdownCell(latest.env?.git_sha ?? "-")} | ${escapeMarkdownCell(fp)} | ${escapeMarkdownCell(primary)} |`,
    );
  }
  lines.push("");
  return lines.join("\n") + renderMarkdown(reports);
}

export function renderCatalogHtml(reports: readonly NormalizedReport[]): string {
  const groups = groupByLabSuite(reports);
  const overviewRows: string[] = [];
  const trendCharts: string[] = [];

  for (const [, list] of [...groups.entries()].sort((a, b) => a[0].localeCompare(b[0]))) {
    const latest = list[list.length - 1];
    if (latest === undefined) continue;
    const fp =
      typeof latest.env?.["host_fingerprint"] === "string"
        ? latest.env["host_fingerprint"]
        : latest.env?.cpu ?? "-";
    overviewRows.push(
      `<tr><td><strong>${escapeHtml(latest.lab)}</strong></td><td>${escapeHtml(latest.suite ?? "default")}</td><td>${list.length}</td><td>${escapeHtml(latest.generatedAt ?? "-")}</td><td><code>${escapeHtml((latest.env?.git_sha ?? "-").slice(0, 10))}</code></td><td><code>${escapeHtml(fp)}</code></td></tr>`,
    );

    const firstMetric = latest.sections[0]?.rows[0]
      ? Object.entries(latest.sections[0].rows[0].metrics).find(([, v]) => isChartableNumber(v))
      : undefined;
    if (list.length >= 2 && firstMetric !== undefined) {
      const [metricKey] = firstMetric;
      const pts: Array<{ label: string; value: number }> = [];
      for (const item of list) {
        const val = item.sections[0]?.rows[0]?.metrics[metricKey];
        if (isChartableNumber(val)) {
          const shortSha = (item.env?.git_sha ?? item.sourceFile).slice(0, 7);
          pts.push({ label: shortSha, value: val });
        }
      }
      const svg = renderTrendSvg(`${latest.lab} (${latest.suite ?? "default"}) · ${metricKey}`, pts);
      if (svg.length > 0) trendCharts.push(svg);
    }
  }

  const cards = reports.map((r, idx) => renderReportCardHtml(r, idx)).join("");
  const reportUiJs = loadSharedReportUiJs();
  const inlineScript = reportUiJs.length > 0 ? `<script>\n${reportUiJs}\n</script>` : "";

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab Cross-Lab Benchmark Dashboard</title>
<style>${BASE_STYLES}</style>
</head>
<body>
<main>
  <h1>xlab Cross-Lab Benchmark Dashboard</h1>
  <div class="subtitle">Offline catalog across ${groups.size} track(s) and ${reports.length} report(s)</div>
  <article class="card">
    <h2>Overview</h2>
    <table>
      <thead><tr><th>Lab</th><th>Suite</th><th>Runs</th><th>Latest Timestamp</th><th>Git SHA</th><th>Host</th></tr></thead>
      <tbody>${overviewRows.join("") || '<tr><td colspan="6">No bench-report JSON files discovered.</td></tr>'}</tbody>
    </table>
    ${trendCharts.join("")}
  </article>
  ${cards}
</main>
${inlineScript}
</body>
</html>
`;
}
