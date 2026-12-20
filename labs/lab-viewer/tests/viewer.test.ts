/**
 * Offline unit and contract tests for `labs/lab-viewer` CLI, `bench-report-v1` loader, and renderers.
 */

import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { parseCli } from "../src/cli.ts";
import { diffNormalizedReports, renderDiffHtml, renderDiffMarkdown } from "../src/diff.ts";
import { renderMarkdownDocumentHtml } from "../src/doc_render.ts";
import { loadReports, normalizeReport, sanitizeOsLabel } from "../src/loader.ts";
import {
  renderCatalogHtml,
  renderCatalogMarkdown,
  renderHtml,
  renderMarkdown,
} from "../src/render.ts";

test("normalizes slatedb-oss and duckdb-oss-compare JSON reports", () => {
  const slate = normalizeReport(
    {
      lab: "slatedb-oss",
      backend: "oss",
      bucket: "xlab-slatedb-dev",
      value_bytes: 256,
      flush_sweep: [
        {
          flush_interval_ms: 50,
          ops: 32,
          concurrency: 8,
          wall_ms: 420.5,
          ops_per_sec: 76.1,
          latency: { p50_ms: 82.1, p99_ms: 145.3 },
          store_delta: { put_ops: 5, put_bytes: 9400 },
        },
      ],
      cache_comparison: [
        {
          cache_mode: "foyer_memory",
          phase: "round2_warm",
          reads: 24,
          wall_ms: 1.2,
          latency: { p50_ms: 0.04, p99_ms: 0.1 },
          store_delta: { get_ops: 0, get_range_ops: 0, get_bytes: 0 },
        },
      ],
      detached_workers: {
        l0_flushes: 3,
        compactor_ok: true,
        gc_ok: true,
        wall_ms: 910.0,
      },
    },
    "slatedb.json",
  );

  assert.equal(slate.lab, "slatedb-oss");
  assert.equal(slate.sections.length, 3);
  assert.equal(slate.sections[1]?.rows[0]?.metrics["oss_get_ops"], 0);

  const duck = normalizeReport(
    {
      lab: "duckdb-oss-compare",
      bucket: "xlab-slatedb-dev",
      rows: 10000,
      batch_parquet_write_ms: 350.2,
      point_queries: 5,
      point_lookup_p50_ms: 95.4,
      point_lookup_mean_ms: 101.2,
      full_groupby_scan_ms: 140.8,
    },
    "duckdb.json",
  );

  const md = renderMarkdown([slate, duck]);
  assert.match(md, /Flush Interval Sweep/);
  assert.match(md, /DuckDB \+ Parquet on OSS/);

  const html = renderHtml([slate, duck]);
  assert.match(html, /<svg /);
  assert.match(html, /slatedb-oss/);
  assert.match(html, /duckdb-oss-compare/);
});

test("loads generic JSON benchmark files from directory", () => {
  const dir = mkdtempSync(join(tmpdir(), "lab-viewer-test-"));
  try {
    writeFileSync(
      join(dir, "cache.json"),
      JSON.stringify({
        lab: "cache",
        workload: "zipf",
        results: [
          { policy: "LRU", hit_rate: 0.72 },
          { policy: "W-TinyLFU", hit_rate: 0.85 },
        ],
      }),
      "utf8",
    );

    const reports = loadReports([dir]);
    assert.equal(reports.length, 1);
    assert.equal(reports[0]?.lab, "cache");
    assert.equal(reports[0]?.sections[0]?.rows.length, 2);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("loads bundled demo fixtures directory", () => {
  const fixturesDir = join(dirname(fileURLToPath(import.meta.url)), "..", "fixtures");
  const reports = loadReports([fixturesDir]);
  assert.equal(reports.length, 4);
  const labs = new Set(reports.map((r) => r.lab));
  assert.deepEqual(labs, new Set(["cache", "duckdb-oss-compare", "hashmap", "slatedb-oss"]));
  const md = renderMarkdown(reports);
  assert.match(md, /Flush Interval Sweep/);
  assert.match(md, /Columnar Parquet Operations over OSS/);
  assert.match(md, /Cache Policy Benchmark \(quick fixture\)/);
  assert.match(md, /Hashmap Benchmark \(quick fixture\)/);
  const html = renderHtml(reports);
  assert.match(html, /schema_version:<\/strong> 1\.0/);
  assert.match(html, /Workload: hot_shift \(capacity=512\)/);
  assert.match(html, /lookup \/ short64/);
});

test("wraps malformed JSON parse errors with offending file path", () => {
  const dir = mkdtempSync(join(tmpdir(), "lab-viewer-badjson-"));
  const badFile = join(dir, "broken.json");
  try {
    writeFileSync(badFile, "{ not valid json", "utf8");
    assert.throws(
      () => loadReports([badFile]),
      (err) => err instanceof Error && err.message.includes("Invalid JSON") && err.message.includes(badFile),
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("rejects slatedb-oss and duckdb-oss-compare payloads with missing nested fields", () => {
  assert.throws(
    () =>
      normalizeReport(
        {
          lab: "slatedb-oss",
          flush_sweep: [
            {
              flush_interval_ms: 10,
              ops: 10,
              concurrency: 2,
              wall_ms: 12,
              ops_per_sec: 100,
              store_delta: { put_ops: 1, put_bytes: 128 },
            },
          ],
        },
        "missing-latency.json",
      ),
    /missing-latency\.json.*flush_sweep\[0\]\.latency/,
  );

  assert.throws(
    () =>
      normalizeReport(
        {
          lab: "slatedb-oss",
          cache_comparison: [
            {
              cache_mode: "foyer",
              phase: "warm",
              reads: 10,
              wall_ms: 1,
              latency: { p50_ms: 0.1, p99_ms: 0.2 },
            },
          ],
        },
        "missing-delta.json",
      ),
    /missing-delta\.json.*cache_comparison\[0\]\.store_delta/,
  );

  assert.throws(
    () =>
      normalizeReport(
        {
          lab: "slatedb-oss",
          detached_workers: { l0_flushes: 1, compactor_ok: "yes", gc_ok: true, wall_ms: 5 },
        },
        "bad-workers.json",
      ),
    /bad-workers\.json.*detached_workers\.compactor_ok/,
  );

  assert.throws(
    () =>
      normalizeReport(
        {
          lab: "duckdb-oss-compare",
          rows: "10000",
        },
        "bad-duckdb.json",
      ),
    /bad-duckdb\.json.*rows/,
  );
});

test("parseCli handles valid options, help, missing values, and invalid flags", () => {
  assert.deepEqual(
    parseCli(["--input", "a.json", "--input", "b.json", "--format", "html", "--out", "out.html"]),
    {
      inputs: ["a.json", "b.json"],
      format: "html",
      out: "out.html",
      help: false,
    },
  );

  assert.deepEqual(parseCli(["--help"]), {
    inputs: [],
    format: "markdown",
    help: true,
  });

  assert.throws(() => parseCli([]), /Provide at least one --input/);
  assert.throws(() => parseCli(["--input"]), /argument missing/i);
  assert.throws(() => parseCli(["--input", "a.json", "--format"]), /argument missing/i);
  assert.throws(() => parseCli(["--input", "a.json", "--out"]), /argument missing/i);
  assert.throws(() => parseCli(["--input", "a.json", "--format", "xml"]), /Unsupported format: xml/);
  assert.throws(() => parseCli(["--input", "a.json", "--bogus"]), /Unknown option/);
});

test("renderHtml filters NaN, Infinity, and negative values from SVG charts and escapes HTML", () => {
  const report = normalizeReport(
    {
      lab: "edge",
      title: "Edge <script>alert(1)</script>",
      results: [
        { name: "nan-case", score: Number.NaN, latency_ms: 12.5 },
        { name: "inf-case", score: Number.POSITIVE_INFINITY, latency_ms: -5 },
        { name: "neg-case", score: -10, latency_ms: 25 },
      ],
    },
    "edge.json",
  );

  const html = renderHtml([report]);
  assert.doesNotMatch(html, /width="NaN"/);
  assert.doesNotMatch(html, /width="-/);
  assert.doesNotMatch(html, /<script>alert\(1\)<\/script>/);
  assert.match(html, /&lt;script&gt;alert\(1\)&lt;\/script&gt;/);
  assert.match(html, /<div class="chart-title">latency_ms<\/div>/);

  const allInvalid = normalizeReport(
    {
      lab: "invalid-only",
      results: [
        { name: "a", score: Number.NaN },
        { name: "b", score: -3 },
      ],
    },
    "invalid.json",
  );
  const noChartHtml = renderHtml([allInvalid]);
  assert.doesNotMatch(noChartHtml, /<svg /);
});

test("renderMarkdown escapes pipe characters and newlines inside table cells", () => {
  const report = normalizeReport(
    {
      lab: "md-escape",
      results: [
        {
          name: "alpha | beta\nline2",
          "col|name": "val|1\r\nval2",
          ok: true,
        },
      ],
    },
    "escape.json",
  );

  const md = renderMarkdown([report]);
  assert.match(md, /\| Case \| col\\\|name \| ok \|/);
  assert.match(md, /\| alpha \\\| beta line2 \| val\\\|1 val2 \| true \|/);
});

test("normalizes and renders valid bench-report-v1 payloads to Markdown and HTML", () => {
  const report = normalizeReport(
    {
      schema_version: "1.0",
      lab: "cache",
      title: "Cache <v1> | Benchmark",
      seed: 20261108,
      env: {
        os: "Linux 6.8.0 (x86_64)",
        cpu: "AMD EPYC",
        git_sha: "abc1234",
      },
      summary: {
        suite: "quick",
        groups: 2,
        passed: true,
      },
      sections: [
        {
          heading: "Workload: scan_mix",
          rows: [
            { label: "lru", metrics: { hit_rate_pct: 50.0, median_ns_per_op: 18.2 } },
            { label: "slru | p80%", metrics: { hit_rate_pct: 71.5, median_ns_per_op: 20.1 } },
          ],
        },
      ],
      suite: "quick",
      notes: ["offline test"],
    },
    "cache-v1.json",
  );

  assert.equal(report.schemaVersion, "1.0");
  assert.equal(report.seed, 20261108);
  assert.equal(report.env?.git_sha, "abc1234");
  assert.equal(report.summary["seed"], 20261108);
  assert.equal(report.summary["suite"], "quick");
  assert.equal(report.sections.length, 1);

  const md = renderMarkdown([report]);
  assert.match(md, /## Cache <v1> \| Benchmark/);
  assert.match(md, /`schema_version=1\.0`/);
  assert.match(md, /`seed=20261108`/);
  assert.match(md, /`git_sha=abc1234`/);
  assert.match(md, /\| slru \\\| p80% \| 71\.5 \| 20\.1 \|/);

  const html = renderHtml([report]);
  assert.match(html, /Cache &lt;v1&gt; \| Benchmark/);
  assert.match(html, /<svg /);
  assert.match(html, /hit_rate_pct/);
  assert.match(html, /git_sha:<\/strong> abc1234/);
});

test("rejects malformed bench-report-v1 payloads with field-specific errors", () => {
  const valid = (): Record<string, unknown> => ({
    schema_version: "1.0",
    lab: "hashmap",
    title: "Hashmap Bench",
    seed: 42,
    env: { os: "Darwin 24", cpu: "Apple M3", git_sha: "deadbeef" },
    summary: { groups: 1 },
    sections: [
      {
        heading: "lookup / short64",
        rows: [{ label: "linear", metrics: { ns_per_op: 5.5 } }],
      },
    ],
  });

  const missingLab = valid();
  delete missingLab["lab"];
  assert.throws(() => normalizeReport(missingLab, "v1.json"), /v1\.json.*lab/);

  const floatSeed = { ...valid(), seed: 3.14 };
  assert.throws(() => normalizeReport(floatSeed, "v1.json"), /v1\.json.*seed/);

  const missingGitSha = { ...valid(), env: { os: "Linux", cpu: "x86" } };
  assert.throws(() => normalizeReport(missingGitSha, "v1.json"), /v1\.json.*env\.git_sha/);

  const nonScalarSummary = { ...valid(), summary: { nested: { bad: 1 } } };
  assert.throws(() => normalizeReport(nonScalarSummary, "v1.json"), /v1\.json.*summary\.nested/);

  const missingHeading = {
    ...valid(),
    sections: [{ rows: [{ label: "a", metrics: { x: 1 } }] }],
  };
  assert.throws(
    () => normalizeReport(missingHeading, "v1.json"),
    /v1\.json.*sections\[0\]\.heading/,
  );

  const missingRowLabel = {
    ...valid(),
    sections: [{ heading: "sec", rows: [{ metrics: { x: 1 } }] }],
  };
  assert.throws(
    () => normalizeReport(missingRowLabel, "v1.json"),
    /v1\.json.*sections\[0\]\.rows\[0\]\.label/,
  );

  const nanMetric = {
    ...valid(),
    sections: [{ heading: "sec", rows: [{ label: "a", metrics: { score: Number.NaN } }] }],
  };
  assert.throws(
    () => normalizeReport(nanMetric, "v1.json"),
    /v1\.json.*sections\[0\]\.rows\[0\]\.metrics\.score/,
  );

  const extraTopLevel = { ...valid(), bogus: true };
  assert.throws(() => normalizeReport(extraTopLevel, "v1.json"), /v1\.json.*unexpected top-level/);

  const unsupportedVersion = { ...valid(), schema_version: "2.0" };
  assert.throws(
    () => normalizeReport(unsupportedVersion, "v1.json"),
    /v1\.json.*unsupported schema_version "2\.0"/,
  );
});

test("preserves v1.1 provenance, notes, artifacts, computes regression diffs, and renders catalog", () => {
  const mk = (gitSha: string, ts: string, nsPerOp: number, hostFp: string) => ({
    schema_version: "1.1",
    lab: "hashmap",
    title: "Hashmap Bench",
    seed: 42,
    generated_at: ts,
    suite: "quick",
    notes: ["pinned host"],
    env: {
      os: "Linux 4.19 (x86_64)",
      cpu: "Intel Xeon",
      git_sha: gitSha,
      host_fingerprint: hostFp,
    },
    run: {
      run_id: `run-${gitSha}`,
      git_branch: "main",
      git_dirty: false,
      status: "ok",
    },
    metric_specs: {
      ns_per_op: { direction: "lower_is_better", unit: "ns", warn_pct: 5, fail_pct: 15 },
    },
    artifacts: [{ kind: "html", path: ".local/report.html", sha256: "abcdef0123456789" }],
    summary: { cases: 1 },
    sections: [
      {
        heading: "lookup",
        rows: [{ label: "swiss", metrics: { ns_per_op: nsPerOp } }],
      },
    ],
  });

  const base = normalizeReport(mk("1111111", "2026-12-19T10:00:00+08:00", 10.0, "host-a"), "a.json");
  const fast = normalizeReport(mk("2222222", "2026-12-19T11:00:00+08:00", 7.5, "host-a"), "b.json");
  const slow = normalizeReport(mk("3333333", "2026-12-19T12:00:00+08:00", 13.0, "host-a"), "c.json");
  const otherHost = normalizeReport(
    mk("4444444", "2026-12-19T13:00:00+08:00", 13.0, "host-b"),
    "d.json",
  );

  assert.equal(base.generatedAt, "2026-12-19T10:00:00+08:00");
  assert.equal(base.suite, "quick");
  assert.deepEqual(base.notes, ["pinned host"]);
  assert.equal(base.run?.run_id, "run-1111111");
  assert.equal(base.artifacts?.length, 1);

  const okDiff = diffNormalizedReports(base, fast);
  assert.equal(okDiff.status, "OK");
  assert.equal(okDiff.counts.improved, 1);
  assert.match(renderDiffMarkdown(okDiff), /-25\.00%/);
  assert.match(renderDiffHtml(okDiff), /Bidirectional Delta %/);

  const regDiff = diffNormalizedReports(base, slow);
  assert.equal(regDiff.status, "REGRESS");
  assert.equal(regDiff.counts.regressed, 1);

  const hostWarn = diffNormalizedReports(base, otherHost);
  assert.equal(hostWarn.hostMismatch, true);
  assert.equal(hostWarn.status, "WARN");

  const dir = mkdtempSync(join(tmpdir(), "lab-viewer-catalog-"));
  try {
    mkdirSync(join(dir, "hashmap", ".local", "runs", "r1"), { recursive: true });
    mkdirSync(join(dir, "hashmap", ".local", "runs", "r2"), { recursive: true });
    writeFileSync(
      join(dir, "hashmap", ".local", "runs", "r1", "bench-report.json"),
      JSON.stringify(mk("1111111", "2026-12-19T10:00:00+08:00", 10.0, "host-a")),
      "utf8",
    );
    writeFileSync(
      join(dir, "hashmap", ".local", "runs", "r2", "bench-report.json"),
      JSON.stringify(mk("2222222", "2026-12-19T11:00:00+08:00", 7.5, "host-a")),
      "utf8",
    );
    const loaded = loadReports([dir], { recursive: true });
    assert.equal(loaded.length, 2);
    const catMd = renderCatalogMarkdown(loaded);
    assert.match(catMd, /xlab Cross-Lab Benchmark Catalog/);
    assert.match(catMd, /host-a/);
    const catHtml = renderCatalogHtml(loaded);
    assert.match(catHtml, /Trend: hashmap/);
    assert.match(catHtml, /data-report-explorer/);
    assert.match(catHtml, /data-report-table/);
    assert.match(catHtml, /data-report-filter="domain"/);
    assert.match(catHtml, /class="toc-sidebar"/);
    assert.match(catHtml, /class="page-layout"/);
    assert.match(catHtml, /data-theme-toggle/);
    assert.match(catHtml, /data-toc-filter/);
    assert.match(catHtml, /ROADMAP\.html/);
    assert.match(catHtml, /CHANGELOG\.html/);
    assert.doesNotMatch(catHtml, /href="[^"]*\.md"/);
    assert.match(catHtml, /数据结构与存储/);
    const docHtml = renderMarkdownDocumentHtml(
      [
        "# 路线图",
        "",
        "> 见 [CHANGELOG.md](CHANGELOG.md) 与 [DASHBOARD.md](DASHBOARD.md)",
        "",
        "## 一、规范",
        "",
        "1. **第一项**：说明",
        "   - 子项 `run`",
        "2. **第二项**：盈亏点 $N^*$",
        "",
        "## Wave 1",
        "",
        "- [x] **[`counting`](counting/)**：完成",
        "  - [x] 子任务见 [counting/RESULTS.md](counting/RESULTS.md)",
        "",
        "| Lab | 状态 |",
        "| --- | --- |",
        "| [`hashmap`](hashmap/) | `[x]` 已完 / `[H]` 交接 |",
        "",
      ].join("\n"),
      { title: "xlab 路线图", activeTab: "roadmap" },
    );
    assert.match(docHtml, /href="CHANGELOG\.html">变更记录<\/a>/);
    assert.match(docHtml, /href="DASHBOARD\.html">基准报告<\/a>/);
    assert.doesNotMatch(docHtml, /href="[^"]*\.md"/);
    assert.doesNotMatch(docHtml, /\[<code>/);
    assert.match(docHtml, /<strong><code>counting<\/code><\/strong>/);
    assert.match(docHtml, /<ul class="sub-list">/);
    assert.match(docHtml, /<em>N<\/em><sup>\*<\/sup>/);
    assert.match(docHtml, /class="task-mark task-done"/);
    assert.match(docHtml, /class="status-pill status-done"/);
    assert.match(docHtml, /class="status-pill status-handoff"/);
    assert.match(docHtml, /class="toc-sidebar"/);
    assert.equal(
      sanitizeOsLabel("Linux 4.19.91-011.vendor.el7.x86_64 (x86_64)"),
      "Linux 4.19.91 (x86_64)",
    );
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }

  assert.deepEqual(
    parseCli([
      "--baseline",
      "a.json",
      "--candidate",
      "b.json",
      "--fail-on-regression",
      "10",
      "--format",
      "html",
    ]),
    {
      inputs: [],
      format: "html",
      help: false,
      baseline: "a.json",
      candidate: "b.json",
      failOnRegression: 10,
    },
  );
});
