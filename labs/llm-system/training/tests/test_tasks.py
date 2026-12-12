import json
import random
import sqlite3

import pytest

from reasoning_lab.data import generate_dataset, load_dataset
from reasoning_lab.tasks import (
    countdown_verdict,
    make_task,
    maze_paths,
    maze_verdict,
    solve,
    sql_result,
    sql_verdict,
    verify,
)


@pytest.mark.parametrize(
    "expression,reason",
    [
        ("(7+3)*2", "correct"),
        ("7+3+2", "target"),
        ("20", "number_mismatch"),
        ("(7+3)*2 = 20", "parse_error"),
        ("__import__('os').system('id')", "illegal_operation"),
        ("2**3", "illegal_operation"),
        ("-2+3+7", "illegal_operation"),
        ("True+3+7", "illegal_operation"),
        ("(7+3)/0", "division_by_zero"),
    ],
)
def test_countdown_protocol(expression, reason):
    payload = {"numbers": [2, 3, 7], "target": 20, "ops": "+-*/"}
    assert countdown_verdict(payload, expression).reason == reason


def test_duplicates_and_fractional_intermediates():
    payload = {"numbers": [3, 3, 8, 8], "target": 24, "ops": "+-*/"}
    assert countdown_verdict(payload, "8/(3-8/3)").correct
    assert not countdown_verdict(payload, "8+8+8").correct
    assert 24 in solve((3, 3, 8, 8), "+-*/")
    assert 24 not in solve((3, 3, 8, 8), "+-*/", integer_only=True)


@pytest.mark.parametrize("kind", ["countdown", "maze", "sql"])
def test_solver_witnesses(kind):
    rng = random.Random(4)
    for _ in range(12):
        task = make_task(kind, rng)
        assert verify(task, task["answer"]).correct
        assert not verify(task, "invalid output").correct


def test_sql_readonly_and_vm_limit():
    for query in [
        "DELETE FROM items",
        "ATTACH DATABASE '/tmp/out' AS other",
        "SELECT load_extension('anything')",
        "SELECT randomblob(1000000000)",
    ]:
        with pytest.raises(sqlite3.Error):
            sql_result(query, 42)


def test_dataset_disjoint_immutable_and_checked(tmp_path):
    directory = tmp_path / "data"
    generate_dataset(directory, "countdown", 42, {"train": 30, "dev": 10, "test": 10, "ood": 10})
    seen = set()
    for split in ["train", "dev", "test", "ood"]:
        rows = load_dataset(directory, split)
        keys = {row["task_id"] for row in rows}
        assert not keys & seen
        seen.update(keys)
    with pytest.raises(FileExistsError):
        generate_dataset(directory, "countdown", 42, {"train": 1})
    rows = load_dataset(directory, "train")
    rows[0]["answer"] = "wrong"
    (directory / "train.jsonl").write_text("\n".join(json.dumps(row) for row in rows))
    with pytest.raises(ValueError, match="checksum"):
        load_dataset(directory, "train")


def test_sql_verdict_multiline_cte_and_float_equivalence():
    payload = {
        "reference": "SELECT AVG(value) FROM items WHERE category = 'a' AND value > -5",
        "fixtures": [11, 22, 33, 44],
    }
    assert sql_verdict(
        payload,
        "SELECT\n  SUM(value) * 1.0 / COUNT(value)\n"
        "FROM items\nWHERE category = 'a' AND value > -5",
    ).correct
    assert sql_verdict(
        payload,
        "WITH sub AS (SELECT value FROM items WHERE category = 'a' AND value > -5) "
        "SELECT AVG(value) FROM sub",
    ).correct
    assert sql_verdict(payload, "SELECTIVE FROM items").reason == "format"
    assert sql_verdict(payload, "DELETE FROM items").reason == "format"


def test_maze_paths_validation_and_early_termination():
    for bad_grid in [[], [""], ["S.", "..."]]:
        with pytest.raises(ValueError, match="grid"):
            maze_paths(bad_grid)
    with pytest.raises(ValueError, match="positive"):
        maze_paths(["S.", ".G"], lengths=(), per_length=1)
    with pytest.raises(ValueError, match="positive"):
        maze_paths(["S.", ".G"], lengths=(2,), per_length=0)
    open_5x5 = ["S....", ".....", ".....", ".....", "....G"]
    found = maze_paths(open_5x5, lengths=(8, 10, 12), per_length=2)
    assert set(found) == {8, 10, 12}
    for length, paths in found.items():
        assert len(paths) == 2
        for path in paths:
            assert len(path) == length
            assert maze_verdict({"grid": open_5x5}, path).correct


def test_dataset_curriculum_and_multi_answer_invariants(tmp_path):
    from reasoning_lab.cli import main as cli_main

    base_dir = tmp_path / "maze-base"
    curr_dir = tmp_path / "maze-curr"
    multi_dir = tmp_path / "maze-multi"
    counts = {"train": 12, "dev": 4, "test": 4, "ood": 4}
    base_manifest = generate_dataset(base_dir, "maze", 7, counts)
    curr_manifest = generate_dataset(
        curr_dir, "maze", 7, counts, extra_train={"size": 3, "count": 3, "every": 4}
    )
    multi_manifest = generate_dataset(
        multi_dir, "maze", 7, counts, multi_answer={"lengths": [6, 8, 10], "per_length": 1}
    )
    for split in ["dev", "test", "ood", "dev-quick"]:
        assert curr_manifest["splits"][split] == base_manifest["splits"][split]
        assert multi_manifest["splits"][split] == base_manifest["splits"][split]
    assert len(load_dataset(curr_dir, "train")) == 15
    multi_train = load_dataset(multi_dir, "train")
    assert len(multi_train) > 12
    assert all(verify(row, row["answer"]).correct for row in multi_train)

    with pytest.raises(ValueError, match="maze"):
        generate_dataset(
            tmp_path / "bad-curr", "countdown", 7, counts, extra_train={"size": 3, "count": 2}
        )
    with pytest.raises(ValueError, match="maze"):
        generate_dataset(
            tmp_path / "bad-multi",
            "countdown",
            7,
            counts,
            multi_answer={"lengths": [6], "per_length": 1},
        )
    with pytest.raises(ValueError, match="every >= 1"):
        generate_dataset(
            tmp_path / "bad-every",
            "maze",
            7,
            counts,
            extra_train={"size": 3, "count": 2, "every": 0},
        )
    with pytest.raises(ValueError, match="specified together"):
        cli_main(
            [
                "data",
                "--task",
                "maze",
                "--output",
                str(tmp_path / "cli-bad"),
                "--extra-maze-size",
                "3",
            ]
        )
