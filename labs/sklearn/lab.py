#!/usr/bin/env python3
"""Unified runner for labs/sklearn reproducible experiments."""

from __future__ import annotations

import argparse
import importlib
import json
import os
import platform
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LAB_ROOT = Path(__file__).resolve().parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))


@dataclass(frozen=True)
class ExperimentSpec:
    exp_id: str
    slug: str
    stage: str
    title: str
    module: str
    focus: str


EXPERIMENTS: tuple[ExperimentSpec, ...] = (
    ExperimentSpec(
        exp_id="01",
        slug="estimator_pipeline",
        stage="Stage 1: Foundations",
        title="Estimator 契约、Pipeline 与数据泄漏定量对照",
        module="experiments.exp01_estimator_pipeline",
        focus="数据泄漏 vs Pipeline 折内拟合、ColumnTransformer、自定义 Estimator 契约检查",
    ),
    ExperimentSpec(
        exp_id="02",
        slug="cv_and_splitting",
        stage="Stage 1: Foundations",
        title="交叉验证与切分语义（IID / Group / TimeSeries）",
        module="experiments.exp02_cv_and_splitting",
        focus="同租户/模板泄漏与时间漂移下 KFold、GroupKFold、TimeSeriesSplit 的误差差异",
    ),
    ExperimentSpec(
        exp_id="03",
        slug="linear_regularization",
        stage="Stage 2: Core Models",
        title="正则化线性模型、共线性、稀疏性与闭式解对拍",
        module="experiments.exp03_linear_regularization",
        focus="OLS/Ridge/Lasso/ElasticNet 行为对比，手写 Ridge 闭式解与 sklearn 数值对拍",
    ),
    ExperimentSpec(
        exp_id="04",
        slug="trees_and_hgb",
        stage="Stage 2: Core Models",
        title="树模型、Bagging 与 Histogram Gradient Boosting",
        module="experiments.exp04_trees_and_hgb",
        focus="OLAP 慢查询预测：深度过拟合、RandomForest、HistGB 原生缺失/类别与单调约束",
    ),
    ExperimentSpec(
        exp_id="05",
        slug="calibration_threshold",
        stage="Stage 3: Decision Quality",
        title="不平衡告警、概率校准与代价敏感阈值决策",
        module="experiments.exp05_calibration_threshold",
        focus="PR-AUC/Brier、CalibratedClassifierCV、TunedThresholdClassifierCV 非对称代价优化",
    ),
    ExperimentSpec(
        exp_id="06",
        slug="inspection_and_selection",
        stage="Stage 3: Decision Quality",
        title="嵌套交叉验证、预算搜索与特征重要性陷阱",
        module="experiments.exp06_inspection_and_selection",
        focus="Nested CV 防选模过拟合、Halving/Random 搜索效率、MDI 高基数偏置 vs Permutation",
    ),
    ExperimentSpec(
        exp_id="07",
        slug="unsupervised_anomaly",
        stage="Stage 4: Unsupervised & LLM Hybrid",
        title="降维、聚类（KMeans vs HDBSCAN）与无监督异常检测",
        module="experiments.exp07_unsupervised_anomaly",
        focus="PCA 方差压缩、非球状/带噪簇对比、IsolationForest 无标签系统异常检出",
    ),
    ExperimentSpec(
        exp_id="08",
        slug="llm_hybrid_router",
        stage="Stage 4: Unsupervised & LLM Hybrid",
        title="LLM 时代实战：语义特征路由、置信度兜底与 Badcase 聚类",
        module="experiments.exp08_llm_hybrid_router",
        focus="TF-IDF+SVD/Embedding 轻量级大小模型路由器、成本/准确率权衡、P99 延迟与误判聚类",
    ),
)

EXP_BY_KEY: dict[str, ExperimentSpec] = {}
for _spec in EXPERIMENTS:
    EXP_BY_KEY[_spec.exp_id] = _spec
    EXP_BY_KEY[_spec.slug] = _spec
    EXP_BY_KEY[f"{_spec.exp_id}_{_spec.slug}"] = _spec


def collect_environment() -> dict[str, Any]:
    packages: dict[str, str | None] = {}
    import_paths: dict[str, str | None] = {}
    for pkg in ("sklearn", "numpy", "pandas", "scipy", "matplotlib", "joblib", "pytest"):
        try:
            mod = importlib.import_module(pkg)
            packages[pkg] = getattr(mod, "__version__", "unknown")
            import_paths[pkg] = getattr(mod, "__file__", None)
        except ImportError:
            packages[pkg] = None
            import_paths[pkg] = None

    return {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "cpu_count": os.cpu_count(),
        "threads_env": {
            "OMP_NUM_THREADS": os.environ.get("OMP_NUM_THREADS"),
            "OPENBLAS_NUM_THREADS": os.environ.get("OPENBLAS_NUM_THREADS"),
            "MKL_NUM_THREADS": os.environ.get("MKL_NUM_THREADS"),
        },
        "packages": packages,
        "import_paths": import_paths,
    }


def cmd_doctor() -> int:
    env = collect_environment()
    print("=== labs/sklearn doctor ===")
    print(f"Python     : {env['python_version']} ({env['python_executable']})")
    print(f"Platform   : {env['platform']} (cpus={env['cpu_count']})")
    print("Packages   :")
    missing = []
    for pkg, ver in env["packages"].items():
        status = ver if ver is not None else "MISSING"
        print(f"  - {pkg:<12}: {status}")
        if ver is None and pkg != "pytest":
            missing.append(pkg)

    if env["packages"].get("sklearn"):
        import sklearn

        print(f"sklearn path: {sklearn.__file__}")

    if missing:
        print(f"\n[FAIL] Missing required packages: {', '.join(missing)}")
        print("Run `./setup.sh` to install dependencies into labs/sklearn/.venv.")
        return 1

    print("\n[OK] Environment is ready.")
    return 0


def cmd_list() -> int:
    print("=== labs/sklearn experiments ===")
    current_stage = None
    for spec in EXPERIMENTS:
        if spec.stage != current_stage:
            current_stage = spec.stage
            print(f"\n[{current_stage}]")
        print(f"  {spec.exp_id}  {spec.slug:<26} {spec.title}")
        print(f"      -> {spec.focus}")
    return 0


def _resolve_targets(targets: list[str]) -> list[ExperimentSpec]:
    if not targets or targets == ["all"]:
        return list(EXPERIMENTS)
    resolved: list[ExperimentSpec] = []
    seen: set[str] = set()
    for token in targets:
        key = token.strip()
        if key == "all":
            return list(EXPERIMENTS)
        if key not in EXP_BY_KEY:
            valid = ", ".join(s.exp_id for s in EXPERIMENTS)
            raise SystemExit(f"Unknown experiment '{token}'. Valid IDs: {valid}, all")
        spec = EXP_BY_KEY[key]
        if spec.exp_id not in seen:
            resolved.append(spec)
            seen.add(spec.exp_id)
    return resolved


def cmd_run(targets: list[str], save_results: bool) -> int:
    specs = _resolve_targets(targets)
    run_dir: Path | None = None
    if save_results:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        run_dir = LAB_ROOT / "results" / stamp
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "environment.json").write_text(
            json.dumps(collect_environment(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    summary: list[dict[str, Any]] = []
    all_passed = True

    for spec in specs:
        print(f"\n{'=' * 72}")
        print(f"[{spec.exp_id}] {spec.title}")
        print(f"{'=' * 72}")
        t0 = time.perf_counter()
        module = importlib.import_module(spec.module)
        result: dict[str, Any] = module.run()
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        passed = bool(result.get("passed", False))
        checks = result.get("checks", {})
        metrics = result.get("metrics", {})
        takeaway = result.get("takeaway", "")

        for k, v in metrics.items():
            print(f"  metric  {k:<38}: {v}")
        for name, ok in checks.items():
            mark = "PASS" if ok else "FAIL"
            print(f"  check   [{mark}] {name}")
        if takeaway:
            print(f"  note    {takeaway}")
        print(f"  status  {'PASSED' if passed else 'FAILED'} ({elapsed_ms:.1f} ms)")

        record = {
            "exp_id": spec.exp_id,
            "slug": spec.slug,
            "title": spec.title,
            "passed": passed,
            "elapsed_ms": elapsed_ms,
            "metrics": metrics,
            "checks": checks,
            "takeaway": takeaway,
        }
        summary.append(record)

        if run_dir is not None:
            out_file = run_dir / f"{spec.exp_id}_{spec.slug}.json"
            out_file.write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

        if not passed:
            all_passed = False
            break

    if run_dir is not None:
        (run_dir / "summary.json").write_text(
            json.dumps(
                {"all_passed": all_passed, "experiments": summary},
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"\nResults saved to: {run_dir.relative_to(LAB_ROOT)}")

    print(f"\nSummary: {sum(r['passed'] for r in summary)}/{len(summary)} passed.")
    return 0 if all_passed else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lab.py",
        description="labs/sklearn: reproducible scikit-learn learning & experiment runner",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="Check Python interpreter and ML dependencies")
    sub.add_parser("list", help="List all experiments in learning order")

    run_p = sub.add_parser("run", help="Run one, several, or all experiments")
    run_p.add_argument(
        "targets",
        nargs="+",
        help="Experiment IDs (e.g. 01 04), slugs, or 'all'",
    )
    run_p.add_argument(
        "--no-save",
        action="store_true",
        help="Do not write JSON artifacts under results/",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "doctor":
        return cmd_doctor()
    if args.command == "list":
        return cmd_list()
    if args.command == "run":
        return cmd_run(args.targets, save_results=not args.no_save)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
