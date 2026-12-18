"""Unit tests for repo-local .githooks and tools/install-hooks.sh."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class GitHooksTests(unittest.TestCase):
    def _init_repo(self, tmpdir: str) -> Path:
        repo = Path(tmpdir)
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True, timeout=20)
        shutil.copytree(ROOT / ".githooks", repo / ".githooks")
        (repo / "tools").mkdir()
        shutil.copy2(ROOT / "tools/check_formatting.py", repo / "tools/check_formatting.py")
        shutil.copy2(ROOT / "tools/check_repo_hygiene.py", repo / "tools/check_repo_hygiene.py")
        shutil.copy2(ROOT / "tools/install-hooks.sh", repo / "tools/install-hooks.sh")
        subprocess.run(
            ["bash", "tools/install-hooks.sh"],
            cwd=repo,
            check=True,
            capture_output=True,
            timeout=20,
        )
        return repo

    def _gmail_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.update(
            {
                "GIT_AUTHOR_NAME": "shuming.li",
                "GIT_AUTHOR_EMAIL": "ming.moriarty@gmail.com",
                "GIT_COMMITTER_NAME": "shuming.li",
                "GIT_COMMITTER_EMAIL": "ming.moriarty@gmail.com",
            }
        )
        return env

    def test_install_hooks_check_and_valid_commit(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._init_repo(tmp)
            check = subprocess.run(
                ["bash", "tools/install-hooks.sh", "--check"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertEqual(check.returncode, 0, check.stderr)

            (repo / "hello.txt").write_text("hello\n", encoding="utf-8")
            subprocess.run(["git", "add", "hello.txt"], cwd=repo, check=True, timeout=20)
            commit = subprocess.run(
                ["git", "commit", "-m", "test: valid gmail commit"],
                cwd=repo,
                env=self._gmail_env(),
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertEqual(commit.returncode, 0, commit.stderr)

    def test_commit_msg_rejects_wrong_identity_and_oversize_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._init_repo(tmp)
            (repo / "a.txt").write_text("ok\n", encoding="utf-8")
            subprocess.run(["git", "add", "a.txt"], cwd=repo, check=True, timeout=20)

            bad_env = self._gmail_env()
            bad_env["GIT_AUTHOR_EMAIL"] = "someone@example.com"
            res = subprocess.run(
                ["git", "commit", "-m", "test: bad identity"],
                cwd=repo,
                env=bad_env,
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("RULES.md", res.stderr)

            long_msg = "x" * 2049
            res2 = subprocess.run(
                ["git", "commit", "-m", long_msg],
                cwd=repo,
                env=self._gmail_env(),
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertNotEqual(res2.returncode, 0)
            self.assertIn("2048", res2.stderr)

    def test_pre_commit_blocks_obsidian_trailing_space_and_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._init_repo(tmp)

            # .obsidian state
            (repo / "docs/.obsidian").mkdir(parents=True)
            (repo / "docs/.obsidian/workspace.json").write_text("{}\n", encoding="utf-8")
            subprocess.run(
                ["git", "add", "-f", "docs/.obsidian/workspace.json"],
                cwd=repo,
                check=True,
                timeout=20,
            )
            res = subprocess.run(
                ["git", "commit", "-m", "test: obsidian"],
                cwd=repo,
                env=self._gmail_env(),
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn(".obsidian", res.stderr)
            subprocess.run(["git", "reset", "-q"], cwd=repo, check=True, timeout=20)

            # Windows-incompatible trailing space filename
            bad_file = repo / "bad_name.txt "
            bad_file.write_text("hi\n", encoding="utf-8")
            subprocess.run(["git", "add", "bad_name.txt "], cwd=repo, check=True, timeout=20)
            res2 = subprocess.run(
                ["git", "commit", "-m", "test: trailing space"],
                cwd=repo,
                env=self._gmail_env(),
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertNotEqual(res2.returncode, 0)
            self.assertIn("Windows-incompatible", res2.stderr)
            subprocess.run(["git", "reset", "-q"], cwd=repo, check=True, timeout=20)

            # Secret token pattern (built dynamically to keep this file clean)
            fake_token = "ghp_" + ("A" * 30)
            (repo / "leak.txt").write_text(f"token={fake_token}\n", encoding="utf-8")
            subprocess.run(["git", "add", "leak.txt"], cwd=repo, check=True, timeout=20)
            res3 = subprocess.run(
                ["git", "commit", "-m", "test: secret"],
                cwd=repo,
                env=self._gmail_env(),
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertNotEqual(res3.returncode, 0)
            self.assertIn("credential pattern", res3.stderr)

    def test_chained_global_hook_is_invoked_when_configured(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self._init_repo(tmp)
            global_hooks = Path(tmp) / "global-hooks"
            global_hooks.mkdir()
            marker = Path(tmp) / "chained.log"
            for name in ("pre-commit", "commit-msg"):
                hook = global_hooks / name
                hook.write_text(
                    f"#!/usr/bin/env bash\necho {name} >> '{marker}'\n", encoding="utf-8"
                )
                hook.chmod(0o755)

            subprocess.run(
                ["git", "config", "--local", "xlab.chainedGlobalHooksPath", str(global_hooks)],
                cwd=repo,
                check=True,
                timeout=20,
            )
            (repo / "chained.txt").write_text("ok\n", encoding="utf-8")
            subprocess.run(["git", "add", "chained.txt"], cwd=repo, check=True, timeout=20)
            commit = subprocess.run(
                ["git", "commit", "-m", "test: chained hooks"],
                cwd=repo,
                env=self._gmail_env(),
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            self.assertEqual(commit.returncode, 0, commit.stderr)
            self.assertEqual(
                marker.read_text(encoding="utf-8").splitlines(), ["pre-commit", "commit-msg"]
            )


if __name__ == "__main__":
    unittest.main()
