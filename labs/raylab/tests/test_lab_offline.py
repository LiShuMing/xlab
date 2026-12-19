"""Offline unit tests for labs/raylab (stdlib-only; does not require Ray installed)."""

from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
LIBS_DIR = LAB_ROOT.parent / "libs"
for path in (LAB_ROOT, LIBS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import lab as raylab  # noqa: E402
from bench_report import diff_reports, validate_report  # noqa: E402


class RaylabOfflineTests(unittest.TestCase):
    def test_all_experiments_01_through_13_exist_and_parse(self) -> None:
        expected_keys = {f"{i:02d}" for i in range(1, 14)}
        self.assertEqual(set(raylab.EXPERIMENTS), expected_keys)
        self.assertEqual(raylab.EXPERIMENTS["12"][0], "object_spilling")
        for key, (slug, _) in raylab.EXPERIMENTS.items():
            script = LAB_ROOT / "experiments" / f"{key}_{slug}.py"
            self.assertTrue(script.is_file(), f"missing experiment script: {script}")
            ast.parse(script.read_text(encoding="utf-8"), filename=str(script))

    def test_export_suite_to_bench_report_and_diff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            suite_base = root / "20261219T000001Z"
            suite_base.mkdir()
            exp12_dir = suite_base / "12_object_spilling"
            exp12_dir.mkdir()
            (exp12_dir / "result.json").write_text(
                json.dumps(
                    {
                        "status": "PASS",
                        "elapsed_s": 4.2,
                        "observations": {
                            "object_store_mib": 80,
                            "total_payload_mib": 128.0,
                            "spilled_summary_mib": 64.0,
                            "spill_disk_mib": 64.0,
                            "restore_ms": 210.0,
                            "restore_throughput_mib_s": 609.5,
                            "restored_summary_mib": 64.0,
                        },
                    }
                ),
                encoding="utf-8",
            )
            (suite_base / "summary.json").write_text(
                json.dumps(
                    [
                        {
                            "experiment": "12",
                            "status": "PASS",
                            "exit_code": 0,
                            "timed_out": False,
                            "elapsed_s": 4.5,
                            "directory": str(exp12_dir),
                        }
                    ]
                ),
                encoding="utf-8",
            )

            out_base = root / "base.json"
            raylab.export_suite_to_bench_report(suite_base, out_path=out_base)
            rep_base = json.loads(out_base.read_text(encoding="utf-8"))
            validate_report(rep_base)
            self.assertEqual(rep_base["schema_version"], "1.1")
            self.assertEqual(rep_base["lab"], "raylab")
            self.assertEqual(len(rep_base["sections"]), 2)

            # Candidate with slower restore triggers regression cleanly.
            cand = json.loads(out_base.read_text(encoding="utf-8"))
            cand["sections"][0]["rows"][0]["metrics"]["restore_ms"] = 400.0
            diff_res = diff_reports(rep_base, cand)
            self.assertEqual(diff_res.status, "REGRESS")


if __name__ == "__main__":
    unittest.main()
