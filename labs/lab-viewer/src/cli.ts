/**
 * CLI entry point for aggregating xlab benchmark JSON reports into Markdown or HTML.
 *
 * Accepts one or more `--input` files/directories conforming to `bench-report-v1`
 * or supported lab report schemas and writes static output without runtime dependencies.
 */

import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";

import { loadReports } from "./loader.ts";
import { renderHtml, renderMarkdown } from "./render.ts";

export interface CliOptions {
  readonly inputs: readonly string[];
  readonly format: "markdown" | "html";
  readonly out?: string;
  readonly help: boolean;
}

const USAGE =
  "Usage: tsx src/cli.ts --input <file-or-dir> [--input ...] [--format markdown|html] [--out <path>]";

export function parseCli(argv: readonly string[]): CliOptions {
  const { values } = parseArgs({
    args: [...argv],
    options: {
      input: { type: "string", multiple: true },
      format: { type: "string" },
      out: { type: "string" },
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

  if (inputs.length === 0) {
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

  return typeof rawOut === "string"
    ? { inputs, format, out: rawOut, help: false }
    : { inputs, format, help: false };
}

function main(): void {
  const opts = parseCli(process.argv.slice(2));
  if (opts.help) {
    console.log(USAGE);
    return;
  }

  const reports = loadReports(opts.inputs);
  const output = opts.format === "html" ? renderHtml(reports) : renderMarkdown(reports);

  if (opts.out !== undefined) {
    mkdirSync(dirname(opts.out), { recursive: true });
    writeFileSync(opts.out, output, "utf8");
    console.log(`Wrote ${opts.format} report (${reports.length} sources) to ${opts.out}`);
  } else {
    process.stdout.write(output);
  }
}

const entryArg = process.argv[1];
if (entryArg !== undefined && resolve(entryArg) === fileURLToPath(import.meta.url)) {
  main();
}
