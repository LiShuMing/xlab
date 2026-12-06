"""Regression tests verifying every mechanism experiment in labs/sklearn."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path

import pytest

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

import lab  # noqa: E402


@pytest.mark.parametrize("spec", lab.EXPERIMENTS, ids=lambda s: f"{s.exp_id}_{s.slug}")
def test_experiment_passes_all_checks(spec: lab.ExperimentSpec) -> None:
    module = importlib.import_module(spec.module)
    result = module.run()
    assert isinstance(result, dict)
    assert result["checks"], f"{spec.exp_id} returned empty checks"
    failed = [name for name, ok in result["checks"].items() if not ok]
    assert not failed, f"{spec.exp_id} failed checks: {failed}; metrics={result.get('metrics')}"
    assert result["passed"] is True


def test_doctor_and_list_cli() -> None:
    assert lab.cmd_doctor() == 0
    assert lab.cmd_list() == 0
