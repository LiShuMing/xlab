#!/usr/bin/env python3
"""Offline tests for OCI rootfs extraction boundaries, lock identity, and bazelrc guardrails."""

from __future__ import annotations

import io
import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

LAB_ROOT = Path(__file__).resolve().parents[1]
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from bootstrap import READY_MARKER, extract_layer, verify_ready, write_bazelrc  # noqa: E402


class LayerExtractionTests(unittest.TestCase):
    def extract(self, members: list[tuple[str, str, str]], directory: Path) -> Path:
        layer = directory / "layer.tar"
        root = directory / "root"
        root.mkdir(exist_ok=True)
        with tarfile.open(layer, "w") as archive:
            for name, kind, value in members:
                member = tarfile.TarInfo(name)
                if kind == "symlink":
                    member.type = tarfile.SYMTYPE
                    member.linkname = value
                    archive.addfile(member)
                elif kind == "hardlink":
                    member.type = tarfile.LNKTYPE
                    member.linkname = value
                    archive.addfile(member)
                elif kind == "dir":
                    member.type = tarfile.DIRTYPE
                    member.mode = 0o755
                    archive.addfile(member)
                else:
                    data = value.encode()
                    member.size = len(data)
                    member.mode = 0o644
                    archive.addfile(member, io.BytesIO(data))
        extract_layer(layer, root)
        return root

    def test_parent_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            with self.assertRaises(ValueError):
                self.extract([("../outside", "file", "escape")], directory)
            self.assertFalse((directory / "outside").exists())

    def test_whiteout_parent_traversal_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            sentinel = directory / "preserve"
            sentinel.write_text("outside-rootfs", encoding="utf-8")
            with self.assertRaises(ValueError):
                self.extract([(".wh...", "file", "")], directory)
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "outside-rootfs")

    def test_symlink_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, self.assertRaises(ValueError):
            self.extract([("link", "symlink", "../../outside")], Path(temporary))

    def test_hardlink_escape_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, self.assertRaises(ValueError):
            self.extract([("hlink", "hardlink", "../../outside")], Path(temporary))

    def test_absolute_guest_link_stays_inside_root(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = self.extract(
                [
                    ("usr/lib/value", "file", "inside"),
                    ("lib", "symlink", "/usr/lib"),
                    ("lib/second", "file", "also-inside"),
                ],
                Path(temporary),
            )
            self.assertEqual((root / "lib/value").read_text(encoding="utf-8"), "inside")
            self.assertEqual((root / "usr/lib/second").read_text(encoding="utf-8"), "also-inside")

    def test_whiteout_and_opaque_dir_only_affect_rootfs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.extract(
                [
                    ("keep", "file", "yes"),
                    ("remove", "file", "old"),
                    ("sub/a", "file", "1"),
                    ("sub/b", "file", "2"),
                ],
                directory,
            )
            root = self.extract(
                [(".wh.remove", "file", ""), ("sub/.wh..wh..opq", "file", "")],
                directory,
            )
            self.assertTrue((root / "keep").exists())
            self.assertFalse((root / "remove").exists())
            self.assertEqual(list((root / "sub").iterdir()), [])

    def test_later_layer_overwrites_existing_file_and_symlink(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            self.extract(
                [("etc/conf", "file", "v1"), ("etc/link", "symlink", "/etc/conf")], directory
            )
            root = self.extract(
                [("etc/conf", "file", "v2"), ("etc/link", "file", "regular")], directory
            )
            self.assertEqual((root / "etc/conf").read_text(encoding="utf-8"), "v2")
            self.assertFalse((root / "etc/link").is_symlink())
            self.assertEqual((root / "etc/link").read_text(encoding="utf-8"), "regular")


class RootfsIdentityAndBazelrcTests(unittest.TestCase):
    def test_image_lock_pins_rust_bookworm_manifest_and_layers(self) -> None:
        lock = json.loads((LAB_ROOT / "image.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["registry"], "https://public.ecr.aws")
        self.assertEqual(lock["repository"], "docker/library/rust")
        self.assertEqual(lock["tag"], "1-bookworm")
        self.assertRegex(lock["manifest_digest"], r"^sha256:[0-9a-f]{64}$")
        self.assertGreaterEqual(len(lock["layers"]), 1)
        for layer in lock["layers"]:
            self.assertRegex(layer["digest"], r"^sha256:[0-9a-f]{64}$")
            self.assertGreater(layer["size"], 0)

    def test_ready_digest_matches_lock(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / READY_MARKER).write_text("sha256:installed\n", encoding="utf-8")
            lock = root / "image.lock.json"
            lock.write_text(json.dumps({"manifest_digest": "sha256:installed"}), encoding="utf-8")
            self.assertEqual(verify_ready(root, lock), "sha256:installed")

    def test_mismatch_preserves_installed_environment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            marker = root / READY_MARKER
            marker.write_text("sha256:installed\n", encoding="utf-8")
            lock = root / "image.lock.json"
            lock.write_text(json.dumps({"manifest_digest": "sha256:new"}), encoding="utf-8")
            with self.assertRaisesRegex(SystemExit, "differs"):
                verify_ready(root, lock)
            self.assertEqual(marker.read_text(encoding="utf-8"), "sha256:installed\n")

    def test_write_bazelrc_creates_bounded_guardrails(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            local = Path(temporary)
            rc_path = write_bazelrc(local, cpus=4, heap_gb=6, idle_secs=900)
            text = rc_path.read_text(encoding="utf-8")
            self.assertIn("startup --output_user_root=/lab/.local/bazel-cache", text)
            self.assertIn("startup --max_idle_secs=900", text)
            self.assertIn("startup --host_jvm_args=-Xmx6g", text)
            self.assertIn("common --repository_cache=/lab/.local/bazel-repo-cache", text)
            self.assertIn("build --jobs=4", text)
            self.assertIn("build --local_resources=cpu=4", text)
            home_rc = (local / "home" / ".bazelrc").read_text(encoding="utf-8")
            self.assertIn("import /lab/.local/bazelrc", home_rc)


if __name__ == "__main__":
    unittest.main()
