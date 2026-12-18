"""Offline shell script hygiene guard: shebang, strict mode, and `bash -n` syntax."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCED_SCRIPT_NAMES = frozenset({"env.sh", "learning-env.sh"})


def _tracked_active_shell_scripts() -> list[str]:
    out = subprocess.check_output(
        [
            "git",
            "-C",
            str(ROOT),
            "ls-files",
            "-z",
            "--",
            "tools/*.sh",
            ".githooks/*",
            "labs/*.sh",
            "labs/**/*.sh",
            "shell/mysql/bench_concurrency*.sh",
        ]
    ).decode()
    return sorted(
        path
        for path in out.split("\0")
        if path and "thirdparty" not in path and "vendor/" not in path
    )


class ShellHygieneTests(unittest.TestCase):
    def test_active_scripts_have_shebang_strict_mode_and_valid_bash_syntax(self):
        scripts = _tracked_active_shell_scripts()
        self.assertTrue(scripts, "expected tracked active shell scripts")
        has_bash = shutil.which("bash") is not None

        for rel in scripts:
            path = ROOT / rel
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            with self.subTest(script=rel):
                self.assertTrue(
                    lines and lines[0].startswith("#!"),
                    f"{rel}: missing shebang on line 1",
                )

                is_strict_required = (
                    not rel.startswith("shell/mysql/") and path.name not in SOURCED_SCRIPT_NAMES
                )
                if is_strict_required:
                    header_window = "\n".join(lines[:35])
                    self.assertTrue(
                        any(
                            flag in header_window
                            for flag in ("set -euo pipefail", "set -eu", "set -e")
                        ),
                        f"{rel}: executable script must enable `set -euo pipefail` (or `set -e`)",
                    )

                if has_bash:
                    proc = subprocess.run(
                        ["bash", "-n", str(path)],
                        capture_output=True,
                        text=True,
                        check=False,
                        timeout=10,
                    )
                    self.assertEqual(proc.returncode, 0, f"bash -n failed for {rel}: {proc.stderr}")


if __name__ == "__main__":
    unittest.main()
