"""labs/ 的主题独立性与放置约定守卫。

四条不变量：

1. 每个受控 `labs/<topic>/` 必须有 README.md，否则主题无法被索引。
2. lab 内不得出现指向兄弟语言目录的相对引用（`../python/`、`../cc/` 等）。
3. lab 内代码/构建文件不得出现未经 `tools/modules.toml` 声明的跨主题相对引用
   （`../<other-lab>/`）；共享代码必须上提到 `labs/<topic>/common/` 或 `labs/libs/`。
4. lab 内不得写死本机 home 路径（`/Users/*`、`/home/*/work/`、`/home/*/xwork/`），
   否则换机器就失效。
"""

import re
import subprocess
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABS = ROOT / "labs"
MANIFEST_PATH = ROOT / "tools/modules.toml"

TEXT_SUFFIXES = {
    ".md",
    ".cc",
    ".c",
    ".h",
    ".hh",
    ".py",
    ".sh",
    ".toml",
    ".json",
    ".txt",
    ".mk",
    ".rs",
    ".go",
    ".ts",
    ".js",
    ".cjs",
    ".yaml",
    ".yml",
}
CODE_SUFFIXES = TEXT_SUFFIXES - {".md", ".txt"}
TEXT_FILENAMES = {"Makefile", "CMakeLists.txt"}
SIBLING_ROOTS = (
    "cc",
    "python",
    "rust",
    "go",
    "typescript",
    "java",
    "ocaml",
    "lean4",
    "shell",
    "docs",
)
CROSS_REF = re.compile(r"\.\./(?:" + "|".join(SIBLING_ROOTS) + r")/")
RELATIVE_LAB_REF = re.compile(r"(?:\.\./)+([a-z0-9-]+)/")
HOME_PATH = re.compile(r"(?:/Users/[A-Za-z0-9_.-]+/|/home/[A-Za-z0-9_.-]+/(?:x?work)/)")
# 生成物不参与不变量检查：`.local` 是本地运行环境，`site-packages` 是第三方源码。
SKIP_PARTS = {
    ".venv",
    "node_modules",
    "__pycache__",
    ".git",
    "bin",
    ".local",
    "site-packages",
    "rootfs",
    "uv-cache",
}


def tracked_lab_paths():
    out = subprocess.check_output(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--", "labs/"],
    ).decode()
    return [name for name in out.split("\0") if name]


def tracked_lab_topics():
    topics = sorted(
        {parts[1] for name in tracked_lab_paths() if len(parts := Path(name).parts) >= 3}
    )
    return [LABS / topic for topic in topics]


def lab_text_files():
    for name in tracked_lab_paths():
        path = ROOT / name
        if not path.is_file():
            continue
        if any(part in SKIP_PARTS for part in path.parts):
            continue
        if path.suffix.lower() in TEXT_SUFFIXES or path.name in TEXT_FILENAMES:
            yield path


def load_allowed_lab_deps() -> dict[str, set[str]]:
    with MANIFEST_PATH.open("rb") as fh:
        data = tomllib.load(fh)
    return {
        topic: set(entry.get("allowed_deps", ())) for topic, entry in data.get("labs", {}).items()
    }


class LabIsolationTests(unittest.TestCase):
    def test_every_topic_has_readme(self):
        topics = tracked_lab_topics()
        self.assertTrue(topics, "labs/ 下至少应有一个受控主题目录")
        for topic in topics:
            with self.subTest(topic=topic.name):
                self.assertTrue((topic / "README.md").is_file(), f"{topic.name} 缺少 README.md")

    def test_no_cross_topic_relative_reference(self):
        for path in lab_text_files():
            text = path.read_text(errors="replace")
            for match in CROSS_REF.finditer(text):
                self.fail(
                    f"{path.relative_to(ROOT)} 出现跨根目录引用 {match.group(0)}；"
                    "共享代码应上提到 labs/<topic>/common/ 或 labs/libs/"
                )

    def test_no_undeclared_cross_lab_code_reference(self):
        topic_names = {topic.name for topic in tracked_lab_topics()}
        allowed_deps = load_allowed_lab_deps()
        for path in lab_text_files():
            if path.suffix.lower() not in CODE_SUFFIXES and path.name not in TEXT_FILENAMES:
                continue
            rel = path.relative_to(ROOT)
            current_topic = rel.parts[1]
            allowed = allowed_deps.get(current_topic, set())
            text = path.read_text(errors="replace")
            for match in RELATIVE_LAB_REF.finditer(text):
                target = match.group(1)
                if target in topic_names and target != current_topic and target not in allowed:
                    self.fail(
                        f"{rel} 出现未声明的跨 lab 相对引用 {match.group(0)}；"
                        "请上提到 labs/libs/，或经评审后在 tools/modules.toml 的 allowed_deps 显式声明"
                    )

    def test_no_absolute_home_path(self):
        for path in lab_text_files():
            text = path.read_text(errors="replace")
            for match in HOME_PATH.finditer(text):
                self.fail(
                    f"{path.relative_to(ROOT)} 写死了本机路径 {match.group(0)}；"
                    "改用相对路径或 $HOME"
                )


if __name__ == "__main__":
    unittest.main()
