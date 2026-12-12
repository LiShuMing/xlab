"""Cross-backend device utilities supporting CUDA, Apple Silicon MPS, and CPU."""

from __future__ import annotations

import datetime as dt
import platform
import subprocess
from typing import Any
import torch


def resolve_device(requested: str = "auto") -> torch.device:
    """Resolve device string without silent fallback on explicitly requested accelerators."""
    if requested == "auto":
        if torch.cuda.is_available():
            return torch.device("cuda")
        if torch.backends.mps.is_available():
            return torch.device("mps")
        return torch.device("cpu")
    device = torch.device(requested)
    if device.type == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("CUDA tests/benchmarks requested but CUDA is unavailable")
    if device.type == "mps" and not torch.backends.mps.is_available():
        raise RuntimeError("MPS tests/benchmarks requested but MPS is unavailable")
    return device


def synchronize(device: torch.device | str) -> None:
    """Synchronize asynchronous GPU queues for accurate wall-clock timing."""
    dev = torch.device(device)
    if dev.type == "cuda":
        torch.cuda.synchronize(dev)
    elif dev.type == "mps":
        torch.mps.synchronize()


def empty_cache(device: torch.device | str) -> None:
    """Release unused cached GPU allocator blocks between benchmark phases."""
    dev = torch.device(device)
    if dev.type == "cuda":
        torch.cuda.empty_cache()
    elif dev.type == "mps":
        torch.mps.synchronize()
        torch.mps.empty_cache()


def _sysctl(key: str) -> str:
    try:
        out = subprocess.check_output(["sysctl", "-n", key], text=True, stderr=subprocess.DEVNULL)
        return out.strip()
    except Exception:
        return ""


def probe_device_env(device: torch.device) -> dict[str, Any]:
    """Collect normalized hardware and runtime metadata for CUDA, MPS, or CPU."""
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if device.type == "cuda":
        idx = device.index if device.index is not None else torch.cuda.current_device()
        props = torch.cuda.get_device_properties(idx)
        cc = torch.cuda.get_device_capability(idx)
        return {
            "timestamp_utc": ts,
            "backend": "cuda",
            "device_name": props.name,
            "arch_tag": f"sm_{cc[0]}{cc[1]}",
            "compute_capability": f"{cc[0]}.{cc[1]}",
            "sm_count": props.multi_processor_count,
            "total_memory_gib": round(props.total_memory / (1024**3), 2),
            "torch_version": torch.__version__,
            "cuda_version": torch.version.cuda,
        }
    if device.type == "mps":
        chip = _sysctl("machdep.cpu.brand_string") or f"Apple Silicon ({platform.machine()})"
        mem_str = _sysctl("hw.memsize")
        mem_gib = round(int(mem_str) / (1024**3), 2) if mem_str.isdigit() else 0.0
        rec_gib = round(torch.mps.recommended_max_memory() / (1024**3), 2)
        return {
            "timestamp_utc": ts,
            "backend": "mps",
            "device_name": chip,
            "arch_tag": "Apple Metal (MPS)",
            "compute_capability": "metal",
            "sm_count": None,
            "total_memory_gib": mem_gib,
            "mps_recommended_gib": rec_gib,
            "torch_version": torch.__version__,
            "cuda_version": None,
        }
    return {
        "timestamp_utc": ts,
        "backend": "cpu",
        "device_name": platform.processor() or platform.machine() or "CPU",
        "arch_tag": platform.machine(),
        "compute_capability": "cpu",
        "sm_count": None,
        "total_memory_gib": 0.0,
        "torch_version": torch.__version__,
        "cuda_version": None,
    }
