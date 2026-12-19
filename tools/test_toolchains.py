"""Offline tests for `tools/check_toolchains.py` and `tools/setup_tools.sh`."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import check_toolchains as tc  # noqa: E402


class ToolchainDoctorTests(unittest.TestCase):
    def test_version_comparison_handles_two_and_three_segments(self):
        self.assertTrue(tc._version_at_least("1.26.2", "1.26.2"))
        self.assertTrue(tc._version_at_least("22.18.0", "22.18"))
        self.assertTrue(tc._version_at_least("3.12.13", "3.11"))
        self.assertFalse(tc._version_at_least("20.11.0", "22.18"))
        self.assertFalse(tc._version_at_least("1.9.0", "2.0.0"))

    def test_manifest_versions_loaded_from_modules_and_learning_pins(self):
        versions = tc.load_manifest_versions(ROOT)
        self.assertEqual(versions["ocaml"], "5.5.2")
        self.assertEqual(versions["lean4"], "4.35.0")
        self.assertIn("go", versions)
        self.assertIn("ruff", versions)

    def test_check_tool_detects_ok_warn_activate_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            active_bin = base / "active"
            extra_bin = base / "extra"
            active_bin.mkdir()
            extra_bin.mkdir()

            def make_fake(directory: Path, name: str, output: str) -> None:
                script = directory / name
                script.write_text(f"#!/bin/sh\necho '{output}'\n", encoding="utf-8")
                script.chmod(script.stat().st_mode | stat.S_IEXEC)

            make_fake(active_bin, "go", "go version go1.26.2 linux/amd64")
            make_fake(active_bin, "node", "v20.11.0")
            make_fake(extra_bin, "shellcheck", "ShellCheck\nversion: 0.10.0")

            env = {"PATH": str(active_bin), "HOME": str(base)}

            go_res = tc.check_tool(
                tc.ToolSpec("go", "go", "required", ("go", "version"), "1.26.2"),
                env=env,
                extra_dirs=[extra_bin],
            )
            self.assertEqual(go_res.status, "ok")
            self.assertEqual(go_res.detected_version, "1.26.2")

            node_res = tc.check_tool(
                tc.ToolSpec("node", "ts", "required", ("node", "--version"), "22.18"),
                env=env,
                extra_dirs=[extra_bin],
            )
            self.assertEqual(node_res.status, "warn")
            self.assertIn("below min", node_res.note)

            sc_res = tc.check_tool(
                tc.ToolSpec(
                    "shellcheck", "shell", "recommended", ("shellcheck", "--version"), "0.9"
                ),
                env=env,
                extra_dirs=[extra_bin],
            )
            self.assertEqual(sc_res.status, "activate")
            self.assertEqual(sc_res.detected_version, "0.10.0")

            miss_res = tc.check_tool(
                tc.ToolSpec(
                    "golangci-lint", "go", "recommended", ("golangci-lint", "--version"), "2.0.0"
                ),
                env=env,
                extra_dirs=[extra_bin],
            )
            self.assertEqual(miss_res.status, "missing")

    def test_json_cli_output_is_valid_and_scoped_by_group(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = tc.main(["--group", "submodules", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        self.assertIn("host", payload)
        self.assertIn("counts", payload)
        names = [item["name"] for item in payload["items"]]
        self.assertEqual(names, ["submod:googletest", "submod:benchmark"])

    def test_setup_tools_dry_run_and_invalid_target_have_no_side_effects(self):
        script = ROOT / "tools/setup_tools.sh"
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp) / "must-not-exist"

            bad = subprocess.run(
                ["bash", str(script), "--prefix", str(prefix), "nonexistent-target"],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(bad.returncode, 2)
            self.assertIn("Unknown target", bad.stderr)
            self.assertFalse(prefix.exists())

            jdk_home = Path(tmp) / "jdk-must-not-exist"
            dry = subprocess.run(
                ["bash", str(script), "--dry-run", "--prefix", str(prefix), "all", "jdk"],
                env={**os.environ, "XLAB_JDK_HOME": str(jdk_home)},
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )
            self.assertEqual(dry.returncode, 0, dry.stderr)
            self.assertIn("shellcheck", dry.stdout)
            self.assertIn("golangci-lint", dry.stdout)
            self.assertIn("clang-format", dry.stdout)
            self.assertIn("submodule update --init", dry.stdout)
            self.assertIn("Temurin JDK 21", dry.stdout)
            self.assertFalse(prefix.exists())
            self.assertFalse(jdk_home.exists())


if __name__ == "__main__":
    unittest.main()
