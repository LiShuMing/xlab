"""Offline regression tests for tools/check_repo_hygiene.py."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECKER = Path(__file__).with_name("check_repo_hygiene.py").resolve()


class RepoHygieneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="xlab hygiene ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write("ok.txt", b"baseline\n")
        self.git("add", "ok.txt")
        self.git("commit", "-qm", "baseline")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=self.root).decode()

    def write(self, path: str, data: bytes) -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

    def run_checker(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(CHECKER), *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )

    def test_clean_range_and_gitlink_pass(self):
        self.write("src/module.py", b"x = 1\n")
        self.git("add", "src/module.py")
        self.git(
            "update-index",
            "--add",
            "--cacheinfo",
            "160000",
            "1234567890123456789012345678901234567890",
            "thirdparty/ref",
        )
        self.git("commit", "-qm", "clean change")
        res = self.run_checker("--base", self.base, "--head", "HEAD")
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_range_blocks_secrets_local_dir_and_large_blob(self):
        fake_aliyun = "LTAI" + ("5tA9B8c7D6e5F4g3H2j1")
        fake_pat = "github_pat_" + ("a1B2c3D4e5F6g7H8i9J0k1L2")
        self.write("labs/demo/.local/out.txt", b"temp\n")
        self.write("config.txt", f"ak={fake_aliyun}\npat={fake_pat}\n".encode())
        self.write("big.txt", b"a" * 2048)
        self.git("add", "-f", "labs/demo/.local/out.txt", "config.txt", "big.txt")
        self.git("commit", "-qm", "violations")

        res = self.run_checker("--base", self.base, "--head", "HEAD", "--max-bytes", "1024")
        self.assertEqual(res.returncode, 1)
        self.assertIn(".local/", res.stderr)
        self.assertIn("Aliyun access key ID", res.stderr)
        self.assertIn("GitHub fine-grained token", res.stderr)
        self.assertIn("exceeds 1024 bytes", res.stderr)

    def test_allow_large_and_env_example_are_permitted(self):
        self.write(".env.example", b"API_KEY=replace-me\n")
        self.write("big.txt", b"x" * 2048)
        self.git("add", ".env.example", "big.txt")
        self.git("commit", "-qm", "allowed")

        res = self.run_checker(
            "--base", self.base, "--head", "HEAD", "--max-bytes", "1024", "--allow-large"
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_bad_ref_or_incomplete_range_fails_closed(self):
        self.assertEqual(self.run_checker("--base", self.base).returncode, 2)
        self.assertEqual(self.run_checker("--base", "--bad-ref", "--head", "HEAD").returncode, 2)


if __name__ == "__main__":
    unittest.main()
