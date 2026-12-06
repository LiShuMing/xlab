"""Experiment 04: DecisionTree overfitting, RandomForest, and HistGradientBoosting."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.tree import DecisionTreeRegressor

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from common.datasets import make_olap_query_dataset  # noqa: E402


def run() -> dict[str, Any]:
    df, latency_ms = make_olap_query_dataset(n_samples=2400, seed=42, missing_rate=0.08)
    X_train, X_test, y_train, y_test = train_test_split(
        df, latency_ms, test_size=0.25, random_state=42
    )

    num_cols = ["scan_rows_m", "join_count", "memory_mb", "cache_hit_ratio", "dop"]
    cat_cols = ["engine", "workload"]

    tree_prep = ColumnTransformer(
        [
            ("num", SimpleImputer(strategy="median"), num_cols),
            ("cat", OneHotEncoder(sparse_output=False, handle_unknown="ignore"), cat_cols),
        ]
    )

    # 1. Single deep decision tree overfits (train R2 ~ 1.0, test R2 much lower)
    deep_tree = Pipeline(
        [
            ("prep", tree_prep),
            ("tree", DecisionTreeRegressor(max_depth=None, random_state=42)),
        ]
    ).fit(X_train, y_train)
    tree_train_r2 = float(r2_score(y_train, deep_tree.predict(X_train)))
    tree_test_r2 = float(r2_score(y_test, deep_tree.predict(X_test)))

    # 2. RandomForest reduces variance via bagging
    rf = Pipeline(
        [
            ("prep", tree_prep),
            (
                "rf",
                RandomForestRegressor(
                    n_estimators=120,
                    min_samples_leaf=3,
                    random_state=42,
                    n_jobs=1,
                ),
            ),
        ]
    ).fit(X_train, y_train)
    rf_test_r2 = float(r2_score(y_test, rf.predict(X_test)))
    rf_mae = float(mean_absolute_error(y_test, rf.predict(X_test)))

    # 3. HistGradientBoosting: native NaN + native pandas categorical + monotonic constraints
    # Feature order: [scan_rows_m (+1), join_count (+1), memory_mb (0), cache_hit_ratio (-1),
    #                 dop (-1), engine (0), workload (0)]
    hgb = HistGradientBoostingRegressor(
        max_iter=200,
        learning_rate=0.06,
        max_leaf_nodes=31,
        categorical_features="from_dtype",
        monotonic_cst=[1, 1, 0, -1, -1, 0, 0],
        early_stopping=True,
        random_state=42,
    ).fit(X_train, y_train)

    t0 = time.perf_counter()
    hgb_pred = hgb.predict(X_test)
    infer_ms_total = (time.perf_counter() - t0) * 1000.0
    infer_us_per_row = (infer_ms_total * 1000.0) / len(X_test)

    hgb_test_r2 = float(r2_score(y_test, hgb_pred))
    hgb_mae = float(mean_absolute_error(y_test, hgb_pred))

    # Verify monotonic constraint empirically: increasing scan_rows_m never decreases prediction
    probe = pd.DataFrame(
        {
            "scan_rows_m": np.linspace(0.5, 25.0, 40),
            "join_count": np.full(40, 2.0),
            "memory_mb": np.full(40, np.nan),  # verify native NaN handling at inference too
            "cache_hit_ratio": np.full(40, 0.65),
            "dop": np.full(40, 4.0),
            "engine": pd.Categorical(["vectorized"] * 40, categories=df["engine"].cat.categories),
            "workload": pd.Categorical(["adhoc"] * 40, categories=df["workload"].cat.categories),
        }
    )
    probe_preds = hgb.predict(probe)
    monotonic_respected = bool(np.all(np.diff(probe_preds) >= -1e-9))

    checks = {
        "deep_tree_memorizes_train_and_overfits": (
            tree_train_r2 > 0.999 and (tree_train_r2 - tree_test_r2) > 0.05
        ),
        "random_forest_beats_single_tree": rf_test_r2 > tree_test_r2 + 0.03,
        "hist_gb_achieves_high_tabular_r2": hgb_test_r2 > 0.95,
        "hist_gb_outperforms_random_forest_mae": hgb_mae < rf_mae,
        "hist_gb_strictly_honors_monotonic_cst_with_nans": monotonic_respected,
    }

    return {
        "passed": all(checks.values()),
        "metrics": {
            "deep_tree_train_r2": round(tree_train_r2, 4),
            "deep_tree_test_r2": round(tree_test_r2, 4),
            "random_forest_test_r2": round(rf_test_r2, 4),
            "random_forest_test_mae_ms": round(rf_mae, 2),
            "hist_gb_test_r2": round(hgb_test_r2, 4),
            "hist_gb_test_mae_ms": round(hgb_mae, 2),
            "hist_gb_infer_us_per_query": round(infer_us_per_row, 2),
            "monotonic_probe_min_delta": round(float(np.min(np.diff(probe_preds))), 6),
        },
        "checks": checks,
        "takeaway": (
            "HistGradientBoosting handles native NaNs + categoricals, "
            f"reaches R2={hgb_test_r2:.3f} "
            f"(MAE={hgb_mae:.1f} ms vs RF {rf_mae:.1f} ms) at ~{infer_us_per_row:.1f} us/row, "
            "and strictly obeys domain monotonic constraints."
        ),
    }


if __name__ == "__main__":
    print(run())
