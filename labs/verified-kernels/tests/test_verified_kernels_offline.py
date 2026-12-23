#!/usr/bin/env python3
"""Deterministic, zero-Docker, zero-network offline tests for labs/verified-kernels."""

from __future__ import annotations

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = LAB_ROOT / "tools"
LIBS_DIR = LAB_ROOT.parent / "libs"
for path in (TOOLS_DIR, LIBS_DIR):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import axioms_audit  # noqa: E402
import doctor  # noqa: E402
import export_bench  # noqa: E402
from bench_report import SCHEMA_VERSION_V1_1, validate_report  # noqa: E402


class SourceReferenceTests(unittest.TestCase):
    def test_source_reference_pins_commit_oci_rootfs_and_fallback_digest(self) -> None:
        ref = doctor.load_source_reference()
        lock = doctor.load_image_lock()
        self.assertEqual(ref["upstream_repo"], "https://github.com/anthropics/rattle.git")
        self.assertRegex(ref["commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(ref["license"], "Apache-2.0")

        oci = ref["oci_rootfs"]
        self.assertEqual(oci["repository"], "docker/library/rust")
        self.assertEqual(oci["tag"], "1-bookworm")
        self.assertEqual(oci["manifest_digest"], lock["manifest_digest"])

        container = ref["container"]
        self.assertTrue(container["base_image"].startswith("public.ecr.aws/docker/library/rust:"))
        self.assertRegex(container["base_digest"], r"^sha256:[0-9a-f]{64}$")
        self.assertRegex(container["bazelisk_version"], r"^v\d+\.\d+\.\d+$")


class DoctorEvaluationTests(unittest.TestCase):
    def _base_snapshot(self, **overrides: object) -> doctor.HostSnapshot:
        defaults: dict[str, object] = {
            "arch": "x86_64",
            "system": "Linux",
            "cores": 64,
            "ram_total_gib": 256.0,
            "ram_avail_gib": 200.0,
            "disk_avail_gib": 250.0,
            "has_avx2": True,
            "has_avx512": True,
            "glibc_version": (2, 39),
            "bash_version": (5, 2),
            "coreutils_version": (9, 4),
            "unshare_available": True,
            "taskset_available": True,
            "chroot_available": True,
            "rootfs_ready": True,
            "rootfs_digest": "sha256:" + "b" * 64,
            "pinned_image_digest": "sha256:" + "b" * 64,
            "bazelrc_present": True,
            "bazel_in_local_bin": True,
            "docker_available": True,
            "docker_version": "24.0.0",
            "image_present": True,
            "rattle_cloned": True,
            "rattle_head": "a" * 40,
            "pinned_commit": "a" * 40,
        }
        defaults.update(overrides)
        return doctor.HostSnapshot(**defaults)  # type: ignore[arg-type]

    def test_legacy_glibc_host_with_unshare_is_oci_rootfs_ready_without_docker(self) -> None:
        snap = self._base_snapshot(
            glibc_version=(2, 17),
            bash_version=(4, 2),
            coreutils_version=(8, 22),
            unshare_available=True,
            docker_available=False,
            image_present=False,
        )
        report = doctor.evaluate_snapshot(snap)
        self.assertTrue(report.ready_for_oci_rootfs)
        self.assertTrue(report.ready_for_container)
        self.assertFalse(report.ready_for_docker)
        self.assertFalse(report.native_host_compatible)
        self.assertEqual(len(report.container_required_reasons), 3)
        self.assertEqual(report.blockers, [])

    def test_legacy_glibc_host_without_unshare_and_without_docker_blocks(self) -> None:
        snap = self._base_snapshot(
            glibc_version=(2, 17),
            unshare_available=False,
            docker_available=False,
            image_present=False,
            rootfs_ready=False,
        )
        report = doctor.evaluate_snapshot(snap)
        self.assertFalse(report.ready_for_oci_rootfs)
        self.assertFalse(report.ready_for_container)
        self.assertTrue(
            any("neither unshare OCI rootfs nor Docker daemon" in b for b in report.blockers)
        )

    def test_non_x86_or_no_avx2_blocks(self) -> None:
        snap = self._base_snapshot(arch="arm64", has_avx2=False, ram_total_gib=8.0)
        report = doctor.evaluate_snapshot(snap)
        self.assertFalse(report.ready_for_oci_rootfs)
        self.assertFalse(report.ready_for_container)
        self.assertGreaterEqual(len(report.blockers), 3)


class AxiomsAuditTests(unittest.TestCase):
    def test_clean_runtime_axioms_and_strict_contract(self) -> None:
        axioms_doc = """
        # Auto-generated verdict axioms
        axiom linux.x86_64.syscall_model
        axiom std.alloc.global_heap
        """
        rt_source = """
        #[total]
        pub fn at(&self, index: usize) -> &T
            requires { index < length self.now }
            ensures { specs.IsAt self.now index result.now }
        {
            unsafe { &*self.buffer.as_ptr().add(index) }
        }
        """
        summary = axioms_audit.audit_inputs(axioms_text=axioms_doc, contract_source=rt_source)
        self.assertTrue(summary.trust_boundary_clean)
        self.assertEqual(summary.counts["runtime_tcb"], 2)
        self.assertEqual(summary.counts["foreign_ffi"], 0)
        self.assertEqual(summary.counts["contract_warnings"], 0)

    def test_detects_foreign_ffi_and_tautological_spec_loophole(self) -> None:
        axioms_doc = 'axiom foreign extern "C" fn puts'
        rt_source = """
        unsafe extern "C" {
            fn puts(p: *const u8) -> i32;
        }
        #[unsafe(no_mangle)]
        pub extern "C" fn bad_decode(x: u64) -> u64
            ensures { true }
        {
            x
        }
        """
        summary = axioms_audit.audit_inputs(axioms_text=axioms_doc, contract_source=rt_source)
        self.assertFalse(summary.trust_boundary_clean)
        self.assertEqual(summary.counts["foreign_ffi"], 1)
        self.assertEqual(summary.counts["contract_warnings"], 1)
        kinds = {f.kind for f in summary.findings}
        self.assertIn("tautological_contract", kinds)
        self.assertIn("ffi_import_boundary", kinds)
        self.assertIn("ffi_export_boundary", kinds)


class BenchExportTests(unittest.TestCase):
    def test_export_bench_emits_valid_v1_1_envelope(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "smoke.json"
            rc = export_bench.main(["--demo-offline", "--out", str(out_path)])
            self.assertEqual(rc, 0)
            doc = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["schema_version"], SCHEMA_VERSION_V1_1)
            self.assertEqual(doc["lab"], "verified-kernels")
            validate_report(doc)
            self.assertTrue(re.match(r"^\d{4}-\d{2}-\d{2}T", doc["generated_at"]))


if __name__ == "__main__":
    unittest.main()
