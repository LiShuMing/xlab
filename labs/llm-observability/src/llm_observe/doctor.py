"""Read-only release and native execution assessment, without changing OS policy."""

import json
import os
import platform
import subprocess
import sys
from uuid import uuid4

from llm_observe.downloads import binaries
from llm_observe.paths import LOCAL, write_json


def metal_host_supported() -> bool:
    return (
        platform.system() == "Darwin"
        and platform.machine() == "arm64"
        and int(platform.mac_ver()[0].split(".")[0] or "0") >= 15
    )


def model_environment(python: str | None) -> dict:
    if not python:
        return {"status": "not_configured"}
    # Query package metadata only. Importing a model plugin may initialize the device.
    code = """
import importlib.metadata as metadata
import json
import platform

result = {"python": platform.python_version(), "machine": platform.machine()}
for name in ("vllm", "vllm-metal", "mlx", "opentelemetry-sdk",
             "opentelemetry-exporter-otlp-proto-http", "opentelemetry-exporter-otlp-proto-grpc"):
    try:
        result[name] = metadata.version(name)
    except metadata.PackageNotFoundError:
        result[name] = None
print(json.dumps(result))
"""
    output = subprocess.run(
        [python, "-I", "-c", code], capture_output=True, check=True, text=True, timeout=10
    )
    versions = json.loads(output.stdout)
    compatible = (
        metal_host_supported()
        and versions["machine"] == "arm64"
        and (versions["vllm"] or "").split("+")[0] == "0.33.0"
        and all(versions.values())
    )
    return {"status": "preflight_required" if compatible else "incompatible", **versions}


def doctor(python: str | None = None) -> None:
    profile = LOCAL / "run" / "vllm-profile.json"
    python = python or os.environ.get("VLLM_PYTHON")
    if not python and profile.exists():
        python = json.loads(profile.read_text()).get("python")
    installed = (LOCAL / "opt" / "installed.json").is_file()
    executables = binaries() if installed else {}
    report = {
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "metal_host_supported": metal_host_supported(),
        "metal_requirement": "Apple Silicon, macOS >= 15 for vLLM Metal 0.33.0",
        "model_environment": model_environment(python),
        "native_monitoring": "installed" if installed else "run scripts/download.sh",
        "binary_hashes_match_receipt": True if installed else None,
        "system_policy_changed": False,
        "executables": {},
    }
    if platform.system() == "Darwin":
        for name, binary in executables.items():
            checks = {}
            for check, command in {
                "signature": ["codesign", "--verify", "--verbose=2", binary],
                "execution_assessment": [
                    "spctl",
                    "--assess",
                    "--type",
                    "execute",
                    "--verbose=2",
                    binary,
                ],
            }.items():
                result = subprocess.run(
                    command, capture_output=True, text=True, check=False, timeout=30
                )
                checks[check] = {
                    "returncode": result.returncode,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                }
            report["executables"][name] = checks
    path = LOCAL / "artifacts" / f"doctor-{uuid4().hex}.json"
    write_json(path, report)
    print(json.dumps({k: v for k, v in report.items() if k != "executables"}, indent=2))
    print(f"Read-only execution assessment archived at {path}")
    for name, checks in report["executables"].items():
        print(name, {key: value["returncode"] for key, value in checks.items()})
