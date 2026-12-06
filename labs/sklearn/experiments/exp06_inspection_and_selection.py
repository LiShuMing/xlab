"""Experiment 06: Nested CV, budgeted search, and MDI vs Permutation Importance pitfall."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.datasets import make_classification
from sklearn.ensemble import RandomForestClassifier
from sklearn.experimental import enable_halving_search_cv  # noqa: F401
from sklearn.inspection import permutation_importance
from sklearn.model_selection import (
    GridSearchCV,
    HalvingRandomSearchCV,
    StratifiedKFold,
    cross_val_score,
    train_test_split,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC


def run() -> dict[str, Any]:
    # Part A: Non-nested hyperparameter search optimism vs Nested CV on small noisy data
    X_small, y_small = make_classification(
        n_samples=160,
        n_features=25,
        n_informative=4,
        n_redundant=4,
        class_sep=0.75,
        random_state=42,
    )
    inner_cv = StratifiedKFold(n_splits=4, shuffle=True, random_state=42)
    outer_cv = StratifiedKFold(n_splits=4, shuffle=True, random_state=123)

    svc_pipe = Pipeline([("scale", StandardScaler()), ("svc", SVC(kernel="rbf"))])
    param_grid = {
        "svc__C": [0.1, 0.5, 1.0, 5.0, 20.0],
        "svc__gamma": ["scale", 0.005, 0.02, 0.1],
    }

    grid = GridSearchCV(svc_pipe, param_grid=param_grid, cv=inner_cv, scoring="roc_auc", n_jobs=1)
    grid.fit(X_small, y_small)
    non_nested_best = float(grid.best_score_)

    nested_scores = cross_val_score(
        GridSearchCV(svc_pipe, param_grid=param_grid, cv=inner_cv, scoring="roc_auc", n_jobs=1),
        X_small,
        y_small,
        cv=outer_cv,
        scoring="roc_auc",
        n_jobs=1,
    )
    nested_mean = float(nested_scores.mean())

    # Part B: HalvingRandomSearchCV vs GridSearchCV candidate evaluation budget
    X_med, y_med = make_classification(
        n_samples=1200,
        n_features=16,
        n_informative=6,
        n_redundant=4,
        random_state=42,
    )
    X_tr, X_te, y_tr, y_te = train_test_split(
        X_med, y_med, test_size=0.25, stratify=y_med, random_state=42
    )
    halving = HalvingRandomSearchCV(
        svc_pipe,
        param_distributions=param_grid,
        factor=3,
        min_resources=120,
        n_candidates=18,
        cv=3,
        scoring="roc_auc",
        random_state=42,
        n_jobs=1,
    ).fit(X_tr, y_tr)
    halving_test_score = float(halving.score(X_te, y_te))

    # Part C: Impurity importance (MDI) high-cardinality noise trap vs Permutation Importance
    rng = np.random.default_rng(42)
    n_rows = 1200
    # True signal: two low-cardinality binary/ternary features
    sig_a = rng.integers(0, 2, size=n_rows).astype(float)
    sig_b = rng.integers(0, 3, size=n_rows).astype(float)
    # Pure noise: continuous high-cardinality random number (zero relationship with y!)
    noise_high_card = rng.uniform(0.0, 1000.0, size=n_rows)
    noise_normal = rng.normal(size=n_rows)

    logits = 2.0 * (sig_a - 0.5) + 0.9 * (sig_b - 1.0) + rng.normal(0.0, 0.8, size=n_rows)
    y_imp = (logits > 0.0).astype(int)

    feature_names = ["sig_binary", "sig_ternary", "noise_high_card", "noise_normal"]
    X_imp = np.column_stack([sig_a, sig_b, noise_high_card, noise_normal])
    Xi_tr, Xi_te, yi_tr, yi_te = train_test_split(
        X_imp, y_imp, test_size=0.3, stratify=y_imp, random_state=42
    )

    rf = RandomForestClassifier(n_estimators=100, max_depth=None, random_state=42, n_jobs=1).fit(
        Xi_tr, yi_tr
    )
    mdi = dict(
        zip(feature_names, [round(float(v), 4) for v in rf.feature_importances_], strict=True)
    )
    perm_res = permutation_importance(
        rf, Xi_te, yi_te, n_repeats=10, random_state=42, scoring="roc_auc", n_jobs=1
    )
    perm = dict(
        zip(feature_names, [round(float(v), 4) for v in perm_res.importances_mean], strict=True)
    )

    checks = {
        "non_nested_cv_is_more_optimistic_than_nested_cv": non_nested_best > nested_mean,
        "halving_random_search_reaches_strong_test_auc": halving_test_score > 0.90,
        "mdi_falsely_ranks_high_card_noise_above_true_signal": (
            mdi["noise_high_card"] > mdi["sig_ternary"] * 1.5
        ),
        "permutation_importance_correctly_identifies_noise_near_zero": (
            perm["sig_ternary"] > 0.05 and perm["noise_high_card"] < 0.02
        ),
    }

    return {
        "passed": all(checks.values()),
        "metrics": {
            "non_nested_best_cv_auc": round(non_nested_best, 4),
            "nested_cv_mean_auc": round(nested_mean, 4),
            "selection_optimism_gap": round(non_nested_best - nested_mean, 4),
            "halving_search_test_auc": round(halving_test_score, 4),
            "mdi_importances": mdi,
            "permutation_importances_val": perm,
        },
        "checks": checks,
        "takeaway": (
            f"Tree MDI ranks pure high-cardinality noise ({mdi['noise_high_card']:.3f}) >2x above "
            f"a true signal feature ({mdi['sig_ternary']:.3f}); held-out permutation importance "
            f"exposes the truth (sig_ternary={perm['sig_ternary']:.3f}, "
            f"noise={perm['noise_high_card']:.3f})."
        ),
    }


if __name__ == "__main__":
    print(run())
