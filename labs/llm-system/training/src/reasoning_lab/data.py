"""Immutable dataset snapshots with semantic split disjointness.

数据集只生成一次、写盘、之后只读。理由是可复现：训练、评测、比较都引用同一份 jsonl，
不能“今天重跑一次数据生成”就把昨天实验的题换掉。

两个不变量：
    语义去重   以 task_id（题目内容的哈希）去重，而不是比文本；同一道题不会同时出现在 train 与 dev
    内容校验   manifest 存每个 split 的行数与哈希，加载时复核；手改任何一行 jsonl 都会失败

一个例外：multi_answer 会在 train 内把同一道题展开成多行（每题多条合法解），
所以 train 的 task_id 可以重复；dev/test/ood 永远是一题一行，不影响配对比较。
"""

from __future__ import annotations

import json
import random
from pathlib import Path

from .tasks import RULE_VERSION, digest, make_task, maze_paths, verify


def write_json(path: Path, value: object) -> None:
    # ensure_ascii=False 让中文保持可读；allow_nan=False 是故意的：
    # NaN/Infinity 不是合法 JSON，宁可在写入时报错，也不要产出别的语言读不了的文件
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in records)
    )


def generate_dataset(
    output: Path,
    task: str,
    seed: int,
    counts: dict[str, int],
    difficulty: str = "L2",
    extra_train: dict | None = None,
    multi_answer: dict | None = None,
) -> dict:
    """生成四个 split（train/dev/test/ood）加一个 dev-quick 子集。

    counts 由调用方给出，例如 {"train": 1000, "dev": 200, "test": 400, "ood": 200}。
    返回的 manifest 会被写进 manifest.json，并在训练与评测时被再次校验。

    extra_train 是课程化的简单档，形如 {"size": 3, "count": 51, "every": 4}：
    它在四个 split 全部生成完之后才追加，所以 dev/test/ood 与不加课程的快照逐字节
    相同，旧 baseline 的逐题结果仍可直接对齐；train 按每 every 条基础样本插 1 条
    简单样本交错，否则固定步数的训练顺着游标取样本，永远轮不到末尾的简单档。

    multi_answer 形如 {"lengths": [6, 8, 10], "per_length": 1}：对 train 的每道 maze，
    紧跟在原行后面补上其他长度的合法解，同一道题于是有多条正确答案。
    这是打破“网格尺寸到答案长度”映射表的唯一办法：只给最短解时，长度信息是冗余的。
    """
    # 目录已存在就拒绝：快照不可变，覆盖会让旧实验的题集无法恢复
    if output.exists():
        raise FileExistsError(f"Dataset snapshots are immutable; choose a new path: {output}")
    if not counts or any(n < 1 for n in counts.values()):
        raise ValueError("Every split needs at least one question")
    if "train" not in counts or "dev" not in counts:
        raise ValueError("Dataset counts must include at least 'train' and 'dev' splits")
    if extra_train is not None:
        if task != "maze":
            raise ValueError("extra_train curriculum is only supported for task='maze'")
        size = extra_train.get("size", 0)
        extra_count = extra_train.get("count", 0)
        every = extra_train.get("every", 4)
        if size < 2 or extra_count < 1 or every < 1:
            raise ValueError("extra_train requires size >= 2, count >= 1 and every >= 1")
    if multi_answer is not None:
        if task != "maze":
            raise ValueError("multi_answer expansion is only supported for task='maze'")
        raw_lengths = multi_answer.get("lengths") or ()
        per_length = multi_answer.get("per_length", 0)
        if not raw_lengths or any(length < 1 for length in raw_lengths) or per_length < 1:
            raise ValueError("multi_answer requires non-empty positive lengths and per_length >= 1")
    rng = random.Random(seed)
    seen, splits = set(), {}
    for split, count in counts.items():
        rows = []
        # 尝试次数设上限而不是 while True：题目空间太小的时候要显式失败，
        # 否则脚本会在这里无限转圈
        for _attempt in range(max(10000, count * 500)):
            if len(rows) == count:
                break
            # L2 is the first curriculum. L1's finite space must not be inflated.
            level = (
                "L1"
                if task == "countdown" and difficulty == "L2" and len(rows) < count // 10
                else difficulty
            )
            item = make_task(task, rng, level, ood=split == "ood")
            # task_id 是题目内容的哈希：同一道题（即使换个顺序生成）也不会重复入集，
            # 而且跨 split 共用一个 seen 集合，保证 train 与 dev 不重叠
            if item["task_id"] in seen:
                continue
            seen.add(item["task_id"])
            rows.append(item)
        if len(rows) != count:
            raise ValueError(
                f"Insufficient distinct {task} questions for {split}: {len(rows)}/{count}"
            )
        splits[split] = rows
    if extra_train:
        size, count = extra_train["size"], extra_train["count"]
        easy = []
        for _ in range(max(10000, count * 500)):
            if len(easy) == count:
                break
            item = make_task(task, rng, difficulty, maze_size=size)
            if item["task_id"] in seen:
                continue
            seen.add(item["task_id"])
            easy.append(item)
        if len(easy) != count:
            raise ValueError(
                f"Insufficient distinct {task} questions for extra_train: {len(easy)}/{count}"
            )
        every = extra_train.get("every", 4)
        merged = []
        for index, row in enumerate(splits["train"]):
            merged.append(row)
            if (index + 1) % every == 0:
                merged.append(easy[((index + 1) // every - 1) % len(easy)])
        splits["train"] = merged
    if multi_answer:
        lengths = tuple(multi_answer["lengths"])
        per_length = multi_answer["per_length"]
        expanded = []
        for row in splits["train"]:
            expanded.append(row)
            variants = maze_paths(row["payload"]["grid"], lengths, per_length)
            for length in lengths:
                for path in variants.get(length, []):
                    if path == row["answer"]:
                        continue
                    variant = dict(row)
                    variant["answer"] = path
                    if not verify(variant, path).correct:
                        raise RuntimeError("Solver/verifier disagreement on multi_answer variant")
                    expanded.append(variant)
        splits["train"] = expanded
    output.mkdir(parents=True)
    manifest = {
        "schema": 1,
        "task": task,
        "seed": seed,
        "rule_version": RULE_VERSION,
        "curriculum": difficulty,
        "splits": {
            name: {"count": len(rows), "hash": digest(rows)} for name, rows in splits.items()
        },
    }
    if extra_train:
        manifest["curriculum_extra"] = {
            "size": extra_train["size"],
            "count": extra_train["count"],
            "every": extra_train.get("every", 4),
        }
    if multi_answer:
        manifest["multi_answer"] = {
            "lengths": list(multi_answer["lengths"]),
            "per_length": multi_answer["per_length"],
        }
    for name, rows in splits.items():
        write_jsonl(output / f"{name}.jsonl", rows)
    # dev-quick 就是 dev 的前 50 题，单独落一份只是为了让选择集有稳定名字；
    # 它不参与 hash 校验的独立性，仍然是 dev 的子集
    write_jsonl(output / "dev-quick.jsonl", splits["dev"][:50])
    manifest["splits"]["dev-quick"] = {
        "count": len(splits["dev"][:50]),
        "hash": digest(splits["dev"][:50]),
    }
    write_json(output / "manifest.json", manifest)
    return manifest


def load_dataset(path: Path, split: str) -> list[dict]:
    """读一个 split，并复核它没有被改过。

    两道校验缺一不可：
        rule_version  判卷规则变了，旧数据的 answer 与标签可能不再成立
        hash          行数或内容变了一点，之前的评测结果就不能再拿来做比较
    """
    manifest = json.loads((path / "manifest.json").read_text())
    if manifest["rule_version"] != RULE_VERSION:
        raise ValueError("Verifier/data rule version mismatch")
    rows = read_jsonl(path / f"{split}.jsonl")
    expected = manifest["splits"][split]
    if len(rows) != expected["count"] or digest(rows) != expected["hash"]:
        raise ValueError(f"Dataset checksum mismatch: {split}")
    return rows
