from pathlib import Path
from types import SimpleNamespace

import pytest
from prometheus_client import CollectorRegistry, generate_latest

from llm_observe import manager
from llm_observe.exporter import (
    HostCollector,
    cpu_ratios,
    parse_gpu,
    parse_nvidia_smi,
    parse_vm,
)
from llm_observe.paths import local_origin
from llm_observe.safegit import source_allowed


def test_missing_probe_does_not_become_zero_usage():
    collector = HostCollector()
    collector.probe("ioreg", lambda: parse_gpu("missing"))
    registry = CollectorRegistry()
    registry.register(collector)
    metrics = generate_latest(registry).decode()
    assert 'metal_host_probe_success{probe="ioreg"} 0.0' in metrics
    assert "metal_host_gpu_device_utilization_ratio" not in metrics


def test_vm_uses_actual_page_size():
    result = parse_vm("""Mach Virtual Memory Statistics: (page size of 16384 bytes)
Swapins: 2.
Swapouts: 3.
Pages occupied by compressor: 4.
Pages wired down: 5.
Pages free: 6.
""")
    assert result["swapout_bytes_total"] == 3 * 16384
    assert result["compressor_bytes"] == 4 * 16384


def test_cpu_percentages_are_reported_as_fractions():
    start = SimpleNamespace(user=10, nice=0, system=30, idle=50)
    end = SimpleNamespace(user=22, nice=1, system=33, idle=134)
    metrics = cpu_ratios(start, end)
    assert metrics["cpu_user_ratio"] == pytest.approx(0.13)
    assert metrics["cpu_idle_ratio"] == pytest.approx(0.84)
    for previous, current, pattern in [
        (None, end, "second sample"),
        (end, end, "stalled or reset"),
        (end, start, "stalled or reset"),
    ]:
        with pytest.raises(ValueError, match=pattern):
            cpu_ratios(previous, current)


def test_stop_refuses_reused_pid(monkeypatch):
    monkeypatch.setattr(manager, "identity", lambda _pid: "another process")
    signals = []
    monkeypatch.setattr(manager.os, "kill", lambda *args: signals.append(args))
    with pytest.raises(RuntimeError, match="refusing"):
        manager.halt({"pid": 123, "identity": "original process"})
    assert signals == []


def test_stop_is_idempotent_when_stack_was_not_started(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "STATE", tmp_path / "absent.json")
    monkeypatch.setattr(manager.os, "kill", lambda *_: pytest.fail("Must not signal any process"))
    manager.stop()
    manager.stop()


@pytest.mark.parametrize(
    "origin",
    [
        "https://127.0.0.1:8000",
        "http://user:secret@localhost",
        "http://example.com",
        "http://localhost/path",
    ],
)
def test_model_origin_rejects_remote_or_credentialed_targets(origin):
    with pytest.raises(ValueError, match="localhost HTTP origin"):
        local_origin(origin)


@pytest.mark.parametrize(
    "path",
    [
        ".local/opt/source.py",
        "src/vendor/copied.py",
        "config/.env",
        "logs/request.jsonl",
        "src/debug.log",
        "tests/trace.json",
        "capture.md",
        ".local/ROADMAP.md",
    ],
)
def test_commit_guard_rejects_runtime_or_vendored_content(path):
    assert not source_allowed(Path(path))


def test_commit_guard_keeps_own_source_and_templates():
    assert source_allowed(Path("ROADMAP.md"))
    assert source_allowed(Path("src/llm_observe/manager.py"))
    assert source_allowed(Path("config/jaeger.yml.in"))


def test_parse_nvidia_smi_extracts_linux_gpu_metrics():
    metrics = parse_nvidia_smi("42, 65, 8192, 16303, 58, 185.40\n")
    assert metrics["gpu_device_utilization_ratio"] == pytest.approx(0.42)
    assert metrics["gpu_memory_utilization_ratio"] == pytest.approx(0.65)
    assert metrics["gpu_memory_used_bytes"] == pytest.approx(8192 * 1024 * 1024)
    assert metrics["gpu_memory_total_bytes"] == pytest.approx(16303 * 1024 * 1024)
    assert metrics["gpu_temperature_celsius"] == pytest.approx(58.0)
    assert metrics["gpu_power_draw_watts"] == pytest.approx(185.4)


def test_parse_nvidia_smi_tolerates_missing_power_and_rejects_empty():
    metrics = parse_nvidia_smi("10, 5, 512, 16303, 41, [N/A]\n")
    assert metrics["gpu_device_utilization_ratio"] == pytest.approx(0.10)
    assert "gpu_power_draw_watts" not in metrics
    multi = parse_nvidia_smi(
        "40, 50, 4096, 16384, 55, 150.0\n60, 70, 8192, 16384, 62, 200.0\n"
    )
    assert multi["gpu_count"] == pytest.approx(2.0)
    assert multi["gpu_memory_used_bytes_sum"] == pytest.approx(12288 * 1024 * 1024)
    with pytest.raises(ValueError, match="no GPU rows"):
        parse_nvidia_smi("")


def test_missed_deadlines_skip_backlog(monkeypatch):
    from llm_observe import exporter

    collector = HostCollector()
    delays = []
    monkeypatch.setattr(exporter.time, "monotonic", lambda: 13.7)
    monkeypatch.setattr(collector.stop, "wait", delays.append)
    assert collector.wait_next(10, 1) == 14
    assert delays == [pytest.approx(0.3)]


def test_darwin_host_compatibility_is_independent_of_model_install(monkeypatch):
    from llm_observe import doctor

    monkeypatch.setattr(doctor.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(doctor.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(doctor.platform, "mac_ver", lambda: ("14.8.9",))
    assert not doctor.metal_host_supported()
    monkeypatch.setattr(doctor.platform, "mac_ver", lambda: ("15.0",))
    assert doctor.metal_host_supported()
    assert doctor.model_environment(None)["status"] == "not_configured"


def test_slow_probe_does_not_delay_fast_samples(monkeypatch):
    import threading

    collector = HostCollector(interval=0.01)
    waiting = threading.Event()
    fast = threading.Event()

    def block():
        waiting.set()
        collector.stop.wait(2)
        return {}

    def sample():
        if waiting.is_set():
            fast.set()
        return {}

    monkeypatch.setattr(collector, "system", block)
    monkeypatch.setattr(collector, "processes", lambda: {})
    monkeypatch.setattr(collector, "vm", sample)
    monkeypatch.setattr("llm_observe.exporter.command", lambda _: "")
    collector.slow_thread.start()
    collector.thread.start()
    try:
        assert fast.wait(1)
    finally:
        collector.stop.set()
        collector.thread.join(2)
        collector.slow_thread.join(2)
    assert not collector.thread.is_alive() and not collector.slow_thread.is_alive()
