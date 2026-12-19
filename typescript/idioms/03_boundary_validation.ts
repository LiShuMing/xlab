// Idiom 03: Explicit boundary validation (`resolve(request) -> Result<Spec, Error[]>`).
// Treats raw inputs as `unknown`, resolves defaults once at the boundary, and fails loud
// with structured field errors rather than scattering silent fallbacks deep in execution code.

export type RunMode = "offline" | "live";

export interface RunSpec {
  readonly name: string;
  readonly mode: RunMode;
  readonly workers: number;
  readonly seed: number;
  readonly tags: readonly string[];
}

export interface ValidationIssue {
  readonly field: string;
  readonly message: string;
}

export type ValidationResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly issues: readonly ValidationIssue[] };

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const VALID_MODES: ReadonlySet<string> = new Set<RunMode>(["offline", "live"]);

export function resolveRunSpec(raw: unknown): ValidationResult<RunSpec> {
  if (!isRecord(raw)) {
    return { ok: false, issues: [{ field: "$", message: "request must be a JSON object" }] };
  }

  const issues: ValidationIssue[] = [];

  // Required: non-empty name
  let name = "";
  if (typeof raw["name"] !== "string" || raw["name"].trim().length === 0) {
    issues.push({ field: "name", message: "must be a non-empty string" });
  } else {
    name = raw["name"].trim();
  }

  // Optional with explicit boundary default: mode = "offline"
  let mode: RunMode = "offline";
  if (raw["mode"] !== undefined) {
    if (typeof raw["mode"] !== "string" || !VALID_MODES.has(raw["mode"])) {
      issues.push({ field: "mode", message: 'must be "offline" or "live"' });
    } else {
      mode = raw["mode"] as RunMode;
    }
  }

  // Optional with explicit boundary default: workers = 4 (1..64)
  let workers = 4;
  if (raw["workers"] !== undefined) {
    const candidate = raw["workers"];
    if (typeof candidate !== "number" || !Number.isInteger(candidate) || candidate < 1 || candidate > 64) {
      issues.push({ field: "workers", message: "must be an integer in [1, 64]" });
    } else {
      workers = candidate;
    }
  }

  // Optional with explicit boundary default: seed = 42
  let seed = 42;
  if (raw["seed"] !== undefined) {
    const candidate = raw["seed"];
    if (typeof candidate !== "number" || !Number.isInteger(candidate) || candidate < 0) {
      issues.push({ field: "seed", message: "must be a non-negative integer" });
    } else {
      seed = candidate;
    }
  }

  // Optional tags: string[]
  let tags: string[] = [];
  if (raw["tags"] !== undefined) {
    const candidate = raw["tags"];
    if (!Array.isArray(candidate) || candidate.some((t) => typeof t !== "string" || t.trim() === "")) {
      issues.push({ field: "tags", message: "must be an array of non-empty strings" });
    } else {
      tags = [...new Set(candidate.map((t) => t.trim()))];
    }
  }

  if (issues.length > 0) {
    return { ok: false, issues };
  }
  return { ok: true, value: { name, mode, workers, seed, tags } };
}
