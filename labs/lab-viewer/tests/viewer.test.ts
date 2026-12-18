import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { parseCli } from "../src/cli.ts";
import { loadReports, normalizeReport } from "../src/loader.ts";
import { renderHtml, renderMarkdown } from "../src/render.ts";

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
  assert.equal(reports.length, 2);
  const md = renderMarkdown(reports);
  assert.match(md, /Flush Interval Sweep/);
  assert.match(md, /Columnar Parquet Operations over OSS/);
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
