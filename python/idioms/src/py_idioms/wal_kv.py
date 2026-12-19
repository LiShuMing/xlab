"""Unified zero-dependency Mini-WAL MVCC Key-Value Store assignment in idiomatic Python 3.11+.

Uses frozen/slotted dataclasses, structural pattern matching (`match`/`case`),
`bisect_right` O(log V) MVCC snapshot lookup, and byte-identical FNV-1a 32-bit wire format.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass


class WalError(ValueError):
    """Structured WAL validation or replay error with optional 1-based line number."""

    def __init__(self, kind: str, detail: str, *, line: int | None = None) -> None:
        prefix = f"wal line {line} ({kind})" if line is not None else f"wal ({kind})"
        super().__init__(f"{prefix}: {detail}")
        self.kind = kind
        self.detail = detail
        self.line = line


@dataclass(frozen=True, slots=True)
class PutRecord:
    seq: int
    key: str
    value: str


@dataclass(frozen=True, slots=True)
class DelRecord:
    seq: int
    key: str


WalRecord = PutRecord | DelRecord


@dataclass(frozen=True, slots=True)
class CompactReport:
    before_records: int
    after_records: int


def fnv1a_32_hex(payload: str) -> str:
    """Compute canonical 8-hex-digit 32-bit FNV-1a checksum over UTF-8 bytes."""
    h = 0x811C9DC5
    for b in payload.encode("utf-8"):
        h = ((h ^ b) * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def _validate_key(key: str, *, line: int | None = None) -> None:
    if not key or any(ch in key for ch in (" ", "\t", "\r", "\n", "#")):
        raise WalError("invalid_key", f"invalid key {key!r}", line=line)


def _validate_value(value: str, *, line: int | None = None) -> None:
    if any(ch in value for ch in ("\r", "\n", "#")):
        raise WalError("invalid_value", "value must not contain newline or '#'", line=line)


def _encode_record(rec: WalRecord) -> str:
    match rec:
        case PutRecord(seq, key, value):
            payload = f"PUT {seq} {key} {value}"
        case DelRecord(seq, key):
            payload = f"DEL {seq} {key}"
    return f"{payload} #{fnv1a_32_hex(payload)}"


def _parse_line(line: str, line_no: int) -> WalRecord:
    sep = line.rfind(" #")
    if sep < 0:
        raise WalError("malformed_line", "missing ' #crc'", line=line_no)
    payload, got_crc = line[:sep], line[sep + 2 :]
    if len(got_crc) != 8:
        raise WalError("malformed_line", "crc must be 8 hex chars", line=line_no)
    want_crc = fnv1a_32_hex(payload)
    if got_crc != want_crc:
        raise WalError("checksum_mismatch", f"got {got_crc}, want {want_crc}", line=line_no)

    parts = payload.split(" ", 2)
    if len(parts) < 3:
        raise WalError("malformed_line", "expected '<OP> <seq> <key> ...'", line=line_no)
    op_str, seq_str, rest = parts
    try:
        seq = int(seq_str)
    except ValueError as exc:
        raise WalError("malformed_line", f"invalid seq {seq_str!r}", line=line_no) from exc
    if seq <= 0:
        raise WalError("malformed_line", f"seq must be positive, got {seq}", line=line_no)

    match op_str:
        case "PUT":
            if " " not in rest:
                raise WalError("malformed_line", "PUT missing value", line=line_no)
            key, value = rest.split(" ", 1)
            _validate_key(key, line=line_no)
            _validate_value(value, line=line_no)
            return PutRecord(seq=seq, key=key, value=value)
        case "DEL":
            _validate_key(rest, line=line_no)
            return DelRecord(seq=seq, key=rest)
        case _:
            raise WalError("malformed_line", f"unknown op {op_str!r}", line=line_no)


class WalKvStore:
    """Append-only WAL-backed MVCC key-value engine."""

    __slots__ = ("_history_seqs", "_history_vals", "_seq", "_wal")

    def __init__(self) -> None:
        self._seq: int = 0
        self._wal: list[WalRecord] = []
        self._history_seqs: dict[str, list[int]] = {}
        self._history_vals: dict[str, list[str | None]] = {}

    @property
    def seq(self) -> int:
        return self._seq

    def put(self, key: str, value: str) -> int:
        _validate_key(key)
        _validate_value(value)
        self._seq += 1
        rec = PutRecord(seq=self._seq, key=key, value=value)
        self._apply(rec)
        return self._seq

    def delete(self, key: str) -> int:
        _validate_key(key)
        self._seq += 1
        rec = DelRecord(seq=self._seq, key=key)
        self._apply(rec)
        return self._seq

    def _apply(self, rec: WalRecord) -> None:
        self._wal.append(rec)
        match rec:
            case PutRecord(seq, key, value):
                self._history_seqs.setdefault(key, []).append(seq)
                self._history_vals.setdefault(key, []).append(value)
            case DelRecord(seq, key):
                self._history_seqs.setdefault(key, []).append(seq)
                self._history_vals.setdefault(key, []).append(None)

    def get(self, key: str) -> str | None:
        return self.get_at(key, self._seq)

    def get_at(self, key: str, snapshot_seq: int) -> str | None:
        seqs = self._history_seqs.get(key)
        if not seqs:
            return None
        idx = bisect_right(seqs, snapshot_seq)
        if idx == 0:
            return None
        return self._history_vals[key][idx - 1]

    def scan_prefix(self, prefix: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for key in sorted(self._history_seqs):
            if not key.startswith(prefix):
                continue
            val = self._history_vals[key][-1]
            if val is not None:
                out.append((key, val))
        return out

    def encode_wal(self) -> str:
        return "".join(f"{_encode_record(rec)}\n" for rec in self._wal)

    def compact(self) -> CompactReport:
        before = len(self._wal)
        fresh = WalKvStore()
        for key, value in self.scan_prefix(""):
            fresh.put(key, value)
        self._seq = fresh._seq
        self._wal = fresh._wal
        self._history_seqs = fresh._history_seqs
        self._history_vals = fresh._history_vals
        return CompactReport(before_records=before, after_records=len(self._wal))

    @classmethod
    def replay(cls, wal_text: str) -> WalKvStore:
        store = cls()
        for line_no, raw in enumerate(wal_text.splitlines(), start=1):
            line = raw.rstrip("\r")
            if not line.strip():
                continue
            rec = _parse_line(line, line_no)
            if rec.seq <= store._seq:
                raise WalError(
                    "non_monotonic_seq",
                    f"seq {rec.seq} <= previous {store._seq}",
                    line=line_no,
                )
            store._seq = rec.seq
            store._apply(rec)
        return store
