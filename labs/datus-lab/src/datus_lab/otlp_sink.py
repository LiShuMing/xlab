"""Lightweight stdlib OTLP HTTP/protobuf loopback sink & wire decoder for E2E verification.

Used during self-contained E2E runs so labs/datus-lab can prove that Datus's
OpenTelemetry exporter delivers real /v1/traces spans (and inspect decoded span
names, service names, trace counts, and latency percentiles) without external
protobuf packages or interfering with any external Jaeger instance.
"""

from __future__ import annotations

import gzip
import json
import math
import struct
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


@dataclass(frozen=True)
class DecodedSpan:
    """One decoded OpenTelemetry Span extracted from OTLP protobuf or JSON."""

    service_name: str
    span_name: str
    trace_id: str
    span_id: str
    start_time_unix_nano: int
    end_time_unix_nano: int
    status_code: int = 0

    @property
    def duration_ms(self) -> float:
        if self.end_time_unix_nano >= self.start_time_unix_nano > 0:
            return (self.end_time_unix_nano - self.start_time_unix_nano) / 1e6
        return 0.0


# ---------------------------------------------------------------------------
# Pure-stdlib OTLP Protobuf Wire Decoder (ExportTraceServiceRequest)
# ---------------------------------------------------------------------------


def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    n = len(buf)
    while pos < n:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if (b & 0x80) == 0:
            return result, pos
        shift += 7
        if shift > 70:
            raise ValueError("malformed protobuf varint")
    raise ValueError("truncated protobuf varint")


def _iter_pb_fields(buf: bytes) -> list[tuple[int, int, Any]]:
    """Decode top-level protobuf fields as (field_number, wire_type, value)."""
    fields: list[tuple[int, int, Any]] = []
    pos = 0
    n = len(buf)
    while pos < n:
        tag, pos = _read_varint(buf, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if field_num == 0:
            raise ValueError("invalid protobuf field number 0")
        if wire_type == 0:  # varint
            val, pos = _read_varint(buf, pos)
            fields.append((field_num, wire_type, val))
        elif wire_type == 1:  # 64-bit fixed
            if pos + 8 > n:
                raise ValueError("truncated fixed64")
            (val,) = struct.unpack_from("<Q", buf, pos)
            pos += 8
            fields.append((field_num, wire_type, val))
        elif wire_type == 2:  # length-delimited
            length, pos = _read_varint(buf, pos)
            if pos + length > n:
                raise ValueError("truncated length-delimited field")
            fields.append((field_num, wire_type, buf[pos : pos + length]))
            pos += length
        elif wire_type == 5:  # 32-bit fixed
            if pos + 4 > n:
                raise ValueError("truncated fixed32")
            (val,) = struct.unpack_from("<I", buf, pos)
            pos += 4
            fields.append((field_num, wire_type, val))
        else:
            raise ValueError(f"unsupported protobuf wire type {wire_type}")
    return fields


def _extract_service_name_pb(resource_bytes: bytes) -> str:
    """Extract `service.name` string attribute from OTLP Resource protobuf."""
    for fnum, wtype, val in _iter_pb_fields(resource_bytes):
        if fnum != 1 or wtype != 2:
            continue
        key = ""
        str_val = ""
        for kf, kw, kv in _iter_pb_fields(val):
            if kf == 1 and kw == 2:
                key = kv.decode("utf-8", errors="replace")
            elif kf == 2 and kw == 2:
                for af, aw, av in _iter_pb_fields(kv):
                    if af == 1 and aw == 2:
                        str_val = av.decode("utf-8", errors="replace")
        if key == "service.name" and str_val:
            return str_val
    return ""


def _decode_span_pb(span_bytes: bytes, service_name: str) -> DecodedSpan:
    trace_id = ""
    span_id = ""
    name = ""
    start_ns = 0
    end_ns = 0
    status_code = 0
    for fnum, wtype, val in _iter_pb_fields(span_bytes):
        if fnum == 1 and wtype == 2:
            trace_id = val.hex()
        elif fnum == 2 and wtype == 2:
            span_id = val.hex()
        elif fnum == 5 and wtype == 2:
            name = val.decode("utf-8", errors="replace")
        elif fnum == 7 and wtype in (0, 1):
            start_ns = int(val)
        elif fnum == 8 and wtype in (0, 1):
            end_ns = int(val)
        elif fnum == 15 and wtype == 2:
            for sf, sw, sv in _iter_pb_fields(val):
                if sf == 3 and sw == 0:
                    status_code = int(sv)
    return DecodedSpan(
        service_name=service_name,
        span_name=name,
        trace_id=trace_id,
        span_id=span_id,
        start_time_unix_nano=start_ns,
        end_time_unix_nano=end_ns,
        status_code=status_code,
    )


def _decode_otlp_json(payload: bytes) -> list[DecodedSpan]:
    doc = json.loads(payload.decode("utf-8"))
    spans: list[DecodedSpan] = []
    for rs in doc.get("resourceSpans", []):
        svc = ""
        for attr in rs.get("resource", {}).get("attributes", []):
            if attr.get("key") == "service.name":
                svc = str(attr.get("value", {}).get("stringValue", ""))
        for ss in rs.get("scopeSpans", []):
            for sp in ss.get("spans", []):
                spans.append(
                    DecodedSpan(
                        service_name=svc,
                        span_name=str(sp.get("name", "")),
                        trace_id=str(sp.get("traceId", "")),
                        span_id=str(sp.get("spanId", "")),
                        start_time_unix_nano=int(sp.get("startTimeUnixNano", 0) or 0),
                        end_time_unix_nano=int(sp.get("endTimeUnixNano", 0) or 0),
                        status_code=int(sp.get("status", {}).get("code", 0) or 0),
                    )
                )
    return spans


def decode_otlp_traces(payload: bytes, content_type: str = "") -> list[DecodedSpan]:
    """Decode OTLP ExportTraceServiceRequest spans from protobuf or JSON bytes.

    Returns an empty list on unrecognized/non-OTLP smoke payloads so callers can
    safely fall back to raw marker checks without failing capture.
    """
    if not payload:
        return []
    ct = content_type.lower()
    if "json" in ct or payload.lstrip().startswith(b"{"):
        try:
            return _decode_otlp_json(payload)
        except (ValueError, KeyError, TypeError):
            return []
    try:
        spans: list[DecodedSpan] = []
        for fnum, wtype, rs_bytes in _iter_pb_fields(payload):
            if fnum != 1 or wtype != 2:
                continue
            service_name = ""
            scope_blobs: list[bytes] = []
            for rsf, rsw, rsv in _iter_pb_fields(rs_bytes):
                if rsf == 1 and rsw == 2:
                    service_name = _extract_service_name_pb(rsv)
                elif rsf == 2 and rsw == 2:
                    scope_blobs.append(rsv)
            for sb in scope_blobs:
                for ssf, ssw, ssv in _iter_pb_fields(sb):
                    if ssf == 2 and ssw == 2:
                        spans.append(_decode_span_pb(ssv, service_name))
        return spans
    except (ValueError, struct.error):
        return []


def _percentile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = max(0, min(len(sorted_vals) - 1, math.ceil(q * len(sorted_vals)) - 1))
    return round(sorted_vals[idx], 3)


@dataclass(frozen=True)
class CapturedOtlpBatch:
    """Metadata recorded for one received OTLP HTTP export request."""

    received_at_utc: str
    path: str
    content_type: str
    content_encoding: str
    raw_bytes: int
    decoded_bytes: int
    service_marker_seen: bool
    decoded_spans: tuple[DecodedSpan, ...] = ()


class OtlpLoopbackSink:
    """Ephemeral 127.0.0.1 HTTP receiver for OTLP /v1/traces batches."""

    def __init__(
        self, expected_service: str = "datus-agent-lab", host: str = "127.0.0.1", port: int = 0
    ):
        self.expected_service = expected_service.encode("utf-8")
        self.expected_service_str = expected_service
        self.host = host
        self._requested_port = port
        self._lock = threading.Lock()
        self._batches: list[CapturedOtlpBatch] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        if self._server is None:
            raise RuntimeError("OtlpLoopbackSink is not running")
        return int(self._server.server_address[1])

    @property
    def endpoint(self) -> str:
        return f"http://{self.host}:{self.port}/v1/traces"

    def start(self) -> OtlpLoopbackSink:
        if self._server is not None:
            return self
        sink = self

        class _Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0") or "0")
                raw = self.rfile.read(length) if length > 0 else b""
                encoding = (self.headers.get("Content-Encoding") or "").strip().lower()
                decoded = raw
                if encoding == "gzip" and raw:
                    try:
                        decoded = gzip.decompress(raw)
                    except OSError:
                        decoded = raw
                content_type = (self.headers.get("Content-Type") or "").strip()
                spans = tuple(decode_otlp_traces(decoded, content_type=content_type))
                marker_seen = sink.expected_service in decoded or any(
                    sp.service_name == sink.expected_service_str for sp in spans
                )
                batch = CapturedOtlpBatch(
                    received_at_utc=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    path=self.path,
                    content_type=content_type,
                    content_encoding=encoding or "identity",
                    raw_bytes=len(raw),
                    decoded_bytes=len(decoded),
                    service_marker_seen=marker_seen,
                    decoded_spans=spans,
                )
                with sink._lock:
                    sink._batches.append(batch)
                body = b"{}"
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = ThreadingHTTPServer((self.host, self._requested_port), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> OtlpLoopbackSink:
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop()

    def summary(self) -> dict[str, Any]:
        """Return aggregated non-secret capture and decoded span latency statistics."""
        with self._lock:
            batches = list(self._batches)
        all_spans = [sp for b in batches for sp in b.decoded_spans]
        durations = sorted(sp.duration_ms for sp in all_spans)
        return {
            "requests": len(batches),
            "total_raw_bytes": sum(b.raw_bytes for b in batches),
            "total_decoded_bytes": sum(b.decoded_bytes for b in batches),
            "content_types": sorted({b.content_type for b in batches if b.content_type}),
            "service_marker_seen": any(b.service_marker_seen for b in batches),
            "decoded_span_count": len(all_spans),
            "unique_traces": len({sp.trace_id for sp in all_spans if sp.trace_id}),
            "service_names": sorted({sp.service_name for sp in all_spans if sp.service_name}),
            "span_names": sorted({sp.span_name for sp in all_spans if sp.span_name}),
            "span_duration_p50_ms": _percentile(durations, 0.50),
            "span_duration_p95_ms": _percentile(durations, 0.95),
            "span_duration_max_ms": round(durations[-1], 3) if durations else 0.0,
        }
