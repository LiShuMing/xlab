"""Offline and optional Blender CLI smoke tests for labs/blender-labs."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parent.parent
DOCTOR_PATH = LAB_ROOT / "scripts" / "doctor.py"


def _load_doctor_module():
    spec = importlib.util.spec_from_file_location("blender_lab_doctor", DOCTOR_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


DOCTOR = _load_doctor_module()
BLENDER_BIN = DOCTOR.find_blender()


class BlenderLabOfflineTests(unittest.TestCase):
    def test_required_docs_and_files_exist(self) -> None:
        required = [
            "README.md",
            "ARCHITECTURE.md",
            "LEARNING_PATH.md",
            "LLM_WORKFLOW.md",
            "Makefile",
            "common/__init__.py",
            "common/bpy_helpers.py",
            "scripts/doctor.py",
            "01-gyroscope/README.md",
            "01-gyroscope/gyro_demo.py",
            "02-sun-earth-moon/README.md",
            "02-sun-earth-moon/sun_earth_moon.py",
        ]
        for rel in required:
            path = LAB_ROOT / rel
            with self.subTest(path=rel):
                self.assertTrue(path.is_file(), f"Missing required file: {rel}")
                self.assertGreater(path.stat().st_size, 0, f"Empty file: {rel}")

    def test_all_python_files_parse_cleanly(self) -> None:
        py_files = [
            LAB_ROOT / "common" / "__init__.py",
            LAB_ROOT / "common" / "bpy_helpers.py",
            LAB_ROOT / "scripts" / "doctor.py",
            LAB_ROOT / "01-gyroscope" / "gyro_demo.py",
            LAB_ROOT / "02-sun-earth-moon" / "sun_earth_moon.py",
        ]
        for path in py_files:
            with self.subTest(path=str(path.relative_to(LAB_ROOT))):
                source = path.read_text(encoding="utf-8")
                ast.parse(source, filename=str(path))

    def test_makefile_declares_core_targets(self) -> None:
        text = (LAB_ROOT / "Makefile").read_text(encoding="utf-8")
        for target in (
            "doctor:",
            "doctor-eevee:",
            "test:",
            "preview-01:",
            "video-01:",
            "preview-02:",
            "video-02:",
            "clean:",
        ):
            with self.subTest(target=target):
                self.assertIn(target, text)

    def test_no_hardcoded_home_paths(self) -> None:
        pattern = re.compile(r"(?:/Users/[A-Za-z0-9_.-]+/|/home/[A-Za-z0-9_.-]+/)")
        for path in LAB_ROOT.rglob("*"):
            if not path.is_file():
                continue
            if ".local" in path.parts or "__pycache__" in path.parts:
                continue
            if (
                path.suffix not in {".py", ".md", ".sh", ".json", ".toml"}
                and path.name != "Makefile"
            ):
                continue
            if path.resolve() == Path(__file__).resolve():
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            match = pattern.search(text)
            with self.subTest(path=str(path.relative_to(LAB_ROOT))):
                self.assertIsNone(
                    match,
                    f"Hardcoded user home path found in {path.relative_to(LAB_ROOT)}: "
                    f"{match.group(0) if match else ''}",
                )

    def test_doctor_find_blender_missing_path(self) -> None:
        self.assertIsNone(DOCTOR.find_blender("/nonexistent/blender-binary-xyz"))


@unittest.skipUnless(BLENDER_BIN, "Blender binary not installed on this host")
class BlenderLabLiveSmokeTests(unittest.TestCase):
    def test_doctor_json_probe_succeeds(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(DOCTOR_PATH), "--json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload.get("ok"))
        self.assertTrue(payload.get("blender_version"))
        self.assertTrue(payload.get("python_version"))

    def test_bpy_helpers_scene_introspection_inside_blender(self) -> None:
        expr = (
            "import json, sys, bpy; "
            f"sys.path.insert(0, {str(LAB_ROOT)!r}); "
            "from common.bpy_helpers import inspect_scene_summary; "
            "rep = inspect_scene_summary(bpy.context.scene, frame=1, hero_names=['Cube']); "
            "print('INTROSPECT_JSON:' + json.dumps(rep))"
        )
        proc = subprocess.run(
            [BLENDER_BIN, "--background", "--python-expr", expr],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)
        payload = None
        for line in proc.stdout.splitlines():
            if line.startswith("INTROSPECT_JSON:"):
                payload = json.loads(line[len("INTROSPECT_JSON:") :])
                break
        self.assertIsNotNone(payload, msg=f"Missing INTROSPECT_JSON in stdout:\n{proc.stdout}")
        assert payload is not None
        self.assertGreater(payload["object_count"], 0)
        self.assertIn("warnings", payload)
        cube_entries = [o for o in payload["objects"] if o["name"] == "Cube"]
        self.assertEqual(len(cube_entries), 1)
        self.assertIn("camera_ndc", cube_entries[0])


if __name__ == "__main__":
    unittest.main()
