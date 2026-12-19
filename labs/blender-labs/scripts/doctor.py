#!/usr/bin/env python3
"""Environment doctor for labs/blender-labs.

Checks Blender executable availability, version, bundled Python, Cycles compute
devices (Metal / CUDA / HIP / CPU), Blender 5.x API capabilities, and optional
headless EEVEE rendering.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

PROBE_EXPR = r"""
import json, sys, bpy
scene = bpy.context.scene
result = {
    "blender_version": ".".join(str(x) for x in bpy.app.version),
    "blender_version_string": bpy.app.version_string,
    "python_version": sys.version.split()[0],
    "view_transform_default": scene.view_settings.view_transform,
    "has_media_type": hasattr(scene.render.image_settings, "media_type"),
    "cycles_backends": {},
    "metal_kernel_opt_default": None,
}
prefs = bpy.context.preferences.addons["cycles"].preferences
for backend in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI", "NONE"):
    try:
        prefs.compute_device_type = backend
    except TypeError:
        continue
    if backend == "METAL" and hasattr(prefs, "kernel_optimization_level"):
        result["metal_kernel_opt_default"] = prefs.kernel_optimization_level
    prefs.refresh_devices()
    devs = [{"name": d.name, "type": d.type} for d in prefs.devices]
    if devs:
        result["cycles_backends"][backend] = devs

# Check slotted action API (Blender 5.x)
cube = bpy.data.objects.get("Cube")
if cube:
    cube.keyframe_insert("location", frame=1)
    act = cube.animation_data.action
    result["has_slotted_actions"] = hasattr(act, "layers")
    result["has_legacy_action_fcurves"] = hasattr(act, "fcurves")

print("DOCTOR_JSON:" + json.dumps(result))
"""

EEVEE_PROBE_EXPR = r"""
import sys, time, bpy
out_path = sys.argv[sys.argv.index("--") + 1]
s = bpy.context.scene
s.render.engine = "BLENDER_EEVEE"
s.render.resolution_x = 160
s.render.resolution_y = 90
if hasattr(s.render.image_settings, "media_type"):
    s.render.image_settings.media_type = "IMAGE"
s.render.image_settings.file_format = "PNG"
s.render.filepath = out_path
t0 = time.perf_counter()
bpy.ops.render.render(write_still=True)
print(f"EEVEE_SMOKE_SEC:{time.perf_counter() - t0:.2f}")
"""


def find_blender(explicit: str | None = None) -> str | None:
    if explicit:
        return explicit if Path(explicit).exists() or shutil.which(explicit) else None
    env_bin = os.environ.get("BLENDER")
    if env_bin and (Path(env_bin).exists() or shutil.which(env_bin)):
        return env_bin
    found = shutil.which("blender")
    if found:
        return found
    mac_app = Path("/Applications/Blender.app/Contents/MacOS/Blender")
    if mac_app.is_file():
        return str(mac_app)
    return None


def run_probe(blender_bin: str, check_eevee: bool) -> dict:
    proc = subprocess.run(
        [blender_bin, "--background", "--python-expr", PROBE_EXPR],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if proc.returncode != 0:
        return {
            "ok": False,
            "blender_bin": blender_bin,
            "error": proc.stderr.strip() or proc.stdout.strip(),
        }

    payload = None
    for line in proc.stdout.splitlines():
        if line.startswith("DOCTOR_JSON:"):
            payload = json.loads(line[len("DOCTOR_JSON:") :])
            break
    if payload is None:
        return {
            "ok": False,
            "blender_bin": blender_bin,
            "error": "Failed to parse DOCTOR_JSON from Blender output",
        }

    payload["ok"] = True
    payload["blender_bin"] = blender_bin

    if check_eevee:
        with tempfile.TemporaryDirectory() as tmpdir:
            png_path = Path(tmpdir) / "eevee_smoke.png"
            ep = subprocess.run(
                [
                    blender_bin,
                    "--background",
                    "--python-expr",
                    EEVEE_PROBE_EXPR,
                    "--",
                    str(png_path),
                ],
                capture_output=True,
                text=True,
                check=False,
                timeout=120,
            )
            smoke_sec = None
            for line in ep.stdout.splitlines():
                if line.startswith("EEVEE_SMOKE_SEC:"):
                    smoke_sec = float(line.split(":", 1)[1])
            payload["eevee_headless"] = {
                "ok": ep.returncode == 0 and png_path.is_file(),
                "seconds": smoke_sec,
            }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect local Blender toolchain readiness.")
    parser.add_argument("--blender", default=None, help="Explicit path to Blender binary.")
    parser.add_argument(
        "--check-eevee", action="store_true", help="Run a tiny headless EEVEE smoke render."
    )
    parser.add_argument("--json", action="store_true", help="Output raw JSON.")
    args = parser.parse_args()

    blender_bin = find_blender(args.blender)
    if not blender_bin:
        info = {
            "ok": False,
            "error": "Blender not found on PATH or /Applications/Blender.app. Install via `brew install --cask blender`.",
        }
        print(json.dumps(info, indent=2) if args.json else f"[FAIL] {info['error']}")
        return 1

    info = run_probe(blender_bin, check_eevee=args.check_eevee)
    if args.json:
        print(json.dumps(info, indent=2))
        return 0 if info.get("ok") else 1

    if not info.get("ok"):
        print(f"[FAIL] {info.get('error')}")
        return 1

    print(f"[OK] Blender: {info['blender_version_string']} ({info['blender_bin']})")
    print(f"[OK] Bundled Python: {info['python_version']}")
    print(f"[OK] View Transform Default: {info['view_transform_default']}")
    print(
        f"[OK] Blender 5.x API: media_type={info['has_media_type']} | "
        f"slotted_actions={info.get('has_slotted_actions')} | "
        f"legacy_fcurves={info.get('has_legacy_action_fcurves')}"
    )
    if info.get("metal_kernel_opt_default"):
        print(
            f"[INFO] Metal kernel_optimization_level default: {info['metal_kernel_opt_default']} "
            "(lab scripts default to OFF for fast headless iteration)"
        )
    for backend, devs in info.get("cycles_backends", {}).items():
        names = ", ".join(f"{d['name']} [{d['type']}]" for d in devs)
        print(f"[OK] Cycles backend {backend}: {names}")
    if "eevee_headless" in info:
        ev = info["eevee_headless"]
        status = "OK" if ev["ok"] else "FAIL"
        print(f"[{status}] EEVEE headless render: {ev['seconds']}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
