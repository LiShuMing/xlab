// Idiom 05: Unified zero-dependency Mini-WAL MVCC Key-Value Store assignment
// in strict TypeScript (Node 22 native): discriminated unions, Result<T, WalError>,
// Math.imul 32-bit FNV-1a, assertNever exhaustiveness, and binary-searched MVCC history.

import { assertNever } from "./01_type_system.ts";

export type WalErrorKind =
  | "invalid_key"
  | "invalid_value"
  | "malformed_line"
  | "checksum_mismatch"
  | "non_monotonic_seq";

export interface WalError {
  readonly line?: number;
  readonly kind: WalErrorKind;
  readonly detail: string;
}

export type WalResult<T> =
  | { readonly ok: true; readonly value: T }
  | { readonly ok: false; readonly error: WalError };

export type WalRecord =
  | { readonly op: "PUT"; readonly seq: number; readonly key: string; readonly value: string }
  | { readonly op: "DEL"; readonly seq: number; readonly key: string };

export interface CompactReport {
  readonly beforeRecords: number;
  readonly afterRecords: number;
}

interface VersionEntry {
  readonly seq: number;
  readonly value: string | undefined;
}

const UTF8 = new TextEncoder();

export function fnv1a32Hex(payload: string): string {
  let hash = 0x811c9dc5;
  for (const byte of UTF8.encode(payload)) {
    hash ^= byte;
    hash = Math.imul(hash, 0x01000193) >>> 0;
  }
  return hash.toString(16).padStart(8, "0");
}

function validateKey(key: string, line?: number): WalError | null {
  if (key.length === 0 || /[\s#]/.test(key)) {
    return line !== undefined
      ? { line, kind: "invalid_key", detail: `invalid key ${JSON.stringify(key)}` }
      : { kind: "invalid_key", detail: `invalid key ${JSON.stringify(key)}` };
  }
  return null;
}

function validateValue(value: string, line?: number): WalError | null {
  if (/[\r\n#]/.test(value)) {
    return line !== undefined
      ? { line, kind: "invalid_value", detail: "value must not contain newline or '#'" }
      : { kind: "invalid_value", detail: "value must not contain newline or '#'" };
  }
  return null;
}

function encodeRecord(rec: WalRecord): string {
  let payload: string;
  switch (rec.op) {
    case "PUT":
      payload = `PUT ${rec.seq} ${rec.key} ${rec.value}`;
      break;
    case "DEL":
      payload = `DEL ${rec.seq} ${rec.key}`;
      break;
    default:
      return assertNever(rec);
  }
  return `${payload} #${fnv1a32Hex(payload)}`;
}

function parseLine(line: string, lineNo: number): WalResult<WalRecord> {
  const sep = line.lastIndexOf(" #");
  if (sep < 0) {
    return { ok: false, error: { line: lineNo, kind: "malformed_line", detail: "missing ' #crc'" } };
  }
  const payload = line.slice(0, sep);
  const gotCrc = line.slice(sep + 2);
  if (gotCrc.length !== 8) {
    return {
      ok: false,
      error: { line: lineNo, kind: "malformed_line", detail: "crc must be 8 hex chars" },
    };
  }
  const wantCrc = fnv1a32Hex(payload);
  if (gotCrc !== wantCrc) {
    return {
      ok: false,
      error: { line: lineNo, kind: "checksum_mismatch", detail: `got ${gotCrc}, want ${wantCrc}` },
    };
  }

  const firstSpace = payload.indexOf(" ");
  if (firstSpace < 0) {
    return { ok: false, error: { line: lineNo, kind: "malformed_line", detail: "missing seq" } };
  }
  const op = payload.slice(0, firstSpace);
  const secondSpace = payload.indexOf(" ", firstSpace + 1);
  if (secondSpace < 0) {
    return { ok: false, error: { line: lineNo, kind: "malformed_line", detail: "missing key" } };
  }
  const seqStr = payload.slice(firstSpace + 1, secondSpace);
  const seq = Number(seqStr);
  if (!Number.isSafeInteger(seq) || seq <= 0 || String(seq) !== seqStr) {
    return {
      ok: false,
      error: { line: lineNo, kind: "malformed_line", detail: `invalid seq ${seqStr}` },
    };
  }
  const rest = payload.slice(secondSpace + 1);

  if (op === "PUT") {
    const keyEnd = rest.indexOf(" ");
    if (keyEnd < 0) {
      return { ok: false, error: { line: lineNo, kind: "malformed_line", detail: "PUT missing value" } };
    }
    const key = rest.slice(0, keyEnd);
    const value = rest.slice(keyEnd + 1);
    const keyErr = validateKey(key, lineNo);
    if (keyErr) return { ok: false, error: keyErr };
    const valErr = validateValue(value, lineNo);
    if (valErr) return { ok: false, error: valErr };
    return { ok: true, value: { op: "PUT", seq, key, value } };
  }

  if (op === "DEL") {
    const keyErr = validateKey(rest, lineNo);
    if (keyErr) return { ok: false, error: keyErr };
    return { ok: true, value: { op: "DEL", seq, key: rest } };
  }

  return { ok: false, error: { line: lineNo, kind: "malformed_line", detail: `unknown op ${op}` } };
}

export class WalKvStore {
  #seq = 0;
  #wal: WalRecord[] = [];
  #history = new Map<string, VersionEntry[]>();

  get seq(): number {
    return this.#seq;
  }

  put(key: string, value: string): WalResult<number> {
    const keyErr = validateKey(key);
    if (keyErr) return { ok: false, error: keyErr };
    const valErr = validateValue(value);
    if (valErr) return { ok: false, error: valErr };
    this.#seq += 1;
    this.#apply({ op: "PUT", seq: this.#seq, key, value });
    return { ok: true, value: this.#seq };
  }

  delete(key: string): WalResult<number> {
    const keyErr = validateKey(key);
    if (keyErr) return { ok: false, error: keyErr };
    this.#seq += 1;
    this.#apply({ op: "DEL", seq: this.#seq, key });
    return { ok: true, value: this.#seq };
  }

  #apply(rec: WalRecord): void {
    this.#wal.push(rec);
    let list = this.#history.get(rec.key);
    if (list === undefined) {
      list = [];
      this.#history.set(rec.key, list);
    }
    switch (rec.op) {
      case "PUT":
        list.push({ seq: rec.seq, value: rec.value });
        break;
      case "DEL":
        list.push({ seq: rec.seq, value: undefined });
        break;
      default:
        assertNever(rec);
    }
  }

  get(key: string): string | undefined {
    return this.getAt(key, this.#seq);
  }

  getAt(key: string, snapshotSeq: number): string | undefined {
    const versions = this.#history.get(key);
    if (!versions || versions.length === 0) return undefined;
    let lo = 0;
    let hi = versions.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      const entry = versions[mid];
      if (entry && entry.seq <= snapshotSeq) {
        lo = mid + 1;
      } else {
        hi = mid;
      }
    }
    if (lo === 0) return undefined;
    return versions[lo - 1]?.value;
  }

  scanPrefix(prefix: string): Array<readonly [string, string]> {
    const keys: string[] = [];
    for (const [k, versions] of this.#history) {
      if (k.startsWith(prefix) && versions[versions.length - 1]?.value !== undefined) {
        keys.push(k);
      }
    }
    keys.sort();
    const out: Array<readonly [string, string]> = [];
    for (const k of keys) {
      const v = this.get(k);
      if (v !== undefined) {
        out.push([k, v]);
      }
    }
    return out;
  }

  encodeWal(): string {
    return this.#wal.map((rec) => `${encodeRecord(rec)}\n`).join("");
  }

  compact(): CompactReport {
    const beforeRecords = this.#wal.length;
    const fresh = new WalKvStore();
    for (const [k, v] of this.scanPrefix("")) {
      fresh.put(k, v);
    }
    this.#seq = fresh.#seq;
    this.#wal = fresh.#wal;
    this.#history = fresh.#history;
    return { beforeRecords, afterRecords: this.#wal.length };
  }

  static replay(walText: string): WalResult<WalKvStore> {
    const store = new WalKvStore();
    const lines = walText.split("\n");
    for (let i = 0; i < lines.length; i += 1) {
      const raw = lines[i];
      if (raw === undefined) continue;
      const line = raw.endsWith("\r") ? raw.slice(0, -1) : raw;
      if (line.trim().length === 0) continue;
      const parsed = parseLine(line, i + 1);
      if (!parsed.ok) return parsed;
      if (parsed.value.seq <= store.#seq) {
        return {
          ok: false,
          error: {
            line: i + 1,
            kind: "non_monotonic_seq",
            detail: `seq ${parsed.value.seq} <= previous ${store.#seq}`,
          },
        };
      }
      store.#seq = parsed.value.seq;
      store.#apply(parsed.value);
    }
    return { ok: true, value: store };
  }
}
