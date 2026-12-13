import json
import threading
from argparse import Namespace
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from llm_observe import benchmark, client, manager
from llm_observe.benchmark import distribution, measurements


@pytest.fixture
def endpoint(tmp_path, monkeypatch):
    (tmp_path / "artifacts").mkdir()
    monkeypatch.setattr(benchmark, "LOCAL", tmp_path)
    monkeypatch.setattr(client, "LOCAL", tmp_path)
    monkeypatch.setattr(manager, "STATE", tmp_path / "services.json")
    monkeypatch.setattr(benchmark.model, "PROCESS", tmp_path / "process.json")
    monkeypatch.setattr(client, "provider", lambda *_: pytest.fail("unexpected OTLP provider"))
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((body, self.headers))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            choice = {"delta": {"content": "合成"}, "finish_reason": "stop"}
            if body.get("return_token_ids"):
                choice["token_ids"] = [7, 8]
            self.wfile.write(b"data: " + json.dumps({"choices": [choice]}).encode() + b"\n\n")
            if body["model"] == "usage":
                self.wfile.write(b'data: {"choices":[],"usage":{"completion_tokens":2}}\n\n')
            if body["model"] != "truncated":
                self.wfile.write(b"data: [DONE]\n\n")

        def log_message(self, *_):
            pass

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, args=(0.01,))
        thread.start()
        try:
            yield (
                Namespace(
                    model_url=f"http://127.0.0.1:{server.server_port}",
                    model="generic",
                    prompt="fixture",
                    max_tokens=32,
                    backend="openai",
                    condition="bare",
                    warmups=1,
                    rounds=2,
                ),
                requests,
            )
        finally:
            server.shutdown()
            thread.join(timeout=2)


def test_direct_openai_excludes_warmups_and_never_invents_tokens(endpoint):
    args, requests = endpoint
    report = benchmark.benchmark(args)
    assert len(requests) == 3
    for body, headers in requests:
        assert "chat_template_kwargs" not in body and "return_token_ids" not in body
        assert "traceparent" not in headers and "tracestate" not in headers
    assert not report["server_tracing_verified"]
    assert report["metrics"]["first_visible_ms"]["n"] == 2
    for name in ("ttft_ms", "completion_tokens", "e2e_tokens_s", "tpot_ms"):
        assert report["metrics"][name] == {"n": 0, "p50": None, "p95": None}


def test_monitored_keeps_client_export_off(endpoint, monkeypatch):
    args, _ = endpoint
    args.condition = "monitored"
    args.model = "usage"
    manager.STATE.write_text(json.dumps({"model_url": args.model_url, "run_id": "monitor"}))
    monkeypatch.setattr(manager, "status", lambda: 0)
    report = benchmark.benchmark(args)
    assert report["metrics"]["completion_tokens"]["p50"] == 2
    assert report["metrics"]["e2e_tokens_s"]["n"] == 2
    assert report["metrics"]["ttft_ms"]["n"] == 0


def test_strict_vllm_requires_matching_ids_and_usage(endpoint):
    args, requests = endpoint
    args.backend = "vllm"
    with pytest.raises(ValueError, match="validation failed"):
        benchmark.benchmark(args)
    assert len(requests) == 1
    args.model = "usage"
    report = benchmark.benchmark(args)
    assert report["output_id_variants"] == 1
    assert report["metrics"]["ttft_ms"]["n"] == 2
    assert report["metrics"]["tpot_ms"]["n"] == 0


def test_missing_done_is_archived_without_retry(endpoint, tmp_path):
    args, requests = endpoint
    args.model = "truncated"
    with pytest.raises(ValueError, match="no generation retry"):
        benchmark.benchmark(args)
    assert len(requests) == 1
    failure = next((tmp_path / "artifacts").glob("benchmark-*/failure.json"))
    assert json.loads(failure.read_text())["completed"] == 0


def test_conditions_rejected_before_generation(endpoint):
    args, requests = endpoint
    args.condition = "compact"
    with pytest.raises(ValueError, match="vLLM"):
        benchmark.benchmark(args)
    args.condition = "bare"
    manager.STATE.write_text("{}")
    with pytest.raises(RuntimeError, match="stopped"):
        benchmark.benchmark(args)
    args.model_url = "https://example.com"
    with pytest.raises(ValueError, match="localhost"):
        benchmark.benchmark(args)
    assert not requests


def test_token_timing_uses_first_and_last_token_not_done():
    values = measurements(
        {
            "started_ns": 0,
            "first_token_ns": 10_000_000,
            "last_token_ns": 40_000_000,
            "done_ns": 50_000_000,
            "output_token_ids": [1, 2, 3, 4],
            "usage": {"completion_tokens": 4},
        }
    )
    assert values["tpot_ms"] == 10
    assert values["decode_tokens_s"] == 100
    assert values["e2e_tokens_s"] == 80
    assert distribution(list(range(20, 0, -1))) == {"n": 20, "p50": 10.5, "p95": 19}


def test_offline_compare_checks_budget_and_workload_without_generation(endpoint, tmp_path):
    args, requests = endpoint
    paths = []
    for latency in (10, 12):
        benchmark.benchmark(args)
        path = next(p for p in (tmp_path / "artifacts").glob("benchmark-*") if p not in paths)
        paths.append(path)
        report = json.loads((path / "report.json").read_text())
        report["metrics"]["e2e_ms"]["p50"] = latency
        (path / "report.json").write_text(json.dumps(report))
    before, after = map(str, paths)
    result = benchmark.compare(before, after)
    assert result["change_pct"]["e2e_ms"]["p50"] == pytest.approx(20)
    assert "ttft_ms" not in result["change_pct"]
    with pytest.raises(RuntimeError, match="regression"):
        benchmark.compare(before, after, 10)
    rows = json.loads((paths[1] / "rows.json").read_text())
    rows[1]["content_sha256"] = "other"
    (paths[1] / "rows.json").write_text(json.dumps(rows))
    with pytest.raises(ValueError, match="Output"):
        benchmark.compare(before, after)
    assert len(requests) == 6


@pytest.mark.parametrize("mode", ["base", "off", "compact", "full"])
def test_managed_traces_must_match_run_and_mode(mode, endpoint, tmp_path, monkeypatch):
    args, requests = endpoint
    args.backend, args.condition, args.warmups, args.rounds = "vllm", mode, 0, 1
    manager.STATE.write_text(json.dumps({"model_url": args.model_url, "run_id": "monitor"}))
    monkeypatch.setattr(manager, "status", lambda: 0)
    monkeypatch.setattr(benchmark.model, "PROFILE", tmp_path / "profile.json")
    monkeypatch.setattr(benchmark.model, "matches", lambda _: True)
    monkeypatch.setattr(benchmark.model, "listener", lambda _: 7)
    benchmark.model.PROFILE.write_text(json.dumps({"instrument": mode != "base"}))
    benchmark.model.PROCESS.write_text(
        json.dumps(
            {
                "api": {"pid": 7},
                "model_url": args.model_url,
                "run_id": "active",
            }
        )
    )
    core = {
        "operationName": "core.request",
        "tags": [
            {"key": "llm.trace_mode", "value": mode},
            {"key": "llm.run_id", "value": "active"},
        ],
    }
    spans = [core] if mode in {"compact", "full"} else []

    def synthetic(*positional, **options):
        assert options["require_server_traces"]
        assert options["trace_mode"] == ("off" if mode == "base" else mode)
        (tmp_path / "summary.json").write_text(
            json.dumps(
                {
                    "clock_difference_ms": 0,
                    "usage": {"completion_tokens": 1},
                    "started_ns": 0,
                    "done_ns": 1000,
                    "output_token_ids": [1],
                    "first_token_ns": 30,
                    "content_sha256": "same",
                }
            )
        )
        (tmp_path / "trace.json").write_text(json.dumps({"data": [{"spans": spans}]}))
        return {"artifact_dir": str(tmp_path)}

    monkeypatch.setattr(benchmark, "probe", synthetic)
    assert benchmark.benchmark(args)["server_tracing_verified"]
    core["tags"][1]["value"] = "stale"
    spans[:] = [core]
    with pytest.raises(RuntimeError, match="Core"):
        benchmark.benchmark(args)
    assert not requests
