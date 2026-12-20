/**
 * CLI entry point for aggregating xlab benchmark JSON reports, computing baseline diffs,
 * and rendering cross-lab catalogs into Markdown or self-contained offline HTML.
 */

import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import { diffNormalizedReports, renderDiffHtml, renderDiffMarkdown } from "./diff.ts";
import { renderMarkdownDocumentHtml } from "./doc_render.ts";
import { loadReports } from "./loader.ts";
import {
  renderCatalogHtml,
  renderCatalogMarkdown,
  renderHtml,
  renderMarkdown,
} from "./render.ts";
import type { ActiveNavTab } from "./theme.ts";

export interface CliOptions {
  readonly inputs: readonly string[];
  readonly format: "markdown" | "html";
  readonly out?: string;
  readonly help: boolean;
  readonly baseline?: string;
  readonly candidate?: string;
  readonly failOnRegression?: number;
  readonly ignoreHostMismatch?: boolean;
  readonly catalog?: boolean;
  readonly doc?: string;
  readonly title?: string;
  readonly tab?: ActiveNavTab;
  readonly chip?: string;
}

const USAGE = [
  "Usage:",
  "  node src/cli.ts --input <file-or-dir> [--input ...] [--format markdown|html] [--out <path>]",
  "  node src/cli.ts --catalog --input <dir> [--format markdown|html] [--out <path>]",
  "  node src/cli.ts --doc <file.md> [--title <text>] [--tab roadmap|changelog] [--out <path.html>]",
  "  node src/cli.ts --baseline <a.json> --candidate <b.json> [--format markdown|html] [--fail-on-regression <pct>] [--ignore-host-mismatch] [--out <path>]",
].join("\n");

export function parseCli(argv: readonly string[]): CliOptions {
  const { values } = parseArgs({
    args: [...argv],
    options: {
      input: { type: "string", multiple: true },
      format: { type: "string" },
      out: { type: "string" },
      baseline: { type: "string" },
      candidate: { type: "string" },
      "fail-on-regression": { type: "string" },
      "ignore-host-mismatch": { type: "boolean", default: false },
      catalog: { type: "boolean", default: false },
      doc: { type: "string" },
      title: { type: "string" },
      tab: { type: "string" },
      chip: { type: "string" },
      help: { type: "boolean", short: "h", default: false },
    },
    strict: true,
    allowPositionals: false,
  });

  if (values["help"] === true) {
    return { inputs: [], format: "markdown", help: true };
  }

  const rawInputs = values["input"];
  const inputs: string[] = [];
  if (Array.isArray(rawInputs)) {
    for (const item of rawInputs) {
      if (typeof item !== "string" || item.trim().length === 0) {
        throw new Error("Option '--input' requires a non-empty file or directory path");
      }
      inputs.push(item);
    }
  }

  const baseline =
    typeof values["baseline"] === "string" && values["baseline"].trim().length > 0
      ? values["baseline"]
      : undefined;
  const candidate =
    typeof values["candidate"] === "string" && values["candidate"].trim().length > 0
      ? values["candidate"]
      : undefined;

  const doc =
    typeof values["doc"] === "string" && values["doc"].trim().length > 0
      ? values["doc"]
      : undefined;
  const title =
    typeof values["title"] === "string" && values["title"].trim().length > 0
      ? values["title"]
      : undefined;
  const chip =
    typeof values["chip"] === "string" && values["chip"].trim().length > 0
      ? values["chip"]
      : undefined;
  const rawTab = values["tab"];
  let tab: ActiveNavTab | undefined;
  if (rawTab !== undefined) {
    if (rawTab !== "dashboard" && rawTab !== "roadmap" && rawTab !== "changelog" && rawTab !== "single") {
      throw new Error(`Unsupported tab: ${String(rawTab)}`);
    }
    tab = rawTab;
  }

  if ((baseline !== undefined) !== (candidate !== undefined)) {
    throw new Error("Options '--baseline' and '--candidate' must be provided together");
  }
  if (baseline === undefined && doc === undefined && inputs.length === 0) {
    throw new Error("Provide at least one --input <json-file-or-dir>");
  }

  const rawFormat = values["format"];
  let format: "markdown" | "html" = "markdown";
  if (rawFormat !== undefined) {
    if (rawFormat !== "markdown" && rawFormat !== "html") {
      throw new Error(`Unsupported format: ${String(rawFormat)} (expected markdown or html)`);
    }
    format = rawFormat;
  }

  const rawOut = values["out"];
  if (rawOut !== undefined && (typeof rawOut !== "string" || rawOut.trim().length === 0)) {
    throw new Error("Option '--out' requires a non-empty output file path");
  }

  let failOnRegression: number | undefined;
  const rawFailPct = values["fail-on-regression"];
  if (rawFailPct !== undefined) {
    const parsed = Number(rawFailPct);
    if (!Number.isFinite(parsed) || parsed < 0) {
      throw new Error("Option '--fail-on-regression' requires a non-negative finite percentage");
    }
    failOnRegression = parsed;
  }

  const ignoreHostMismatch = values["ignore-host-mismatch"] === true;
  const catalog = values["catalog"] === true;

  return {
    inputs,
    format,
    ...(typeof rawOut === "string" ? { out: rawOut } : {}),
    help: false,
    ...(baseline !== undefined ? { baseline } : {}),
    ...(candidate !== undefined ? { candidate } : {}),
    ...(failOnRegression !== undefined ? { failOnRegression } : {}),
    ...(ignoreHostMismatch ? { ignoreHostMismatch: true } : {}),
    ...(catalog ? { catalog: true } : {}),
    ...(doc !== undefined ? { doc } : {}),
    ...(title !== undefined ? { title } : {}),
    ...(tab !== undefined ? { tab } : {}),
    ...(chip !== undefined ? { chip } : {}),
  };
}

function writeOrPrint(output: string, opts: CliOptions, label: string): void {
  if (opts.out !== undefined) {
    mkdirSync(dirname(opts.out), { recursive: true });
    writeFileSync(opts.out, output, "utf8");
    console.log(`Wrote ${opts.format} ${label} to ${opts.out}`);
  } else {
    process.stdout.write(output);
  }
}

function main(): void {
  const opts = parseCli(process.argv.slice(2));
  if (opts.help) {
    console.log(USAGE);
    return;
  }

  if (opts.baseline !== undefined && opts.candidate !== undefined) {
    const baseList = loadReports([opts.baseline]);
    const candList = loadReports([opts.candidate]);
    const baseReport = baseList[0];
    const candReport = candList[0];
    if (baseReport === undefined || candReport === undefined) {
      throw new Error("Failed to load baseline or candidate JSON report");
    }
    const diff = diffNormalizedReports(baseReport, candReport, {
      ...(opts.failOnRegression !== undefined ? { failPct: opts.failOnRegression } : {}),
      ...(opts.ignoreHostMismatch ? { ignoreHostMismatch: true } : {}),
    });
    const output = opts.format === "html" ? renderDiffHtml(diff) : renderDiffMarkdown(diff);
    writeOrPrint(output, opts, `diff (${diff.status})`);
    if (opts.failOnRegression !== undefined && diff.status === "REGRESS") {
      process.exitCode = 1;
    }
    return;
  }

  if (opts.doc !== undefined) {
    const markdown = readFileSync(opts.doc, "utf8");
    const output = renderMarkdownDocumentHtml(markdown, {
      title: opts.title ?? "xlab Documentation",
      activeTab: opts.tab ?? "single",
      ...(opts.chip !== undefined ? { chip: opts.chip } : {}),
    });
    writeOrPrint(output, { ...opts, format: "html" }, `document (${opts.doc})`);
    return;
  }

  const reports = loadReports(opts.inputs, { recursive: opts.catalog === true });
  const output =
    opts.catalog === true
      ? opts.format === "html"
        ? renderCatalogHtml(reports)
        : renderCatalogMarkdown(reports)
      : opts.format === "html"
        ? renderHtml(reports)
        : renderMarkdown(reports);
  writeOrPrint(output, opts, `report (${reports.length} sources)`);
}

const entryArg = process.argv[1];
if (entryArg !== undefined && resolve(entryArg) === fileURLToPath(import.meta.url)) {
  main();
}
