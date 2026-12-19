"""Offline unit and contract tests for `labs/counting/tools/report.py`."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = LAB_ROOT / "tools"
LIBS_ROOT = LAB_ROOT.parent / "libs"
for _path in (TOOLS_DIR, LIBS_ROOT):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import report as counting_report  # noqa: E402
from bench_report import validate_report  # noqa: E402

SAMPLE_CSV = """\
01_atomic,linux,native,64,1,0.00,1024,100000000,500.00,200.00,5.00,1.000
02_stat_perthread,linux,native,64,1,0.00,1024,500000000,500.00,1000.00,1.00,1.000
01_atomic,linux,native,64,4,0.00,1024,50000000,500.00,100.00,40.00,0.950
07_striped,linux,native,64,4,0.00,1024,1200000000,500.00,2400.00,1.67,0.985
"""


def _lab_viewer_command() -> list[str] | None:
    viewer_cli = LAB_ROOT.parent / "lab-viewer" / "src" / "cli.ts"
    node = shutil.which("node")
    if node and viewer_cli.is_file():
        return [node, str(viewer_cli)]
    return None


class CountingReportTests(unittest.TestCase):
    def test_parse_csv_lines_and_reject_malformed_rows(self):
        records = counting_report.parse_csv_lines(SAMPLE_CSV.splitlines())
        self.assertEqual(len(records), 4)
        self.assertEqual(records[0].name, "01_atomic")
        self.assertEqual(records[3].threads, 4)
        self.assertAlmostEqual(records[3].fairness_min_max, 0.985)

        with self.assertRaises(ValueError):
            counting_report.parse_csv_lines(["too,few,columns"])
        with self.assertRaises(ValueError):
            counting_report.parse_csv_lines(
                ["01_atomic,linux,native,64,1,0.00,1024,100,500.00,nan,5.00,1.000"]
            )
        with self.assertRaises(ValueError):
            counting_report.parse_csv_lines(["# only comment", ""])

    def test_build_bench_report_computes_baseline_speedup_and_validates(self):
        records = counting_report.parse_csv_lines(SAMPLE_CSV.splitlines())
        payload = counting_report.build_bench_report(
            records,
            suite="quick",
            seed=20261218,
            env={"os": "Linux 6.8", "cpu": "Test CPU", "git_sha": "deadbeef"},
            generated_at="2026-12-18T15:00:00+08:00",
        )
        validate_report(payload)
        self.assertEqual(payload["lab"], "counting")
        self.assertEqual(payload["summary"]["samples"], 4)
        self.assertEqual(payload["summary"]["sections"], 2)
        self.assertEqual(payload["summary"]["peak_impl"], "07_striped")
        self.assertEqual(payload["summary"]["peak_mops_s"], 2400.0)

        sec_t4 = payload["sections"][1]
        self.assertIn("Threads=4", sec_t4["heading"])
        striped_row = next(r for r in sec_t4["rows"] if r["label"] == "07_striped")
        self.assertEqual(striped_row["metrics"]["speedup_vs_atomic"], 24.0)

    def test_cli_input_to_output_and_lab_viewer_compatibility(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            csv_path = root / "sample.csv"
            out_path = root / "bench-report.json"
            csv_path.write_text(SAMPLE_CSV, encoding="utf-8")

            rc = counting_report.main(
                ["--input", str(csv_path), "--output", str(out_path), "--suite", "quick"]
            )
            self.assertEqual(rc, 0)
            payload = json.loads(out_path.read_text(encoding="utf-8"))
            validate_report(payload)
            self.assertEqual(payload["lab"], "counting")

            cmd = _lab_viewer_command()
            if cmd is not None:
                proc = subprocess.run(
                    [*cmd, "--input", str(out_path), "--format", "markdown"],
                    capture_output=True,
                    text=True,
                    check=True,
                    timeout=30,
                )
                self.assertIn("Parallel Counter Benchmark", proc.stdout)
                self.assertIn("07_striped", proc.stdout)

    def test_parse_json_lines_and_v1_1_schema(self):
        sample_json = json.dumps(
            {
                "name": "08_lim_membarrier",
                "os": "linux",
                "arch": "native",
                "cache_line_size": 64,
                "threads": 16,
                "read_pct": 0.0,
                "batch": 1024,
                "limit": 0,
                "total_ops": 500000000,
                "limit_rejects": 0,
                "elapsed_ms": 250.0,
                "mops_s": 2000.0,
                "ns_per_op": 8.0,
                "fairness_min_max": 0.99,
                "cv_pct": 1.25,
            }
        )
        records = counting_report.parse_json_lines([sample_json])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].name, "08_lim_membarrier")
        self.assertAlmostEqual(records[0].cv_pct, 1.25)
        payload = counting_report.build_bench_report(
            records,
            suite="manycore",
            env={"os": "Linux 4.19", "cpu": "Test CPU", "git_sha": "deadbeef"},
        )
        validate_report(payload)
        self.assertEqual(payload["schema_version"], "1.1")
        self.assertIn("mops_s", payload["metric_specs"])


if __name__ == "__main__":
    unittest.main()
