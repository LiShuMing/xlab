#!/usr/bin/env python3
"""Offline tests for unified `labs/verified-kernels/lab.py` CLI (`tracks`, `audit`, `export-bench`, `diff`)."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

LAB_ROOT = Path(__file__).resolve().parents[1]
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

import lab  # noqa: E402


class LabTracksTests(unittest.TestCase):
    def test_tracks_lists_all_phases_and_json_filter(self) -> None:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = lab.main(["tracks", "--json"])
        self.assertEqual(rc, 0)
        payload = json.loads(buf.getvalue())
        ids = [item["id"] for item in payload]
        self.assertEqual(ids, ["phase0-env", "phase1-bounds", "phase2-walkv", "phase3-ffi"])

        buf_single = io.StringIO()
        with redirect_stdout(buf_single):
            rc2 = lab.main(["tracks", "--track", "phase0-env"])
        self.assertEqual(rc2, 0)
        self.assertIn("p0-bootstrap", buf_single.getvalue())

    def test_unknown_track_exits_nonzero(self) -> None:
        with self.assertRaises(SystemExit):
            lab.select_tracks("nonexistent-track")


class LabBenchAndDiffTests(unittest.TestCase):
    def test_export_bench_and_diff_regression_detection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            tmp = Path(temporary)
            base_out = tmp / "baseline.json"
            cand_out = tmp / "candidate.json"
            ledger = tmp / "ledger.jsonl"

            with patch.object(lab, "LOCAL_DIR", tmp):
                out = lab.run_export_bench(
                    input_path=None,
                    demo_offline=True,
                    out_path=base_out,
                    ledger_path=ledger,
                )
            self.assertEqual(out, base_out)
            self.assertTrue(ledger.is_file())

            # Identical candidate -> PASS
            cand_doc = json.loads(base_out.read_text(encoding="utf-8"))
            cand_out.write_text(json.dumps(cand_doc, indent=2), encoding="utf-8")
            buf_ok = io.StringIO()
            with redirect_stdout(buf_ok):
                rc_ok = lab.main(["diff", str(base_out), str(cand_out), "--fail-on-regression"])
            self.assertEqual(rc_ok, 0)

            # Degrade wall_s sharply -> REGRESS -> exit 1 with --fail-on-regression
            cand_doc["sections"][0]["rows"][0]["metrics"]["wall_s"] = 5.0
            cand_out.write_text(json.dumps(cand_doc, indent=2), encoding="utf-8")
            buf_reg = io.StringIO()
            with redirect_stdout(buf_reg):
                rc_reg = lab.main(
                    ["diff", str(base_out), str(cand_out), "--json", "--fail-on-regression"]
                )
            self.assertEqual(rc_reg, 1)
            diff_payload = json.loads(buf_reg.getvalue())
            self.assertEqual(diff_payload["status"], "REGRESS")


class LabAuditAndEnvDryRunTests(unittest.TestCase):
    def test_lab_audit_fails_on_spec_loophole(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            src = Path(temporary) / "bad.rt"
            src.write_text("pub fn bad(x: u64) -> u64 ensures { true } { x }\n", encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = lab.main(["audit", "--source", str(src), "--fail-on-warning"])
            self.assertEqual(rc, 1)
            self.assertIn("tautological_contract", buf.getvalue())

    def test_env_sh_dry_run_materializes_bazelrc_without_rootfs(self) -> None:
        proc = subprocess.run(
            ["bash", str(LAB_ROOT / "env.sh"), "--dry-run"],
            cwd=LAB_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("cpu_list=", proc.stdout)
        self.assertIn("bazelrc=", proc.stdout)
        self.assertTrue((LAB_ROOT / ".local" / "bazelrc").is_file())

    def test_tracked_rattle_examples_exist_and_pass_offline_contract_audit(self) -> None:
        for ex in lab.RATTLE_EXAMPLES:
            src = LAB_ROOT / ex.source_rel
            self.assertTrue(src.is_file(), f"missing example: {src}")
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = lab.main(["audit", "--source", str(src), "--fail-on-warning"])
            self.assertEqual(rc, 0, f"expected clean audit for {ex.name}: {buf.getvalue()}")

        loophole = LAB_ROOT / lab.LOOPHOLE_DEMO_REL
        self.assertTrue(loophole.is_file())
        buf_bad = io.StringIO()
        with redirect_stdout(buf_bad):
            rc_bad = lab.main(["audit", "--source", str(loophole), "--fail-on-warning"])
        self.assertEqual(rc_bad, 1)
        self.assertIn("tautological_contract", buf_bad.getvalue())

    def test_build_rattle_command_includes_stdlib_chain(self) -> None:
        cmd = lab.build_rattle_command(
            Path("/usr/local/bin/rattle"),
            Path("/opt/rattle/library"),
            crate_name="demo",
            source_path=Path("/lab/demo/src/main.rt"),
            output_path=Path("/tmp/demo"),
            optimize_o3=True,
        )
        self.assertEqual(
            cmd[:7],
            [
                "/usr/local/bin/rattle",
                "build",
                "--unproved",
                "-O3",
                "--whole-program",
                "--no-debug-assertions",
                "demo",
            ],
        )
        self.assertIn("core=/opt/rattle/library/core/src/lib.rt", cmd)
        self.assertIn("demo=/lab/demo/src/main.rt,core,std", cmd)

    def test_parse_kernel_metrics_extracts_checksum_and_timing(self) -> None:
        walkv_out = (
            "walkv: self_tests=ok crc_rfc3720=0xe3069283\n"
            "walkv: frames=4096 live=819 repeats=50 checksum=4348894235676689992 "
            "elapsed_ms=49.439 frames_per_sec=4142454.1\n"
        )
        csum, ms, tput = lab.parse_kernel_metrics(walkv_out, lab.BENCH_KERNELS[0].metric_line_re)
        self.assertEqual(csum, 4348894235676689992)
        self.assertAlmostEqual(ms, 49.439)
        self.assertAlmostEqual(tput, 4142454.1)

        hmap_out = (
            "hashmap: lookups=3276800 checksum=2483618500685200 elapsed_ms=85.483 mops=38.33\n"
        )
        csum2, ms2, tput2 = lab.parse_kernel_metrics(hmap_out, lab.BENCH_KERNELS[1].metric_line_re)
        self.assertEqual(csum2, 2483618500685200)
        self.assertAlmostEqual(ms2, 85.483)
        self.assertAlmostEqual(tput2, 38.33)

        cache_out = "cache: ops=2000000 checksum=261880891140 elapsed_ms=149.833 mops=13.35\n"
        csum3, ms3, tput3 = lab.parse_kernel_metrics(cache_out, lab.BENCH_KERNELS[2].metric_line_re)
        self.assertEqual(csum3, 261880891140)
        self.assertAlmostEqual(ms3, 149.833)
        self.assertAlmostEqual(tput3, 13.35)

        conc_out = "concurrency: ops=600000 checksum=85368911168 elapsed_ms=63.080 mops=9.51\n"
        csum4, ms4, tput4 = lab.parse_kernel_metrics(conc_out, lab.BENCH_KERNELS[3].metric_line_re)
        self.assertEqual(csum4, 85368911168)
        self.assertAlmostEqual(ms4, 63.080)
        self.assertAlmostEqual(tput4, 9.51)


if __name__ == "__main__":
    unittest.main()
