"""Device selection and reproducible environment metadata."""

import platform
import subprocess

import torch

DEVICES = ("cpu", "mps", "cuda", "auto")


def device_for(name: str) -> torch.device:
    if name == "auto":
        if torch.cuda.is_available():
            name = "cuda"
        else:
            name = "mps" if torch.backends.mps.is_available() else "cpu"
    if name not in DEVICES:
        raise ValueError("Device must be cpu, mps, cuda or auto")
    if name == "mps" and not torch.backends.mps.is_available():
        raise ValueError("MPS requested but unavailable; choose cpu explicitly")
    if name == "cuda" and not torch.cuda.is_available():
        raise ValueError(
            "CUDA requested but unavailable; check your CUDA-enabled PyTorch and driver"
        )
    return torch.device(name)


def synchronize(device: torch.device) -> None:
    if device.type == "mps":
        torch.mps.synchronize()
    elif device.type == "cuda":
        torch.cuda.synchronize(device)


def environment() -> dict:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False, timeout=10
    )
    dirty = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=False, timeout=10
    )
    cuda = torch.cuda.is_available()
    cuda_devices = []
    if cuda:
        for index in range(torch.cuda.device_count()):
            properties = torch.cuda.get_device_properties(index)
            cuda_devices.append(
                {
                    "name": properties.name,
                    "capability": [properties.major, properties.minor],
                    "total_memory_bytes": properties.total_memory,
                }
            )
    return {
        "python": platform.python_version(),
        "torch": str(torch.__version__),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "mps_built": torch.backends.mps.is_built(),
        "mps_available": torch.backends.mps.is_available(),
        "cuda_available": cuda,
        "torch_cuda": torch.version.cuda,
        "cuda_devices": cuda_devices,
        "git_commit": result.stdout.strip() or "unknown",
        "git_dirty": bool(dirty.stdout.strip()),
    }
