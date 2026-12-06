"""Experiment 02: Splitting semantics — KFold vs GroupKFold vs TimeSeriesSplit."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import (
    GroupKFold,
    KFold,
    StratifiedKFold,
    TimeSeriesSplit,
    cross_val_score,
)

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from common.datasets import make_grouped_tenant_dataset, make_temporal_drift_dataset  # noqa: E402


def run() -> dict[str, Any]:
    # Part A: Tenant/entity grouping leakage (same tenant appears in train & val under IID split)
    X_grp, y_grp, groups = make_grouped_tenant_dataset(n_tenants=30, rows_per_tenant=25, seed=42)
    clf = RandomForestClassifier(n_estimators=120, max_depth=8, random_state=42, n_jobs=1)

    iid_cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    grp_cv = GroupKFold(n_splits=5)

    iid_roc = float(cross_val_score(clf, X_grp, y_grp, cv=iid_cv, scoring="roc_auc").mean())
    grp_roc = float(
        cross_val_score(clf, X_grp, y_grp, cv=grp_cv, groups=groups, scoring="roc_auc").mean()
    )

    # Part B: Temporal drift (random KFold peeks into future regimes; TimeSeriesSplit does not)
    X_ts, y_ts = make_temporal_drift_dataset(n_steps=600, seed=42)
    reg = Ridge(alpha=1.0)

    random_cv = KFold(n_splits=5, shuffle=True, random_state=42)
    ts_cv = TimeSeriesSplit(n_splits=5)

    random_mae = float(
        -cross_val_score(reg, X_ts, y_ts, cv=random_cv, scoring="neg_mean_absolute_error").mean()
    )
    ts_mae = float(
        -cross_val_score(reg, X_ts, y_ts, cv=ts_cv, scoring="neg_mean_absolute_error").mean()
    )

    # True forward holdout (train on first 80% time, evaluate on final 20% future)
    split_idx = int(len(X_ts) * 0.8)
    reg.fit(X_ts[:split_idx], y_ts[:split_idx])
    future_mae = float(mean_absolute_error(y_ts[split_idx:], reg.predict(X_ts[split_idx:])))

    checks = {
        "group_leakage_inflates_iid_roc_auc": (iid_roc - grp_roc) > 0.15,
        "group_kfold_reveals_lower_unseen_tenant_score": grp_roc < iid_roc,
        "random_kfold_underestimates_future_drift_mae": random_mae < future_mae * 0.75,
        "timeseries_split_closer_to_true_future_mae": abs(ts_mae - future_mae)
        < abs(random_mae - future_mae),
    }

    return {
        "passed": all(checks.values()),
        "metrics": {
            "grouped_iid_kfold_roc_auc": round(iid_roc, 4),
            "grouped_group_kfold_roc_auc": round(grp_roc, 4),
            "group_leakage_gap_roc_auc": round(iid_roc - grp_roc, 4),
            "temporal_random_kfold_mae": round(random_mae, 4),
            "temporal_timeseries_split_mae": round(ts_mae, 4),
            "temporal_true_future_holdout_mae": round(future_mae, 4),
        },
        "checks": checks,
        "takeaway": (
            f"Random IID splitting overstates unseen-tenant ROC-AUC by {iid_roc - grp_roc:+.3f} "
            f"and understates future drift MAE ({random_mae:.2f} vs real future {future_mae:.2f}). "
            "Match your splitter to deployment identity (Group) and causality (Time)."
        ),
    }


if __name__ == "__main__":
    print(run())
