/**
 * Direction-aware regression diff engine and formatters for normalized xlab benchmark reports.
 */

import type { BenchMetricSpec, NormalizedReport } from "./loader.ts";

export type MetricDirection = "lower_is_better" | "higher_is_better" | "info";
export type DeltaStatus = "improved" | "unchanged" | "warn" | "regressed" | "info";
export type OverallDiffStatus = "OK" | "WARN" | "REGRESS";

export interface MetricDelta {
  readonly section: string;
  readonly label: string;
  readonly metric: string;
  readonly baseline: number;
  readonly candidate: number;
  readonly delta: number;
  readonly deltaPct: number | null;
  readonly direction: MetricDirection;
  readonly status: DeltaStatus;
  readonly warnPct: number;
  readonly failPct: number;
}

export interface DiffReport {
  readonly lab: string;
  readonly baselineSource: string;
  readonly candidateSource: string;
  readonly baselineGitSha: string;
  readonly candidateGitSha: string;
  readonly baselineHost: string;
  readonly candidateHost: string;
  readonly hostMismatch: boolean;
  readonly status: OverallDiffStatus;
  readonly deltas: readonly MetricDelta[];
  readonly counts: Readonly<Record<DeltaStatus, number>>;
  readonly notes: readonly string[];
}

export interface DiffOptions {
  readonly warnPct?: number;
  readonly failPct?: number;
  readonly ignoreHostMismatch?: boolean;
}

const LOWER_IS_BETTER_TOKENS = [
  "_ns",
  "_us",
  "_ms",
  "_sec",
  "ns_per_op",
  "latency",
  "time",
  "duration",
  "bytes",
  "rss",
  "pss",
  "mem",
  "error",
  "miss",
  "drop",
  "probe",
  "rehash",
  "alloc",
  "cost",
  "spread_pct",
  "cv_pct",
  "iqr",
  "frag",
];

const HIGHER_IS_BETTER_TOKENS = [
  "ops_per_sec",
  "mops",
  "qps",
  "rps",
  "tps",
  "tok_s",
  "tokens_per_second",
  "throughput",
  "hit_rate",
  "hit_ratio",
  "gb_s",
  "gflops",
  "tflops",
  "speedup",
  "goodput",
  "accuracy",
  "pass_rate",
  "recall",
  "fairness",
];

function inferDirection(
  metricKey: string,
  specs: Readonly<Record<string, BenchMetricSpec>>,
): MetricDirection {
  const spec = specs[metricKey];
  if (spec !== undefined) return spec.direction;
  const low = metricKey.toLowerCase();
  if (HIGHER_IS_BETTER_TOKENS.some((tok) => low.includes(tok))) return "higher_is_better";
  if (LOWER_IS_BETTER_TOKENS.some((tok) => low.includes(tok))) return "lower_is_better";
  return "info";
}

function hostKey(report: NormalizedReport): string {
  const env = report.env;
  if (env !== undefined) {
    const fp = env["host_fingerprint"];
    if (typeof fp === "string" && fp.trim().length > 0) return fp.trim();
    return `${env.os}|${env.cpu}`;
  }
  return "unknown";
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

export function diffNormalizedReports(
  baseline: NormalizedReport,
  candidate: NormalizedReport,
  options?: DiffOptions,
): DiffReport {
  const defaultWarn = options?.warnPct ?? 5.0;
  const defaultFail = options?.failPct ?? 15.0;
  const ignoreHostMismatch = options?.ignoreHostMismatch === true;

  const baseHost = hostKey(baseline);
  const candHost = hostKey(candidate);
  const hostMismatch = baseHost !== candHost;
  const notes: string[] = [];
  if (baseline.lab !== candidate.lab) {
    notes.push(`lab mismatch: baseline=${baseline.lab} vs candidate=${candidate.lab}`);
  }
  if (hostMismatch) {
    notes.push(
      `host_fingerprint mismatch (${baseHost} vs ${candHost}); cross-host comparison is advisory`,
    );
  }

  const mergedSpecs: Record<string, BenchMetricSpec> = {
    ...(baseline.metricSpecs ?? {}),
    ...(candidate.metricSpecs ?? {}),
  };

  const baseIndex = new Map<string, Readonly<Record<string, string | number | boolean>>>();
  for (const sec of baseline.sections) {
    for (const row of sec.rows) {
      baseIndex.set(`${sec.heading}\u0000${row.label}`, row.metrics);
    }
  }

  const counts: Record<DeltaStatus, number> = {
    improved: 0,
    unchanged: 0,
    warn: 0,
    regressed: 0,
    info: 0,
  };
  const deltas: MetricDelta[] = [];

  for (const sec of candidate.sections) {
    for (const row of sec.rows) {
      const baseMetrics = baseIndex.get(`${sec.heading}\u0000${row.label}`);
      if (baseMetrics === undefined) continue;
      for (const [metric, candVal] of Object.entries(row.metrics)) {
        const baseVal = baseMetrics[metric];
        if (!isFiniteNumber(baseVal) || !isFiniteNumber(candVal)) continue;
        const delta = candVal - baseVal;
        const deltaPct = Math.abs(baseVal) < 1e-12 ? null : (delta / Math.abs(baseVal)) * 100.0;
        const direction = inferDirection(metric, mergedSpecs);
        const spec = mergedSpecs[metric];
        const warnPct = spec?.warn_pct ?? defaultWarn;
        const failPct = spec?.fail_pct ?? defaultFail;

        let status: DeltaStatus;
        if (direction === "info") {
          status = "info";
        } else if (deltaPct === null) {
          if (Math.abs(delta) < 1e-12) {
            status = "unchanged";
          } else if (
            (direction === "lower_is_better" && delta > 0) ||
            (direction === "higher_is_better" && delta < 0)
          ) {
            status = "regressed";
          } else {
            status = "improved";
          }
        } else {
          const badPct = direction === "lower_is_better" ? deltaPct : -deltaPct;
          if (badPct >= failPct) status = "regressed";
          else if (badPct >= warnPct) status = "warn";
          else if (badPct <= -warnPct) status = "improved";
          else status = "unchanged";
        }

        counts[status] += 1;
        deltas.push({
          section: sec.heading,
          label: row.label,
          metric,
          baseline: baseVal,
          candidate: candVal,
          delta,
          deltaPct,
          direction,
          status,
          warnPct,
          failPct,
        });
      }
    }
  }

  let status: OverallDiffStatus;
  if (hostMismatch && !ignoreHostMismatch) {
    status = "WARN";
  } else if (counts.regressed > 0) {
    status = "REGRESS";
  } else if (counts.warn > 0) {
    status = "WARN";
  } else {
    status = "OK";
  }

  return {
    lab: candidate.lab,
    baselineSource: baseline.sourceFile,
    candidateSource: candidate.sourceFile,
    baselineGitSha: baseline.env?.git_sha ?? "unknown",
    candidateGitSha: candidate.env?.git_sha ?? "unknown",
    baselineHost: baseHost,
    candidateHost: candHost,
    hostMismatch,
    status,
    deltas,
    counts,
    notes,
  };
}

function escapeMd(text: string): string {
  return text.replaceAll("\r\n", " ").replaceAll("\n", " ").replaceAll("|", "\\|");
}

function escapeHtml(text: string): string {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function formatNum(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(3).replace(/\.?0+$/, "");
}

export function renderDiffMarkdown(diff: DiffReport): string {
  const lines: string[] = [
    `# xlab Regression Diff — \`${diff.lab}\` (\`${diff.status}\`)`,
    "",
    `- Baseline: \`${diff.baselineSource}\` (\`git_sha=${diff.baselineGitSha}\`, \`host=${diff.baselineHost}\`)`,
    `- Candidate: \`${diff.candidateSource}\` (\`git_sha=${diff.candidateGitSha}\`, \`host=${diff.candidateHost}\`)`,
    `- Summary: improved=${diff.counts.improved} | unchanged=${diff.counts.unchanged} | warn=${diff.counts.warn} | regressed=${diff.counts.regressed} | info=${diff.counts.info}`,
  ];
  for (const note of diff.notes) {
    lines.push(`- Note: ${escapeMd(note)}`);
  }
  lines.push("");
  lines.push("| Section | Case | Metric | Baseline | Candidate | Delta % | Status |");
  lines.push("| --- | --- | --- | ---: | ---: | ---: | --- |");
  for (const d of diff.deltas) {
    const pct = d.deltaPct === null ? "n/a" : `${d.deltaPct >= 0 ? "+" : ""}${d.deltaPct.toFixed(2)}%`;
    lines.push(
      `| ${escapeMd(d.section)} | ${escapeMd(d.label)} | ${escapeMd(d.metric)} | ${formatNum(d.baseline)} | ${formatNum(d.candidate)} | ${pct} | ${d.status} |`,
    );
  }
  return lines.join("\n") + "\n";
}

function renderDeltaSvg(deltas: readonly MetricDelta[]): string {
  const chartable = deltas.filter((d): d is MetricDelta & { deltaPct: number } => d.deltaPct !== null);
  if (chartable.length === 0) return "";
  const maxAbs = Math.max(...chartable.map((d) => Math.abs(d.deltaPct)), 1);
  const rowH = 26;
  const labelW = 240;
  const halfW = 140;
  const centerX = labelW + halfW + 10;
  const height = chartable.length * rowH + 20;

  const bars = chartable
    .map((d, i) => {
      const y = i * rowH + 10;
      const barW = Math.max(2, Math.round((Math.abs(d.deltaPct) / maxAbs) * halfW));
      const x = d.deltaPct >= 0 ? centerX : centerX - barW;
      const fill =
        d.status === "regressed"
          ? "#ef4444"
          : d.status === "warn"
            ? "#f59e0b"
            : d.status === "improved"
              ? "#22c55e"
              : "#38bdf8";
      const textLabel = `${d.label} · ${d.metric}`;
      const shortLabel = textLabel.length > 34 ? `${textLabel.slice(0, 31)}...` : textLabel;
      const pctText = `${d.deltaPct >= 0 ? "+" : ""}${d.deltaPct.toFixed(1)}%`;
      const tx = d.deltaPct >= 0 ? centerX + barW + 6 : centerX - barW - 44;
      return [
        `<text x="0" y="${y + 14}" fill="#cbd5e1" font-size="11">${escapeHtml(shortLabel)}</text>`,
        `<rect x="${x}" y="${y + 3}" width="${barW}" height="14" rx="3" fill="${fill}" />`,
        `<text x="${tx}" y="${y + 14}" fill="#e2e8f0" font-size="11">${escapeHtml(pctText)}</text>`,
      ].join("");
    })
    .join("");

  return `<div class="chart"><div class="chart-title">Bidirectional Delta % (green=improved, red=regressed, amber=warn)</div><svg width="100%" viewBox="0 0 ${centerX + halfW + 60} ${height}"><line x1="${centerX}" y1="0" x2="${centerX}" y2="${height}" stroke="#475569" stroke-dasharray="3,3" />${bars}</svg></div>`;
}

export function renderDiffHtml(diff: DiffReport): string {
  const statusColor =
    diff.status === "REGRESS" ? "#ef4444" : diff.status === "WARN" ? "#f59e0b" : "#22c55e";
  const notesHtml = diff.notes
    .map((n) => `<div class="note">${escapeHtml(n)}</div>`)
    .join("");
  const rowsHtml = diff.deltas
    .map((d) => {
      const pct =
        d.deltaPct === null ? "n/a" : `${d.deltaPct >= 0 ? "+" : ""}${d.deltaPct.toFixed(2)}%`;
      return `<tr class="st-${escapeHtml(d.status)}"><td>${escapeHtml(d.section)}</td><td>${escapeHtml(d.label)}</td><td>${escapeHtml(d.metric)}</td><td>${escapeHtml(formatNum(d.baseline))}</td><td>${escapeHtml(formatNum(d.candidate))}</td><td>${escapeHtml(pct)}</td><td>${escapeHtml(d.status)}</td></tr>`;
    })
    .join("");

  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>xlab Regression Diff — ${escapeHtml(diff.lab)}</title>
<style>
  body { margin: 0; font-family: ui-sans-serif, system-ui, sans-serif; background: #0f172a; color: #e2e8f0; }
  main { max-width: 1120px; margin: 0 auto; padding: 28px 20px; }
  .pill { display: inline-block; padding: 3px 10px; border-radius: 999px; font-weight: 700; font-size: 13px; background: ${statusColor}; color: #0f172a; }
  .meta { color: #94a3b8; font-size: 13px; margin: 8px 0 16px; }
  .note { background: #1e293b; border-left: 3px solid #f59e0b; padding: 8px 12px; margin: 8px 0; font-size: 13px; }
  .chart { background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 14px; margin: 16px 0; }
  .chart-title { color: #94a3b8; font-size: 12px; margin-bottom: 8px; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; background: #1e293b; border-radius: 10px; overflow: hidden; }
  th, td { text-align: left; padding: 8px 10px; border-bottom: 1px solid #334155; }
  th { color: #94a3b8; }
  tr.st-regressed td:last-child { color: #f87171; font-weight: 700; }
  tr.st-improved td:last-child { color: #4ade80; font-weight: 700; }
  tr.st-warn td:last-child { color: #fbbf24; font-weight: 700; }
</style>
</head>
<body>
<main>
  <h1>Regression Diff: ${escapeHtml(diff.lab)} <span class="pill">${escapeHtml(diff.status)}</span></h1>
  <div class="meta">Baseline: ${escapeHtml(diff.baselineSource)} (${escapeHtml(diff.baselineGitSha)} · ${escapeHtml(diff.baselineHost)}) → Candidate: ${escapeHtml(diff.candidateSource)} (${escapeHtml(diff.candidateGitSha)} · ${escapeHtml(diff.candidateHost)})</div>
  ${notesHtml}
  ${renderDeltaSvg(diff.deltas)}
  <table>
    <thead><tr><th>Section</th><th>Case</th><th>Metric</th><th>Baseline</th><th>Candidate</th><th>Delta %</th><th>Status</th></tr></thead>
    <tbody>${rowsHtml || '<tr><td colspan="7">No overlapping numeric metrics found.</td></tr>'}</tbody>
  </table>
</main>
</body>
</html>
`;
}
