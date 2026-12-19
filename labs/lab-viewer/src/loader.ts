/**
 * Strictly parses and normalizes `bench-report-v1` and legacy lab JSON artifacts
 * into a uniform `NormalizedReport` model for static rendering.
 */

import { readdirSync, readFileSync, statSync } from "node:fs";
import { basename, extname, join, resolve } from "node:path";

export interface MetricRow {
  readonly label: string;
  readonly metrics: Readonly<Record<string, string | number | boolean>>;
}

export interface BenchReportEnv {
  readonly os: string;
  readonly cpu: string;
  readonly git_sha: string;
  readonly [key: string]: string | number | boolean | null | undefined;
}

export interface BenchReportRun {
  readonly run_id?: string;
  readonly git_branch?: string;
  readonly git_dirty?: boolean;
  readonly command?: string;
  readonly tags?: readonly string[];
  readonly duration_s?: number;
  readonly status?: "ok" | "warn" | "failed" | "partial";
}

export interface BenchMetricSpec {
  readonly direction: "lower_is_better" | "higher_is_better" | "info";
  readonly unit?: string;
  readonly warn_pct?: number;
  readonly fail_pct?: number;
  readonly kind?: string;
}

export interface BenchArtifact {
  readonly kind: string;
  readonly path: string;
  readonly sha256?: string;
  readonly bytes?: number;
  readonly description?: string;
}

export interface BenchReportV1 {
  readonly schema_version: "1.0" | "1.1";
  readonly lab: string;
  readonly title: string;
  readonly seed: number;
  readonly env: BenchReportEnv;
  readonly summary: Readonly<Record<string, string | number | boolean>>;
  readonly sections: ReadonlyArray<{
    readonly heading: string;
    readonly rows: readonly MetricRow[];
  }>;
  readonly generated_at?: string;
  readonly suite?: string;
  readonly notes?: readonly string[];
  readonly metadata?: Readonly<Record<string, unknown>>;
  readonly run?: BenchReportRun;
  readonly metric_specs?: Readonly<Record<string, BenchMetricSpec>>;
  readonly artifacts?: readonly BenchArtifact[];
}

export interface NormalizedReport {
  readonly sourceFile: string;
  readonly lab: string;
  readonly title: string;
  readonly schemaVersion?: string;
  readonly seed?: number;
  readonly env?: BenchReportEnv;
  readonly generatedAt?: string;
  readonly suite?: string;
  readonly notes?: readonly string[];
  readonly metadata?: Readonly<Record<string, unknown>>;
  readonly run?: BenchReportRun;
  readonly metricSpecs?: Readonly<Record<string, BenchMetricSpec>>;
  readonly artifacts?: readonly BenchArtifact[];
  readonly summary: Readonly<Record<string, string | number | boolean>>;
  readonly sections: ReadonlyArray<{
    readonly heading: string;
    readonly rows: readonly MetricRow[];
  }>;
}

interface SlateDbFlushEntry {
  readonly flush_interval_ms: number;
  readonly ops: number;
  readonly concurrency: number;
  readonly wall_ms: number;
  readonly ops_per_sec: number;
  readonly latency: { readonly p50_ms: number; readonly p99_ms: number };
  readonly store_delta: { readonly put_ops: number; readonly put_bytes: number };
}

interface SlateDbCacheEntry {
  readonly cache_mode: string;
  readonly phase: string;
  readonly reads: number;
  readonly wall_ms: number;
  readonly latency: { readonly p50_ms: number; readonly p99_ms: number };
  readonly store_delta: {
    readonly get_ops: number;
    readonly get_range_ops: number;
    readonly get_bytes: number;
  };
}

interface SlateDbDetachedWorkers {
  readonly l0_flushes: number;
  readonly compactor_ok: boolean;
  readonly gc_ok: boolean;
  readonly wall_ms: number;
}

interface RawSlateDbBench {
  readonly lab: "slatedb-oss";
  readonly backend?: string;
  readonly bucket?: string;
  readonly value_bytes?: number;
  readonly flush_sweep?: readonly SlateDbFlushEntry[];
  readonly cache_comparison?: readonly SlateDbCacheEntry[];
  readonly detached_workers?: SlateDbDetachedWorkers;
}

interface RawDuckDbCompare {
  readonly lab: "duckdb-oss-compare";
  readonly bucket?: string;
  readonly rows?: number;
  readonly batch_parquet_write_ms?: number;
  readonly point_queries?: number;
  readonly point_lookup_p50_ms?: number;
  readonly point_lookup_mean_ms?: number;
  readonly full_groupby_scan_ms?: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isPrimitive(value: unknown): value is string | number | boolean {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean";
}

function isFiniteScalar(value: unknown): value is string | number | boolean {
  if (typeof value === "number") return Number.isFinite(value);
  return typeof value === "string" || typeof value === "boolean";
}

const BENCH_REPORT_V1_KEYS = new Set([
  "schema_version",
  "lab",
  "title",
  "seed",
  "env",
  "summary",
  "sections",
  "generated_at",
  "suite",
  "notes",
  "metadata",
  "run",
  "metric_specs",
  "artifacts",
]);

const RUN_KEYS = new Set([
  "run_id",
  "git_branch",
  "git_dirty",
  "command",
  "tags",
  "duration_s",
  "status",
]);
const RUN_STATUSES = new Set(["ok", "warn", "failed", "partial"]);
const METRIC_SPEC_KEYS = new Set(["unit", "direction", "warn_pct", "fail_pct", "kind"]);
const METRIC_DIRECTIONS = new Set(["lower_is_better", "higher_is_better", "info"]);
const ARTIFACT_KEYS = new Set(["kind", "path", "sha256", "bytes", "description"]);

function requireNonEmptyString(
  parent: Record<string, unknown>,
  key: string,
  fieldPath: string,
  sourceFile: string,
): string {
  const value = parent[key];
  if (typeof value !== "string" || value.trim().length === 0) {
    throw new Error(`${sourceFile}: expected non-empty string at "${fieldPath}"`);
  }
  return value;
}

function requireInteger(
  parent: Record<string, unknown>,
  key: string,
  fieldPath: string,
  sourceFile: string,
): number {
  const value = parent[key];
  if (typeof value !== "number" || !Number.isInteger(value)) {
    throw new Error(`${sourceFile}: expected integer at "${fieldPath}"`);
  }
  return value;
}

function parseScalarRecord(
  raw: unknown,
  fieldPath: string,
  sourceFile: string,
): Record<string, string | number | boolean> {
  if (!isRecord(raw)) {
    throw new Error(`${sourceFile}: expected object at "${fieldPath}"`);
  }
  const out: Record<string, string | number | boolean> = {};
  for (const [k, v] of Object.entries(raw)) {
    if (k.trim().length === 0) {
      throw new Error(`${sourceFile}: expected non-empty key in "${fieldPath}"`);
    }
    if (!isFiniteScalar(v)) {
      throw new Error(`${sourceFile}: expected string, finite number, or boolean at "${fieldPath}.${k}"`);
    }
    out[k] = v;
  }
  return out;
}

export function sanitizeOsLabel(rawOs: string): string {
  // Strip distro/vendor kernel localversion suffixes like "Linux 4.19.91-011.vendor.x86_64 (x86_64)".
  return rawOs.replace(/\b(\d+\.\d+(?:\.\d+)?)-[A-Za-z0-9._-]+/g, "$1");
}

function parseBenchReportEnv(raw: unknown, sourceFile: string): BenchReportEnv {
  if (!isRecord(raw)) {
    throw new Error(`${sourceFile}: expected object at "env"`);
  }
  const os = sanitizeOsLabel(requireNonEmptyString(raw, "os", "env.os", sourceFile));
  const cpu = requireNonEmptyString(raw, "cpu", "env.cpu", sourceFile);
  const gitSha = requireNonEmptyString(raw, "git_sha", "env.git_sha", sourceFile);
  const env: Record<string, string | number | boolean | null> = {
    os,
    cpu,
    git_sha: gitSha,
  };
  for (const [k, v] of Object.entries(raw)) {
    if (k === "os" || k === "cpu" || k === "git_sha") continue;
    if (v !== null && !isFiniteScalar(v)) {
      throw new Error(
        `${sourceFile}: expected string, finite number, boolean, or null at "env.${k}"`,
      );
    }
    env[k] = v;
  }
  return env as BenchReportEnv;
}

function parseBenchReportSections(
  raw: unknown,
  sourceFile: string,
): ReadonlyArray<{ readonly heading: string; readonly rows: readonly MetricRow[] }> {
  if (!Array.isArray(raw)) {
    throw new Error(`${sourceFile}: expected array at "sections"`);
  }
  return raw.map((sec, secIdx) => {
    const secPath = `sections[${secIdx}]`;
    if (!isRecord(sec)) {
      throw new Error(`${sourceFile}: expected object at "${secPath}"`);
    }
    for (const key of Object.keys(sec)) {
      if (key !== "heading" && key !== "rows") {
        throw new Error(`${sourceFile}: unexpected field "${secPath}.${key}"`);
      }
    }
    const heading = requireNonEmptyString(sec, "heading", `${secPath}.heading`, sourceFile);
    const rawRows = sec["rows"];
    if (!Array.isArray(rawRows)) {
      throw new Error(`${sourceFile}: expected array at "${secPath}.rows"`);
    }
    const rows: MetricRow[] = rawRows.map((row, rowIdx) => {
      const rowPath = `${secPath}.rows[${rowIdx}]`;
      if (!isRecord(row)) {
        throw new Error(`${sourceFile}: expected object at "${rowPath}"`);
      }
      for (const key of Object.keys(row)) {
        if (key !== "label" && key !== "metrics") {
          throw new Error(`${sourceFile}: unexpected field "${rowPath}.${key}"`);
        }
      }
      const label = requireNonEmptyString(row, "label", `${rowPath}.label`, sourceFile);
      const metrics = parseScalarRecord(row["metrics"], `${rowPath}.metrics`, sourceFile);
      return { label, metrics };
    });
    return { heading, rows };
  });
}

function parseBenchReportRun(raw: unknown, sourceFile: string): BenchReportRun {
  if (!isRecord(raw)) {
    throw new Error(`${sourceFile}: expected object at "run"`);
  }
  for (const key of Object.keys(raw)) {
    if (!RUN_KEYS.has(key)) {
      throw new Error(`${sourceFile}: unexpected field "run.${key}"`);
    }
  }
  const runId =
    raw["run_id"] !== undefined
      ? requireNonEmptyString(raw, "run_id", "run.run_id", sourceFile)
      : undefined;
  const gitBranch =
    raw["git_branch"] !== undefined
      ? requireNonEmptyString(raw, "git_branch", "run.git_branch", sourceFile)
      : undefined;
  const command =
    raw["command"] !== undefined
      ? requireNonEmptyString(raw, "command", "run.command", sourceFile)
      : undefined;
  let gitDirty: boolean | undefined;
  if (raw["git_dirty"] !== undefined) {
    if (typeof raw["git_dirty"] !== "boolean") {
      throw new Error(`${sourceFile}: expected boolean at "run.git_dirty"`);
    }
    gitDirty = raw["git_dirty"];
  }
  let tags: readonly string[] | undefined;
  if (raw["tags"] !== undefined) {
    const rawTags = raw["tags"];
    if (
      !Array.isArray(rawTags) ||
      !rawTags.every((t) => typeof t === "string" && t.trim().length > 0)
    ) {
      throw new Error(`${sourceFile}: expected non-empty string array at "run.tags"`);
    }
    tags = rawTags;
  }
  let durationS: number | undefined;
  if (raw["duration_s"] !== undefined) {
    const val = raw["duration_s"];
    if (typeof val !== "number" || !Number.isFinite(val) || val < 0) {
      throw new Error(`${sourceFile}: expected non-negative finite number at "run.duration_s"`);
    }
    durationS = val;
  }
  let status: BenchReportRun["status"];
  if (raw["status"] !== undefined) {
    const s = requireNonEmptyString(raw, "status", "run.status", sourceFile);
    if (!RUN_STATUSES.has(s)) {
      throw new Error(`${sourceFile}: invalid status "${s}" at "run.status"`);
    }
    status = s as BenchReportRun["status"];
  }
  return {
    ...(runId !== undefined ? { run_id: runId } : {}),
    ...(gitBranch !== undefined ? { git_branch: gitBranch } : {}),
    ...(gitDirty !== undefined ? { git_dirty: gitDirty } : {}),
    ...(command !== undefined ? { command } : {}),
    ...(tags !== undefined ? { tags } : {}),
    ...(durationS !== undefined ? { duration_s: durationS } : {}),
    ...(status !== undefined ? { status } : {}),
  };
}

function parseMetricSpecs(
  raw: unknown,
  sourceFile: string,
): Readonly<Record<string, BenchMetricSpec>> {
  if (!isRecord(raw)) {
    throw new Error(`${sourceFile}: expected object at "metric_specs"`);
  }
  const out: Record<string, BenchMetricSpec> = {};
  for (const [metricKey, rawSpec] of Object.entries(raw)) {
    if (metricKey.trim().length === 0) {
      throw new Error(`${sourceFile}: expected non-empty key in "metric_specs"`);
    }
    const specPath = `metric_specs.${metricKey}`;
    if (!isRecord(rawSpec)) {
      throw new Error(`${sourceFile}: expected object at "${specPath}"`);
    }
    for (const key of Object.keys(rawSpec)) {
      if (!METRIC_SPEC_KEYS.has(key)) {
        throw new Error(`${sourceFile}: unexpected field "${specPath}.${key}"`);
      }
    }
    const dir = requireNonEmptyString(rawSpec, "direction", `${specPath}.direction`, sourceFile);
    if (!METRIC_DIRECTIONS.has(dir)) {
      throw new Error(`${sourceFile}: invalid direction "${dir}" at "${specPath}.direction"`);
    }
    const unit =
      rawSpec["unit"] !== undefined
        ? typeof rawSpec["unit"] === "string"
          ? rawSpec["unit"]
          : (() => {
              throw new Error(`${sourceFile}: expected string at "${specPath}.unit"`);
            })()
        : undefined;
    let warnPct: number | undefined;
    if (rawSpec["warn_pct"] !== undefined) {
      const val = rawSpec["warn_pct"];
      if (typeof val !== "number" || !Number.isFinite(val) || val < 0) {
        throw new Error(`${sourceFile}: expected non-negative number at "${specPath}.warn_pct"`);
      }
      warnPct = val;
    }
    let failPct: number | undefined;
    if (rawSpec["fail_pct"] !== undefined) {
      const val = rawSpec["fail_pct"];
      if (typeof val !== "number" || !Number.isFinite(val) || val < 0) {
        throw new Error(`${sourceFile}: expected non-negative number at "${specPath}.fail_pct"`);
      }
      failPct = val;
    }
    const kind =
      rawSpec["kind"] !== undefined
        ? requireNonEmptyString(rawSpec, "kind", `${specPath}.kind`, sourceFile)
        : undefined;
    out[metricKey] = {
      direction: dir as BenchMetricSpec["direction"],
      ...(unit !== undefined ? { unit } : {}),
      ...(warnPct !== undefined ? { warn_pct: warnPct } : {}),
      ...(failPct !== undefined ? { fail_pct: failPct } : {}),
      ...(kind !== undefined ? { kind } : {}),
    };
  }
  return out;
}

function parseArtifacts(raw: unknown, sourceFile: string): readonly BenchArtifact[] {
  if (!Array.isArray(raw)) {
    throw new Error(`${sourceFile}: expected array at "artifacts"`);
  }
  return raw.map((item, idx) => {
    const itemPath = `artifacts[${idx}]`;
    if (!isRecord(item)) {
      throw new Error(`${sourceFile}: expected object at "${itemPath}"`);
    }
    for (const key of Object.keys(item)) {
      if (!ARTIFACT_KEYS.has(key)) {
        throw new Error(`${sourceFile}: unexpected field "${itemPath}.${key}"`);
      }
    }
    const kind = requireNonEmptyString(item, "kind", `${itemPath}.kind`, sourceFile);
    const path = requireNonEmptyString(item, "path", `${itemPath}.path`, sourceFile);
    const sha256 =
      item["sha256"] !== undefined
        ? requireNonEmptyString(item, "sha256", `${itemPath}.sha256`, sourceFile)
        : undefined;
    let bytes: number | undefined;
    if (item["bytes"] !== undefined) {
      const val = item["bytes"];
      if (typeof val !== "number" || !Number.isInteger(val) || val < 0) {
        throw new Error(`${sourceFile}: expected non-negative integer at "${itemPath}.bytes"`);
      }
      bytes = val;
    }
    const description =
      item["description"] !== undefined
        ? typeof item["description"] === "string"
          ? item["description"]
          : (() => {
              throw new Error(`${sourceFile}: expected string at "${itemPath}.description"`);
            })()
        : undefined;
    return {
      kind,
      path,
      ...(sha256 !== undefined ? { sha256 } : {}),
      ...(bytes !== undefined ? { bytes } : {}),
      ...(description !== undefined ? { description } : {}),
    };
  });
}

export function parseBenchReportV1(
  parsed: Record<string, unknown>,
  sourceFile: string,
): BenchReportV1 {
  const version = parsed["schema_version"];
  if (version !== "1.0" && version !== "1.1") {
    throw new Error(`${sourceFile}: expected schema_version "1.0" or "1.1"`);
  }
  for (const key of Object.keys(parsed)) {
    if (!BENCH_REPORT_V1_KEYS.has(key)) {
      throw new Error(`${sourceFile}: unexpected top-level field "${key}" in bench-report-v1`);
    }
  }
  const lab = requireNonEmptyString(parsed, "lab", "lab", sourceFile);
  const title = requireNonEmptyString(parsed, "title", "title", sourceFile);
  const seed = requireInteger(parsed, "seed", "seed", sourceFile);
  const env = parseBenchReportEnv(parsed["env"], sourceFile);
  const summary = parseScalarRecord(parsed["summary"], "summary", sourceFile);
  const sections = parseBenchReportSections(parsed["sections"], sourceFile);

  const generatedAt =
    parsed["generated_at"] !== undefined
      ? requireNonEmptyString(parsed, "generated_at", "generated_at", sourceFile)
      : undefined;
  const suite =
    parsed["suite"] !== undefined
      ? requireNonEmptyString(parsed, "suite", "suite", sourceFile)
      : undefined;
  let notes: readonly string[] | undefined;
  if (parsed["notes"] !== undefined) {
    const rawNotes = parsed["notes"];
    if (!Array.isArray(rawNotes) || !rawNotes.every((item) => typeof item === "string")) {
      throw new Error(`${sourceFile}: expected array of strings at "notes"`);
    }
    notes = rawNotes;
  }
  let metadata: Readonly<Record<string, unknown>> | undefined;
  if (parsed["metadata"] !== undefined) {
    const rawMeta = parsed["metadata"];
    if (!isRecord(rawMeta)) {
      throw new Error(`${sourceFile}: expected object at "metadata"`);
    }
    metadata = rawMeta;
  }
  const run =
    parsed["run"] !== undefined ? parseBenchReportRun(parsed["run"], sourceFile) : undefined;
  const metricSpecs =
    parsed["metric_specs"] !== undefined
      ? parseMetricSpecs(parsed["metric_specs"], sourceFile)
      : undefined;
  const artifacts =
    parsed["artifacts"] !== undefined
      ? parseArtifacts(parsed["artifacts"], sourceFile)
      : undefined;

  return {
    schema_version: version,
    lab,
    title,
    seed,
    env,
    summary,
    sections,
    ...(generatedAt !== undefined ? { generated_at: generatedAt } : {}),
    ...(suite !== undefined ? { suite } : {}),
    ...(notes !== undefined ? { notes } : {}),
    ...(metadata !== undefined ? { metadata } : {}),
    ...(run !== undefined ? { run } : {}),
    ...(metricSpecs !== undefined ? { metric_specs: metricSpecs } : {}),
    ...(artifacts !== undefined ? { artifacts } : {}),
  };
}

function normalizeBenchReportV1(raw: BenchReportV1, sourceFile: string): NormalizedReport {
  const hostFp =
    typeof raw.env["host_fingerprint"] === "string" ? raw.env["host_fingerprint"] : undefined;
  return {
    sourceFile,
    lab: raw.lab,
    title: raw.title,
    schemaVersion: raw.schema_version,
    seed: raw.seed,
    env: raw.env,
    ...(raw.generated_at !== undefined ? { generatedAt: raw.generated_at } : {}),
    ...(raw.suite !== undefined ? { suite: raw.suite } : {}),
    ...(raw.notes !== undefined ? { notes: raw.notes } : {}),
    ...(raw.metadata !== undefined ? { metadata: raw.metadata } : {}),
    ...(raw.run !== undefined ? { run: raw.run } : {}),
    ...(raw.metric_specs !== undefined ? { metricSpecs: raw.metric_specs } : {}),
    ...(raw.artifacts !== undefined ? { artifacts: raw.artifacts } : {}),
    summary: {
      schema_version: raw.schema_version,
      seed: raw.seed,
      os: raw.env.os,
      cpu: raw.env.cpu,
      git_sha: raw.env.git_sha,
      ...(hostFp !== undefined ? { host_fingerprint: hostFp } : {}),
      ...(raw.suite !== undefined ? { suite: raw.suite } : {}),
      ...(raw.run?.git_dirty !== undefined ? { git_dirty: raw.run.git_dirty } : {}),
      ...raw.summary,
    },
    sections: raw.sections,
  };
}

function requireRecord(
  parent: Record<string, unknown>,
  key: string,
  fieldPath: string,
  sourceFile: string,
): Record<string, unknown> {
  const value = parent[key];
  if (!isRecord(value)) {
    throw new Error(`${sourceFile}: expected object at "${fieldPath}"`);
  }
  return value;
}

function requireFiniteNumber(
  parent: Record<string, unknown>,
  key: string,
  fieldPath: string,
  sourceFile: string,
): number {
  const value = parent[key];
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`${sourceFile}: expected finite number at "${fieldPath}"`);
  }
  return value;
}

function requireString(
  parent: Record<string, unknown>,
  key: string,
  fieldPath: string,
  sourceFile: string,
): string {
  const value = parent[key];
  if (typeof value !== "string") {
    throw new Error(`${sourceFile}: expected string at "${fieldPath}"`);
  }
  return value;
}

function requireBoolean(
  parent: Record<string, unknown>,
  key: string,
  fieldPath: string,
  sourceFile: string,
): boolean {
  const value = parent[key];
  if (typeof value !== "boolean") {
    throw new Error(`${sourceFile}: expected boolean at "${fieldPath}"`);
  }
  return value;
}

function optionalString(
  parent: Record<string, unknown>,
  key: string,
  sourceFile: string,
): string | undefined {
  const value = parent[key];
  if (value === undefined) return undefined;
  if (typeof value !== "string") {
    throw new Error(`${sourceFile}: expected string at "${key}"`);
  }
  return value;
}

function optionalFiniteNumber(
  parent: Record<string, unknown>,
  key: string,
  sourceFile: string,
): number | undefined {
  const value = parent[key];
  if (value === undefined) return undefined;
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new Error(`${sourceFile}: expected finite number at "${key}"`);
  }
  return value;
}

function parseFlushSweep(raw: unknown, sourceFile: string): readonly SlateDbFlushEntry[] {
  if (!Array.isArray(raw)) {
    throw new Error(`${sourceFile}: expected array at "flush_sweep"`);
  }
  return raw.map((item, idx) => {
    const base = `flush_sweep[${idx}]`;
    if (!isRecord(item)) {
      throw new Error(`${sourceFile}: expected object at "${base}"`);
    }
    const latency = requireRecord(item, "latency", `${base}.latency`, sourceFile);
    const storeDelta = requireRecord(item, "store_delta", `${base}.store_delta`, sourceFile);
    return {
      flush_interval_ms: requireFiniteNumber(
        item,
        "flush_interval_ms",
        `${base}.flush_interval_ms`,
        sourceFile,
      ),
      ops: requireFiniteNumber(item, "ops", `${base}.ops`, sourceFile),
      concurrency: requireFiniteNumber(item, "concurrency", `${base}.concurrency`, sourceFile),
      wall_ms: requireFiniteNumber(item, "wall_ms", `${base}.wall_ms`, sourceFile),
      ops_per_sec: requireFiniteNumber(item, "ops_per_sec", `${base}.ops_per_sec`, sourceFile),
      latency: {
        p50_ms: requireFiniteNumber(latency, "p50_ms", `${base}.latency.p50_ms`, sourceFile),
        p99_ms: requireFiniteNumber(latency, "p99_ms", `${base}.latency.p99_ms`, sourceFile),
      },
      store_delta: {
        put_ops: requireFiniteNumber(storeDelta, "put_ops", `${base}.store_delta.put_ops`, sourceFile),
        put_bytes: requireFiniteNumber(
          storeDelta,
          "put_bytes",
          `${base}.store_delta.put_bytes`,
          sourceFile,
        ),
      },
    };
  });
}

function parseCacheComparison(raw: unknown, sourceFile: string): readonly SlateDbCacheEntry[] {
  if (!Array.isArray(raw)) {
    throw new Error(`${sourceFile}: expected array at "cache_comparison"`);
  }
  return raw.map((item, idx) => {
    const base = `cache_comparison[${idx}]`;
    if (!isRecord(item)) {
      throw new Error(`${sourceFile}: expected object at "${base}"`);
    }
    const latency = requireRecord(item, "latency", `${base}.latency`, sourceFile);
    const storeDelta = requireRecord(item, "store_delta", `${base}.store_delta`, sourceFile);
    return {
      cache_mode: requireString(item, "cache_mode", `${base}.cache_mode`, sourceFile),
      phase: requireString(item, "phase", `${base}.phase`, sourceFile),
      reads: requireFiniteNumber(item, "reads", `${base}.reads`, sourceFile),
      wall_ms: requireFiniteNumber(item, "wall_ms", `${base}.wall_ms`, sourceFile),
      latency: {
        p50_ms: requireFiniteNumber(latency, "p50_ms", `${base}.latency.p50_ms`, sourceFile),
        p99_ms: requireFiniteNumber(latency, "p99_ms", `${base}.latency.p99_ms`, sourceFile),
      },
      store_delta: {
        get_ops: requireFiniteNumber(storeDelta, "get_ops", `${base}.store_delta.get_ops`, sourceFile),
        get_range_ops: requireFiniteNumber(
          storeDelta,
          "get_range_ops",
          `${base}.store_delta.get_range_ops`,
          sourceFile,
        ),
        get_bytes: requireFiniteNumber(
          storeDelta,
          "get_bytes",
          `${base}.store_delta.get_bytes`,
          sourceFile,
        ),
      },
    };
  });
}

function parseDetachedWorkers(raw: unknown, sourceFile: string): SlateDbDetachedWorkers {
  if (!isRecord(raw)) {
    throw new Error(`${sourceFile}: expected object at "detached_workers"`);
  }
  return {
    l0_flushes: requireFiniteNumber(raw, "l0_flushes", "detached_workers.l0_flushes", sourceFile),
    compactor_ok: requireBoolean(raw, "compactor_ok", "detached_workers.compactor_ok", sourceFile),
    gc_ok: requireBoolean(raw, "gc_ok", "detached_workers.gc_ok", sourceFile),
    wall_ms: requireFiniteNumber(raw, "wall_ms", "detached_workers.wall_ms", sourceFile),
  };
}

function parseSlateDbBench(parsed: Record<string, unknown>, sourceFile: string): RawSlateDbBench {
  const backend = optionalString(parsed, "backend", sourceFile);
  const bucket = optionalString(parsed, "bucket", sourceFile);
  const valueBytes = optionalFiniteNumber(parsed, "value_bytes", sourceFile);
  const flushSweep =
    parsed["flush_sweep"] !== undefined
      ? parseFlushSweep(parsed["flush_sweep"], sourceFile)
      : undefined;
  const cacheComparison =
    parsed["cache_comparison"] !== undefined
      ? parseCacheComparison(parsed["cache_comparison"], sourceFile)
      : undefined;
  const detachedWorkers =
    parsed["detached_workers"] !== undefined
      ? parseDetachedWorkers(parsed["detached_workers"], sourceFile)
      : undefined;

  return {
    lab: "slatedb-oss",
    ...(backend !== undefined ? { backend } : {}),
    ...(bucket !== undefined ? { bucket } : {}),
    ...(valueBytes !== undefined ? { value_bytes: valueBytes } : {}),
    ...(flushSweep !== undefined ? { flush_sweep: flushSweep } : {}),
    ...(cacheComparison !== undefined ? { cache_comparison: cacheComparison } : {}),
    ...(detachedWorkers !== undefined ? { detached_workers: detachedWorkers } : {}),
  };
}

function parseDuckDbCompare(parsed: Record<string, unknown>, sourceFile: string): RawDuckDbCompare {
  const bucket = optionalString(parsed, "bucket", sourceFile);
  const rows = optionalFiniteNumber(parsed, "rows", sourceFile);
  const batchWriteMs = optionalFiniteNumber(parsed, "batch_parquet_write_ms", sourceFile);
  const pointQueries = optionalFiniteNumber(parsed, "point_queries", sourceFile);
  const pointP50Ms = optionalFiniteNumber(parsed, "point_lookup_p50_ms", sourceFile);
  const pointMeanMs = optionalFiniteNumber(parsed, "point_lookup_mean_ms", sourceFile);
  const groupbyMs = optionalFiniteNumber(parsed, "full_groupby_scan_ms", sourceFile);

  return {
    lab: "duckdb-oss-compare",
    ...(bucket !== undefined ? { bucket } : {}),
    ...(rows !== undefined ? { rows } : {}),
    ...(batchWriteMs !== undefined ? { batch_parquet_write_ms: batchWriteMs } : {}),
    ...(pointQueries !== undefined ? { point_queries: pointQueries } : {}),
    ...(pointP50Ms !== undefined ? { point_lookup_p50_ms: pointP50Ms } : {}),
    ...(pointMeanMs !== undefined ? { point_lookup_mean_ms: pointMeanMs } : {}),
    ...(groupbyMs !== undefined ? { full_groupby_scan_ms: groupbyMs } : {}),
  };
}

function normalizeSlateDb(raw: RawSlateDbBench, sourceFile: string): NormalizedReport {
  const sections: Array<{ heading: string; rows: MetricRow[] }> = [];

  if (raw.flush_sweep !== undefined && raw.flush_sweep.length > 0) {
    sections.push({
      heading: "Flush Interval Sweep (Group Commit vs OSS PUTs)",
      rows: raw.flush_sweep.map((r) => ({
        label: `${r.flush_interval_ms}ms`,
        metrics: {
          ops: r.ops,
          concurrency: r.concurrency,
          wall_ms: r.wall_ms,
          ops_per_sec: r.ops_per_sec,
          p50_ms: r.latency.p50_ms,
          p99_ms: r.latency.p99_ms,
          oss_put_ops: r.store_delta.put_ops,
          oss_put_bytes: r.store_delta.put_bytes,
        },
      })),
    });
  }

  if (raw.cache_comparison !== undefined && raw.cache_comparison.length > 0) {
    sections.push({
      heading: "Foyer Cache vs Uncached Reads",
      rows: raw.cache_comparison.map((r) => ({
        label: `${r.cache_mode} / ${r.phase}`,
        metrics: {
          reads: r.reads,
          wall_ms: r.wall_ms,
          p50_ms: r.latency.p50_ms,
          p99_ms: r.latency.p99_ms,
          oss_get_ops: r.store_delta.get_ops,
          oss_range_gets: r.store_delta.get_range_ops,
          oss_get_bytes: r.store_delta.get_bytes,
        },
      })),
    });
  }

  if (raw.detached_workers !== undefined) {
    sections.push({
      heading: "Detached Compactor + GC",
      rows: [
        {
          label: "standalone-workers",
          metrics: {
            l0_flushes: raw.detached_workers.l0_flushes,
            compactor_ok: raw.detached_workers.compactor_ok,
            gc_ok: raw.detached_workers.gc_ok,
            wall_ms: raw.detached_workers.wall_ms,
          },
        },
      ],
    });
  }

  return {
    sourceFile,
    lab: "slatedb-oss",
    title: `SlateDB on ${raw.backend ?? "unknown"} (${raw.bucket ?? "n/a"})`,
    summary: {
      backend: raw.backend ?? "unknown",
      bucket: raw.bucket ?? "n/a",
      value_bytes: raw.value_bytes ?? 0,
    },
    sections,
  };
}

function normalizeDuckDb(raw: RawDuckDbCompare, sourceFile: string): NormalizedReport {
  return {
    sourceFile,
    lab: "duckdb-oss-compare",
    title: `DuckDB + Parquet on OSS (${raw.bucket ?? "n/a"})`,
    summary: {
      bucket: raw.bucket ?? "n/a",
      rows: raw.rows ?? 0,
      batch_parquet_write_ms: raw.batch_parquet_write_ms ?? 0,
      point_lookup_p50_ms: raw.point_lookup_p50_ms ?? 0,
      full_groupby_scan_ms: raw.full_groupby_scan_ms ?? 0,
    },
    sections: [
      {
        heading: "Columnar Parquet Operations over OSS",
        rows: [
          {
            label: "batch_write",
            metrics: { rows: raw.rows ?? 0, latency_ms: raw.batch_parquet_write_ms ?? 0 },
          },
          {
            label: "point_lookup",
            metrics: {
              queries: raw.point_queries ?? 0,
              p50_ms: raw.point_lookup_p50_ms ?? 0,
              mean_ms: raw.point_lookup_mean_ms ?? 0,
            },
          },
          {
            label: "full_groupby_scan",
            metrics: { rows: raw.rows ?? 0, latency_ms: raw.full_groupby_scan_ms ?? 0 },
          },
        ],
      },
    ],
  };
}

function normalizeGeneric(raw: Record<string, unknown>, sourceFile: string): NormalizedReport {
  const lab = typeof raw["lab"] === "string" ? raw["lab"] : basename(sourceFile, ".json");
  const summary: Record<string, string | number | boolean> = {};
  const sections: Array<{ heading: string; rows: MetricRow[] }> = [];

  for (const [key, value] of Object.entries(raw)) {
    if (isPrimitive(value)) {
      summary[key] = value;
    } else if (Array.isArray(value)) {
      const rows: MetricRow[] = [];
      for (const [idx, item] of value.entries()) {
        if (!isRecord(item)) continue;
        const metrics: Record<string, string | number | boolean> = {};
        let label = `#${idx + 1}`;
        for (const [k, v] of Object.entries(item)) {
          if (
            (k === "name" || k === "policy" || k === "label" || k === "id") &&
            typeof v === "string"
          ) {
            label = v;
          } else if (isPrimitive(v)) {
            metrics[k] = v;
          }
        }
        rows.push({ label, metrics });
      }
      if (rows.length > 0) {
        sections.push({ heading: key, rows });
      }
    }
  }

  return {
    sourceFile,
    lab,
    title: typeof raw["title"] === "string" ? raw["title"] : lab,
    summary,
    sections,
  };
}

export function normalizeReport(parsed: unknown, sourceFile: string): NormalizedReport {
  if (!isRecord(parsed)) {
    throw new Error(`Expected JSON object in ${sourceFile}`);
  }
  if (typeof parsed["schema_version"] === "string") {
    if (parsed["schema_version"] === "1.0" || parsed["schema_version"] === "1.1") {
      return normalizeBenchReportV1(parseBenchReportV1(parsed, sourceFile), sourceFile);
    }
    throw new Error(
      `${sourceFile}: unsupported schema_version "${parsed["schema_version"]}"`,
    );
  }
  if (parsed["lab"] === "slatedb-oss") {
    return normalizeSlateDb(parseSlateDbBench(parsed, sourceFile), sourceFile);
  }
  if (parsed["lab"] === "duckdb-oss-compare") {
    return normalizeDuckDb(parseDuckDbCompare(parsed, sourceFile), sourceFile);
  }
  return normalizeGeneric(parsed, sourceFile);
}

const RECURSIVE_SKIP_DIRS = new Set([
  ".git",
  ".venv",
  "venv",
  "node_modules",
  "target",
  "build",
  "rootfs",
  "__pycache__",
  ".mypy_cache",
  ".pytest_cache",
  ".ruff_cache",
  "uv-cache",
]);

function walkCatalogReports(dir: string, out: string[], depth: number): void {
  if (depth > 8) return;
  for (const entry of readdirSync(dir).sort()) {
    const child = join(dir, entry);
    let st;
    try {
      st = statSync(child);
    } catch {
      continue;
    }
    if (st.isDirectory()) {
      if (RECURSIVE_SKIP_DIRS.has(entry)) continue;
      walkCatalogReports(child, out, depth + 1);
    } else if (
      st.isFile() &&
      extname(entry).toLowerCase() === ".json" &&
      entry.toLowerCase().startsWith("bench-report")
    ) {
      out.push(child);
    }
  }
}

export function discoverJsonFiles(
  inputs: readonly string[],
  options?: { readonly recursive?: boolean },
): string[] {
  const recursive = options?.recursive === true;
  const found: string[] = [];
  for (const rawPath of inputs) {
    const abs = resolve(rawPath);
    const st = statSync(abs);
    if (st.isFile() && extname(abs).toLowerCase() === ".json") {
      found.push(abs);
    } else if (st.isDirectory()) {
      if (recursive) {
        walkCatalogReports(abs, found, 0);
      } else {
        for (const entry of readdirSync(abs).sort()) {
          const child = join(abs, entry);
          if (statSync(child).isFile() && extname(child).toLowerCase() === ".json") {
            found.push(child);
          }
        }
      }
    }
  }
  return found;
}

export function loadReports(
  inputs: readonly string[],
  options?: { readonly recursive?: boolean },
): NormalizedReport[] {
  const files = discoverJsonFiles(inputs, options);
  return files.map((filePath) => {
    const content = readFileSync(filePath, "utf8");
    let raw: unknown;
    try {
      raw = JSON.parse(content) as unknown;
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      throw new Error(`Invalid JSON in ${filePath}: ${reason}`, { cause: err });
    }
    return normalizeReport(raw, basename(filePath));
  });
}
