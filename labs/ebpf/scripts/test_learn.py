"""Unit tests for labs/ebpf/scripts/learn.py."""

from __future__ import annotations

import contextlib
import io
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learn


class LearnCurriculumTests(unittest.TestCase):
    def test_unique_ids_and_valid_tracks(self) -> None:
        ids = [lesson.id for lesson in learn.LESSONS]
        self.assertEqual(len(ids), len(set(ids)), "lesson IDs must be unique")

        track_ids = [track.id for track in learn.TRACKS]
        self.assertEqual(len(track_ids), len(set(track_ids)), "track IDs must be unique")

        for track in learn.TRACKS:
            self.assertTrue(track.lesson_ids, f"track {track.id} must not be empty")
            for lid in track.lesson_ids:
                self.assertIn(
                    lid, learn.LESSON_BY_ID, f"track {track.id} references unknown lesson {lid}"
                )

        for lesson in learn.LESSONS:
            self.assertTrue(lesson.tracks, f"lesson {lesson.id} must belong to at least one track")
            for tid in lesson.tracks:
                self.assertIn(
                    tid, learn.TRACK_BY_ID, f"lesson {lesson.id} references unknown track {tid}"
                )

    def test_local_lessons_exist_on_disk(self) -> None:
        for lesson in learn.LESSONS:
            if lesson.source != "local":
                continue
            path = learn.EBPF_ROOT / lesson.rel_path
            self.assertTrue(path.is_dir(), f"local lesson dir missing: {path}")


class LearnCliFlowTests(unittest.TestCase):
    def _run_cli(self, argv: list[str]) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            rc = learn.main(argv)
        return rc, stdout.getvalue(), stderr.getvalue()

    def test_progress_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            progress_file = str(Path(tmp) / "progress.json")

            rc, out, _ = self._run_cli(
                ["--progress-file", progress_file, "next", "--track", "core"]
            )
            self.assertEqual(rc, 0)
            self.assertIn("lab-01", out)

            rc, out, _ = self._run_cli(
                ["--progress-file", progress_file, "done", "lab-01", "--note", "verified folio"]
            )
            self.assertEqual(rc, 0)
            self.assertIn("lab-01", out)

            rc, out, _ = self._run_cli(
                ["--progress-file", progress_file, "next", "--track", "core"]
            )
            self.assertEqual(rc, 0)
            self.assertIn("lab-03", out)

            rc, out, _ = self._run_cli(["--progress-file", progress_file, "status"])
            self.assertEqual(rc, 0)
            self.assertIn("verified folio", out)

            rc, out, _ = self._run_cli(["--progress-file", progress_file, "undone", "lab-01"])
            self.assertEqual(rc, 0)
            rc, out, _ = self._run_cli(
                ["--progress-file", progress_file, "next", "--track", "core"]
            )
            self.assertEqual(rc, 0)
            self.assertIn("lab-01", out)

    def test_dry_run_bootstrap_and_lessons(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tut_dir = str(Path(tmp) / "bpf-developer-tutorial")

            rc, out, _ = self._run_cli(
                [
                    "--tutorial-dir",
                    tut_dir,
                    "bootstrap",
                    "--source",
                    "gitee",
                    "--with-eunomia",
                    "--dry-run",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertIn("https://gitee.com/yunwei37/bpf-developer-tutorial.git", out)
            self.assertIn("submodule update --init --recursive", out)
            self.assertIn("ecc", out)
            self.assertIn("ecli", out)

            for lid, expected in (
                ("lab-01", "make run-01"),
                ("lab-03", "make run-03"),
                ("lab-03-pipeline", "./inspect_pipeline.sh"),
                ("tut-03", "ecli"),
                ("tut-11", "make"),
            ):
                rc, out, _ = self._run_cli(["--tutorial-dir", tut_dir, "run", lid, "--dry-run"])
                self.assertEqual(rc, 0, f"dry-run failed for {lid}")
                self.assertIn(expected, out)

    def test_detect_helpers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lesson_dir = Path(tmp) / "11-bootstrap"
            lesson_dir.mkdir()
            (lesson_dir / "bootstrap.bpf.c").write_text("// bpf\n", encoding="utf-8")
            (lesson_dir / "bootstrap.c").write_text("// user\n", encoding="utf-8")
            exe = lesson_dir / "bootstrap"
            exe.write_text("#!/bin/sh\n", encoding="utf-8")
            exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

            bpf_src = learn.find_tutorial_bpf_source(lesson_dir)
            self.assertEqual(bpf_src, lesson_dir / "bootstrap.bpf.c")

            detected = learn.detect_libbpf_binary(lesson_dir)
            self.assertEqual(detected, exe)


if __name__ == "__main__":
    unittest.main()
