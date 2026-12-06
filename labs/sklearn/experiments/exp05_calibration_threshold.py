"""Experiment 05: Imbalanced alerting, probability calibration, and cost-sensitive thresholds."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.datasets import make_classification
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    make_scorer,
)
from sklearn.model_selection import TunedThresholdClassifierCV, train_test_split
from sklearn.naive_bayes import GaussianNB


def _business_utility(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    """Negative expected cost per event: missed incident (FN) costs 20, false alarm (FP) costs 1."""
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    total_cost = 20.0 * fn + 1.0 * fp
    return -float(total_cost / max(len(y_true), 1))


def _expected_calibration_error(y_true: np.ndarray, prob: np.ndarray, n_bins: int = 10) -> float:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    for lo, hi in zip(bins[:-1], bins[1:], strict=True):
        mask = (prob >= lo) & (prob < hi if hi < 1.0 else prob <= hi)
        if np.any(mask):
            ece += (np.sum(mask) / n) * abs(float(y_true[mask].mean()) - float(prob[mask].mean()))
    return float(ece)


def run() -> dict[str, Any]:
    # Imbalanced incident dataset (~3.5% positive incidents)
    X, y = make_classification(
        n_samples=6000,
        n_features=20,
        n_informative=6,
        n_redundant=8,
        weights=[0.965, 0.035],
        flip_y=0.005,
        class_sep=1.2,
        random_state=42,
    )

    X_train_full, X_test, y_train_full, y_test = train_test_split(
        X, y, test_size=0.30, stratify=y, random_state=42
    )
    X_train, X_cal, y_train, y_cal = train_test_split(
        X_train_full, y_train_full, test_size=0.30, stratify=y_train_full, random_state=42
    )

    # 1. Accuracy paradox: a dummy "always 0" model has ~96.5% accuracy yet 0 incident recall
    dummy_preds = np.zeros_like(y_test)
    dummy_acc = float(accuracy_score(y_test, dummy_preds))
    dummy_cost = -_business_utility(y_test, dummy_preds)

    # 2. GaussianNB ranks well but outputs notoriously overconfident (poorly calibrated) probs
    raw_clf = GaussianNB().fit(X_train, y_train)
    raw_prob = raw_clf.predict_proba(X_test)[:, 1]
    raw_brier = float(brier_score_loss(y_test, raw_prob))
    raw_ece = _expected_calibration_error(y_test, raw_prob)
    raw_pr_auc = float(average_precision_score(y_test, raw_prob))

    # 3. Calibrate with FrozenEstimator (sklearn 1.6+ replacement for cv="prefit")
    cal_clf = CalibratedClassifierCV(FrozenEstimator(raw_clf), method="sigmoid")
    cal_clf.fit(X_cal, y_cal)
    cal_prob = cal_clf.predict_proba(X_test)[:, 1]
    cal_brier = float(brier_score_loss(y_test, cal_prob))
    cal_ece = _expected_calibration_error(y_test, cal_prob)

    # 4. Default threshold (0.5) vs cost-tuned threshold via TunedThresholdClassifierCV
    default_cost = -_business_utility(y_test, (cal_prob >= 0.5).astype(int))

    cost_scorer = make_scorer(_business_utility, greater_is_better=True)
    tuned = TunedThresholdClassifierCV(
        estimator=CalibratedClassifierCV(GaussianNB(), method="sigmoid", cv=5),
        scoring=cost_scorer,
        cv=5,
        thresholds=100,
        random_state=42,
    ).fit(X_train_full, y_train_full)
    tuned_preds = tuned.predict(X_test)
    tuned_cost = -_business_utility(y_test, tuned_preds)
    best_threshold = float(tuned.best_threshold_)

    checks = {
        "dummy_accuracy_exceeds_0.95_despite_zero_recall": dummy_acc > 0.95,
        "classifier_has_strong_pr_auc": raw_pr_auc > 0.50,
        "calibration_reduces_brier_score": cal_brier < raw_brier * 0.85,
        "calibration_reduces_ece": cal_ece < raw_ece * 0.60,
        "tuned_threshold_moves_below_default_0.5": best_threshold < 0.25,
        "cost_tuned_threshold_beats_default_0.5_and_dummy": (
            tuned_cost < default_cost * 0.85 and tuned_cost < dummy_cost * 0.50
        ),
    }

    return {
        "passed": all(checks.values()),
        "metrics": {
            "positive_rate": round(float(y.mean()), 4),
            "dummy_always_zero_accuracy": round(dummy_acc, 4),
            "raw_pr_auc": round(raw_pr_auc, 4),
            "raw_brier_score": round(raw_brier, 4),
            "calibrated_brier_score": round(cal_brier, 4),
            "raw_ece": round(raw_ece, 4),
            "calibrated_ece": round(cal_ece, 4),
            "dummy_cost_per_event": round(dummy_cost, 4),
            "default_0.5_cost_per_event": round(default_cost, 4),
            "tuned_threshold": round(best_threshold, 4),
            "tuned_cost_per_event": round(tuned_cost, 4),
        },
        "checks": checks,
        "takeaway": (
            f"CalibratedClassifierCV drops Brier from {raw_brier:.3f} to {cal_brier:.3f}; "
            f"lowering the threshold from 0.50 to {best_threshold:.3f} via "
            f"TunedThresholdClassifierCV cuts asymmetric incident cost from "
            f"{default_cost:.3f} to {tuned_cost:.3f} per event."
        ),
    }


if __name__ == "__main__":
    print(run())
