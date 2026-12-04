import json
import logging

import pytest

from reasoning_lab.logging import attach_file, configure, detach, duration, get_logger, parse_level
from reasoning_lab.runtime import Monitor


def test_level_parsing_rejects_unknown_names():
    assert parse_level("debug") == logging.DEBUG
    with pytest.raises(ValueError, match="Unknown log level"):
        parse_level("chatty")


def test_configure_is_idempotent_and_detach_removes_file_handler(tmp_path, monkeypatch):
    monkeypatch.delenv("REASONING_LAB_LOG_LEVEL", raising=False)
    logger = configure()
    configure()
    assert len([h for h in logger.handlers if type(h) is logging.StreamHandler]) == 1
    handler = attach_file(tmp_path / "run.log")
    get_logger("test").info("measured %.2f", 1.5)
    detach(handler)
    assert handler not in logger.handlers
    assert "measured 1.50" in (tmp_path / "run.log").read_text()


def test_monitor_event_is_an_instant_marker_inside_its_phase(tmp_path):
    with Monitor(tmp_path / "system.jsonl", "cpu", interval=0.01) as monitor:
        with monitor.phase("work", {}, step=3):
            monitor.event("stop", reason="paging_slowdown")
    events = json.loads((tmp_path / "trace.json").read_text())["traceEvents"]
    spans = [event for event in events if event["ph"] == "X"]
    markers = [event for event in events if event["ph"] == "i"]
    assert len(spans) == 1 and len(markers) == 1
    assert spans[0]["args"] == {"depth": 0, "step": 3}
    assert markers[0]["args"]["reason"] == "paging_slowdown"
    assert spans[0]["ts"] <= markers[0]["ts"] <= spans[0]["ts"] + spans[0]["dur"]


def test_duration_switches_to_minutes():
    assert duration(1.5) == "1.500s"
    assert duration(3725.0) == "62.1min"


def test_configure_replaces_stream_when_explicitly_provided(monkeypatch):
    import io

    monkeypatch.delenv("REASONING_LAB_LOG_LEVEL", raising=False)
    configure()
    buf = io.StringIO()
    configure(stream=buf)
    get_logger("custom").info("hello stream")
    configure()
    assert "hello stream" in buf.getvalue()


def test_run_keeps_stdout_strictly_json(tmp_path, capsys):
    import time

    from reasoning_lab.config import Config
    from reasoning_lab.experiments import ByteTokenizer, tiny_model
    from reasoning_lab.runs import Run
    from reasoning_lab.training import train

    task = {
        "task_id": "a" * 64,
        "task": "countdown",
        "difficulty": "L1",
        "prompt": "1, 2 -> 3",
        "answer": "1+2",
        "payload": {"numbers": [1, 2], "target": 3, "ops": "+"},
    }
    cfg = Config(
        stage="sft",
        steps=1,
        samples=1,
        max_length=128,
        max_new_tokens=2,
        eval_every=1,
        save_every=1,
        output=str(tmp_path / "runs"),
        rank=4,
        alpha=4,
        max_seconds=60,
    )
    run = Run(cfg, "cpu", {"hash": "tiny"}, {"fixed": True})
    with Monitor(run.path / "system.jsonl", "cpu") as monitor:
        train(tiny_model(), ByteTokenizer(), [task], [task], cfg, run, monitor, time.monotonic())
    captured = capsys.readouterr()
    assert "Run:" in captured.err
    lines = [line for line in captured.out.splitlines() if line.strip()]
    assert lines
    for line in lines:
        parsed = json.loads(line)
        assert isinstance(parsed, dict)


def test_monitor_concurrent_snapshots_and_events(tmp_path):
    import threading

    with Monitor(tmp_path / "system.jsonl", "cpu", interval=0.005) as monitor:
        with monitor.phase("outer", {}, step=1):
            workers = [
                threading.Thread(
                    target=lambda i=idx: (monitor.event("tick", idx=i), monitor.snapshot())
                )
                for idx in range(8)
            ]
            for worker in workers:
                worker.start()
            with monitor.phase("inner", {}, step=1):
                monitor.snapshot()
            for worker in workers:
                worker.join()
    rows = [
        json.loads(line)
        for line in (tmp_path / "system.jsonl").read_text().splitlines()
        if line.strip()
    ]
    assert len(rows) >= 10
    trace = json.loads((tmp_path / "trace.json").read_text())["traceEvents"]
    spans = [e for e in trace if e["ph"] == "X"]
    ticks = [e for e in trace if e["ph"] == "i" and e["name"] == "tick"]
    assert {s["name"] for s in spans} == {"outer", "inner"}
    assert len(ticks) == 8
