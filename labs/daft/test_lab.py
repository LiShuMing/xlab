"""Data ownership checks run without installing Daft or Arrow."""

import hashlib
import json
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

import lab


class DataOwnershipTests(unittest.TestCase):
    def test_unowned_partition_is_preserved_before_any_deletion(self):
        self.check_conflict(symlink=False)

    def test_dangling_partition_symlink_is_preserved(self):
        self.check_conflict(symlink=True)

    def check_conflict(self, symlink):
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary)
            data = local / "data"
            data.mkdir()
            owned = data / "part-0000.parquet"
            owned.write_bytes(b"owned-data")
            manifest = {
                "files": [
                    {"name": owned.name, "sha256": hashlib.sha256(owned.read_bytes()).hexdigest()}
                ]
            }
            (data / "manifest.json").write_text(json.dumps(manifest))
            conflict = data / "part-0001.parquet"
            outside = local / "must-not-be-created"
            if symlink:
                conflict.symlink_to(outside)
            else:
                conflict.write_bytes(b"user-data")
            # Only the preflight should run: dependency stubs have no compute API.
            arrow = types.ModuleType("pyarrow")
            parquet = types.ModuleType("pyarrow.parquet")
            arrow.parquet = parquet
            numpy = types.ModuleType("numpy")
            numpy.int64 = int
            numpy.arange = lambda *args, **kwargs: self.fail(
                "Reached computation before rejecting an unowned partition"
            )
            modules = {"numpy": numpy, "pyarrow": arrow, "pyarrow.parquet": parquet}
            with (
                patch.object(lab, "LOCAL", local),
                patch.dict("sys.modules", modules),
                self.assertRaisesRegex(SystemExit, "Unowned|symlink"),
            ):
                lab.generate(2, 2, False)
            self.assertEqual(owned.read_bytes(), b"owned-data")
            self.assertEqual(json.loads((data / "manifest.json").read_text()), manifest)
            if symlink:
                self.assertTrue(conflict.is_symlink())
                self.assertFalse(outside.exists())
            else:
                self.assertEqual(conflict.read_bytes(), b"user-data")


class BenchExportTests(unittest.TestCase):
    def test_export_run_to_bench_report_and_regression_diff(self):
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary)
            run_dir = local / "runs" / "20261219T000001Z-deadbeef"
            run_dir.mkdir(parents=True)
            (run_dir / "summary.json").write_text(
                json.dumps(
                    {
                        "run_id": run_dir.name,
                        "case": "compute",
                        "mode": "timing",
                        "repeats": 2,
                        "threads": 4,
                        "status": "passed",
                        "failures": [],
                    }
                )
            )
            (run_dir / "input.json").write_text(json.dumps({"rows": 100_000, "files": []}))
            for variant, secs in (("builtin", [0.012, 0.014]), ("row", [0.250, 0.260])):
                for idx, val in enumerate(secs):
                    vdir = run_dir / f"compute-{variant}-{idx}"
                    vdir.mkdir()
                    (vdir / "result.json").write_text(
                        json.dumps(
                            {
                                "case": "compute",
                                "variant": variant,
                                "status": "passed",
                                "query_seconds": val,
                                "observations": {
                                    "peak_pss_bytes": 100 * 1024 * 1024,
                                    "batch_calls": None,
                                    "udf_input_rows": None,
                                    "initializations": None,
                                },
                            }
                        )
                    )
            with patch.object(lab, "LOCAL", local):
                out = lab.export_run_to_bench_report(run_dir)
                br = lab._import_bench_report()
                rep = json.loads(out.read_text(encoding="utf-8"))
                br.validate_report(rep)
                self.assertEqual(rep["schema_version"], "1.1")
                self.assertEqual(rep["lab"], "daft")
                self.assertEqual(rep["summary"]["threads"], 4)
                self.assertTrue((local / "ledger.jsonl").exists())

                cand = json.loads(out.read_text(encoding="utf-8"))
                cand["sections"][0]["rows"][0]["metrics"]["query_ms"] = 40.0
                diff_res = br.diff_reports(rep, cand)
                self.assertEqual(diff_res.status, "REGRESS")


if __name__ == "__main__":
    unittest.main()
