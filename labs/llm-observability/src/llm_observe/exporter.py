"""Cached host probes: a scrape never launches subprocesses."""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import threading
import time
from contextlib import suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily


def parse_vm(text: str) -> dict[str, float]:
    page_match = re.search(r"page size of (\d+) bytes", text)
    if not page_match:
        raise ValueError("vm_stat did not expose page size")
    page = int(page_match[1])
    values = {m[1].strip(): int(m[2]) for m in re.finditer(r"^([^:\n]+):\s+(\d+)\.", text, re.M)}
    return {
        "swapin_bytes_total": values["Swapins"] * page,
        "swapout_bytes_total": values["Swapouts"] * page,
        "compressor_bytes": values["Pages occupied by compressor"] * page,
        "wired_bytes": values["Pages wired down"] * page,
        "free_bytes": values["Pages free"] * page,
        "page_size_bytes": page,
    }


def parse_gpu(text: str) -> dict[str, float]:
    value = re.search(r'"Device Utilization %"\s*=\s*(\d+)', text)
    if value is None or not 0 <= int(value[1]) <= 100:
        raise ValueError("Device GPU utilization is unavailable")
    return {"gpu_device_utilization_ratio": int(value[1]) / 100}


def parse_nvidia_smi(text: str) -> dict[str, float]:
    """Parse one or more GPU rows, preserving GPU-0 metrics and multi-GPU totals."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError("nvidia-smi returned no GPU rows")

    def parse_float(raw: str, field: str) -> float:
        if raw.upper() in {"N/A", "[N/A]", "[NOT SUPPORTED]", ""}:
            raise ValueError(f"nvidia-smi field {field} unavailable")
        return float(raw)

    def parse_row(line: str) -> dict[str, float]:
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 6:
            raise ValueError(f"Unexpected nvidia-smi CSV format: {line!r}")
        gpu_util = parse_float(parts[0], "utilization.gpu")
        mem_util = parse_float(parts[1], "utilization.memory")
        mem_used_mib = parse_float(parts[2], "memory.used")
        mem_total_mib = parse_float(parts[3], "memory.total")
        temp_c = parse_float(parts[4], "temperature.gpu")
        if not (0.0 <= gpu_util <= 100.0 and 0.0 <= mem_util <= 100.0):
            raise ValueError("nvidia-smi utilization percentage out of [0, 100]")
        row: dict[str, float] = {
            "gpu_device_utilization_ratio": gpu_util / 100.0,
            "gpu_memory_utilization_ratio": mem_util / 100.0,
            "gpu_memory_used_bytes": mem_used_mib * 1024.0 * 1024.0,
            "gpu_memory_total_bytes": mem_total_mib * 1024.0 * 1024.0,
            "gpu_temperature_celsius": temp_c,
        }
        with suppress(ValueError):
            row["gpu_power_draw_watts"] = parse_float(parts[5], "power.draw")
        return row

    parsed_rows = [parse_row(line) for line in lines]
    metrics = dict(parsed_rows[0])
    if len(parsed_rows) > 1:
        metrics["gpu_count"] = float(len(parsed_rows))
        metrics["gpu_memory_used_bytes_sum"] = sum(
            r["gpu_memory_used_bytes"] for r in parsed_rows
        )
        metrics["gpu_memory_total_bytes_sum"] = sum(
            r["gpu_memory_total_bytes"] for r in parsed_rows
        )
    return metrics


def cpu_ratios(previous, current) -> dict[str, float]:
    """Difference cumulative Darwin CPU ticks, grouping nice with user time."""
    if previous is None:
        raise ValueError("CPU counters need a second sample")
    user = current.user - previous.user
    nice = current.nice - previous.nice
    system = current.system - previous.system
    idle = current.idle - previous.idle
    total = user + nice + system + idle
    if min(user, nice, system, idle) < 0 or total <= 0:
        raise ValueError("CPU counters stalled or reset")
    return {
        "cpu_user_ratio": (user + nice) / total,
        "cpu_system_ratio": system / total,
        "cpu_idle_ratio": idle / total,
    }


def command(arguments: list[str]) -> str:
    return subprocess.run(arguments, capture_output=True, text=True, check=True, timeout=3).stdout


class HostCollector:
    def __init__(self, interval: float = 1, state_file: Path | None = None) -> None:
        if interval <= 0:
            raise ValueError("Expected a positive sampling interval")
        self.interval = interval
        self.state_file = state_file
        self.stop = threading.Event()
        self.mutex = threading.Lock()
        self.probes: dict[str, dict] = {}
        self.previous_cpu = None
        self.thread = threading.Thread(target=self.sample, daemon=True)
        self.slow_thread = threading.Thread(target=self.sample_slow, daemon=True)

    def probe(self, name: str, function) -> None:
        started = time.monotonic()
        with self.mutex:
            previous = self.probes.get(name, {})
        try:
            values = function()
        except (
            OSError,
            ValueError,
            KeyError,
            RuntimeError,
            psutil.Error,
            subprocess.SubprocessError,
        ):
            record = {"success": 0, "last_success": previous.get("last_success", 0), "values": {}}
        else:
            record = {"success": 1, "last_success": time.time(), "values": values}
        record["duration"] = time.monotonic() - started
        with self.mutex:
            self.probes[name] = record

    def vm(self) -> dict[str, float]:
        if os.uname().sysname == "Darwin":
            return parse_vm(command(["vm_stat"]))
        values = dict(line.split() for line in Path("/proc/vmstat").read_text().splitlines())
        page = os.sysconf("SC_PAGE_SIZE")
        memory = {
            m[1]: int(m[2]) * 1024
            for m in re.finditer(r"^(\w+):\s+(\d+) kB", Path("/proc/meminfo").read_text(), re.M)
        }
        return {
            "swapin_bytes_total": int(values["pswpin"]) * page,
            "swapout_bytes_total": int(values["pswpout"]) * page,
            "free_bytes": memory["MemFree"],
            "available_bytes": memory["MemAvailable"],
            "page_size_bytes": page,
        }

    def cpu(self) -> dict[str, float]:
        previous = self.previous_cpu
        self.previous_cpu = psutil.cpu_times()
        return cpu_ratios(previous, self.previous_cpu)

    def processes(self) -> dict:
        roles = {os.getpid(): "exporter"}
        if self.state_file is not None and self.state_file.exists():
            state = json.loads(self.state_file.read_text())
            roles.update({int(p["pid"]): name for name, p in state["processes"].items()})
            model = self.state_file.with_name("vllm-process.json")
            if model.exists():
                record = json.loads(model.read_text())
                if record["model_url"] == state["model_url"]:
                    from llm_observe.model import matches

                    if matches(record["api"]):
                        api = psutil.Process(record["api"]["pid"])
                        roles[api.pid] = "vllm_api"
                        for child in api.children(recursive=True):
                            if child.name().startswith("VLLM::EngineCore"):
                                roles[child.pid] = "vllm_engine_candidate"
        values = {}
        for pid, role in roles.items():
            process = psutil.Process(pid)
            with process.oneshot():
                cpu = process.cpu_times()
                rss = process.memory_info().rss
            cpu_key = ("process_cpu_seconds_total", role)
            rss_key = ("process_resident_bytes", role)
            values[cpu_key] = values.get(cpu_key, 0) + cpu.user + cpu.system
            values[rss_key] = values.get(rss_key, 0) + rss
        return values

    def system(self) -> dict[str, float]:
        values = {"load1": os.getloadavg()[0]}
        if os.uname().sysname == "Darwin":
            values["memory_pressure_level"] = int(
                command(["sysctl", "-n", "kern.memorystatus_vm_pressure_level"])
            )
            swap = re.search(r"used\s*=\s*([\d.]+)M", command(["sysctl", "vm.swapusage"]))
            pressure = re.search(r"free percentage:\s*(\d+)%", command(["memory_pressure", "-Q"]))
            if swap is None or pressure is None:
                raise ValueError("System swap/pressure measurement unavailable")
            values["swap_used_bytes"] = float(swap[1]) * 1024 * 1024
            values["memory_pressure_free_ratio"] = int(pressure[1]) / 100
        else:
            meminfo_path = Path("/proc/meminfo")
            if meminfo_path.is_file():
                mem = {
                    m[1]: int(m[2]) * 1024
                    for m in re.finditer(
                        r"^(\w+):\s+(\d+) kB", meminfo_path.read_text(encoding="utf-8"), re.M
                    )
                }
                if "SwapTotal" in mem and "SwapFree" in mem:
                    values["swap_used_bytes"] = float(max(0, mem["SwapTotal"] - mem["SwapFree"]))
        return values

    def wait_next(self, deadline: float, period: float) -> float:
        # Skip missed deadlines instead of issuing a burst of catch-up probes.
        deadline += period
        now = time.monotonic()
        if deadline < now:
            deadline += (int((now - deadline) / period) + 1) * period
        self.stop.wait(deadline - now)
        return deadline

    def sample_slow(self) -> None:
        deadline = time.monotonic()
        while not self.stop.is_set():
            self.probe("process", self.processes)
            self.probe("system", self.system)
            deadline = self.wait_next(deadline, self.interval * 5)

    def sample(self) -> None:
        deadline = time.monotonic()
        sysname = os.uname().sysname
        has_nvidia_smi = sysname != "Darwin" and shutil.which("nvidia-smi") is not None
        while not self.stop.is_set():
            self.probe("vm_stat", self.vm)
            self.probe("cpu", self.cpu)
            if sysname == "Darwin":
                self.probe(
                    "ioreg",
                    lambda: parse_gpu(command(["ioreg", "-r", "-c", "AGXAccelerator", "-d", "1"])),
                )
            elif has_nvidia_smi:
                self.probe(
                    "nvidia_smi",
                    lambda: parse_nvidia_smi(
                        command(
                            [
                                "nvidia-smi",
                                "--query-gpu=utilization.gpu,utilization.memory,memory.used,"
                                "memory.total,temperature.gpu,power.draw",
                                "--format=csv,noheader,nounits",
                            ]
                        )
                    ),
                )
            deadline = self.wait_next(deadline, self.interval)

    def collect(self):
        with self.mutex:
            probes = {name: dict(record) for name, record in self.probes.items()}
        for field in ("success", "last_success", "duration"):
            suffix = {
                "success": "success",
                "last_success": "last_success_timestamp_seconds",
                "duration": "duration_seconds",
            }[field]
            metric = GaugeMetricFamily(
                f"metal_host_probe_{suffix}", f"Host probe {field}", labels=["probe"]
            )
            for name, record in probes.items():
                metric.add_metric([name], record[field])
            yield metric
        process_metrics = {}
        for record in probes.values():
            for key, value in record["values"].items():
                if isinstance(key, tuple):
                    name, role = key
                    if name not in process_metrics:
                        constructor = (
                            CounterMetricFamily if name.endswith("_total") else GaugeMetricFamily
                        )
                        process_metrics[name] = constructor(
                            f"metal_host_{name}", name, labels=["role"]
                        )
                    process_metrics[name].add_metric([role], value)
                else:
                    constructor = (
                        CounterMetricFamily if key.endswith("_total") else GaugeMetricFamily
                    )
                    yield constructor(f"metal_host_{key}", key, value=value)
        yield from process_metrics.values()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--state-file", type=Path)
    args = parser.parse_args()
    collector = HostCollector(state_file=args.state_file)
    REGISTRY.register(collector)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/healthz":
                with collector.mutex:
                    required = ["vm_stat"]
                    if os.uname().sysname == "Darwin":
                        required.extend(["cpu", "process", "system"])
                    healthy = all(
                        (record := collector.probes.get(name, {})).get("success") == 1
                        and time.time() - record["last_success"]
                        < (5 if name in {"vm_stat", "cpu"} else 15)
                        for name in required
                    )
                payload, content = b"ok\n" if healthy else b"not ready\n", "text/plain"
                self.send_response(200 if healthy else 503)
            elif self.path == "/metrics":
                payload, content = generate_latest(REGISTRY), CONTENT_TYPE_LATEST
                self.send_response(200)
            else:
                self.send_error(404)
                return
            self.send_header("Content-Type", content)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    server.timeout = 0.5
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: collector.stop.set())
    collector.thread.start()
    collector.slow_thread.start()
    try:
        while not collector.stop.is_set():
            server.handle_request()
    finally:
        server.server_close()
        collector.stop.set()
        collector.thread.join(timeout=10)
        collector.slow_thread.join(timeout=15)


if __name__ == "__main__":
    main()
