"""Lightweight stdlib OTLP HTTP/protobuf loopback sink for E2E trace verification.

Used during self-contained E2E runs so labs/datus-lab can prove that Datus's
OpenTelemetry exporter delivers real /v1/traces spans without modifying or
interfering with any external Jaeger / labs/llm-observability instance.
"""

from __future__ import annotations

import gzip
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any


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


class OtlpLoopbackSink:
    """Ephemeral 127.0.0.1 HTTP receiver for OTLP /v1/traces batches."""

    def __init__(self, expected_service: str = "datus-agent-lab", host: str = "127.0.0.1", port: int = 0):
        self.expected_service = expected_service.encode("utf-8")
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

    def start(self) -> "OtlpLoopbackSink":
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
                batch = CapturedOtlpBatch(
                    received_at_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    path=self.path,
                    content_type=(self.headers.get("Content-Type") or "").strip(),
                    content_encoding=encoding or "identity",
                    raw_bytes=len(raw),
                    decoded_bytes=len(decoded),
                    service_marker_seen=sink.expected_service in decoded,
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

    def __enter__(self) -> "OtlpLoopbackSink":
        return self.start()

    def __exit__(self, *_: Any) -> None:
        self.stop()

    def summary(self) -> dict[str, Any]:
        """Return aggregated non-secret capture statistics."""
        with self._lock:
            batches = list(self._batches)
        return {
            "requests": len(batches),
            "total_raw_bytes": sum(b.raw_bytes for b in batches),
            "total_decoded_bytes": sum(b.decoded_bytes for b in batches),
            "content_types": sorted({b.content_type for b in batches if b.content_type}),
            "service_marker_seen": any(b.service_marker_seen for b in batches),
        }
