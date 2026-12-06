"""Experiment 01: Estimator contract, Pipeline, ColumnTransformer, and Data Leakage."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from sklearn.base import BaseEstimator, OneToOneFeatureMixin, TransformerMixin, clone
from sklearn.compose import ColumnTransformer
from sklearn.feature_selection import SelectKBest, f_classif
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.model_selection import KFold, StratifiedKFold, cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler, TargetEncoder
from sklearn.utils.validation import check_is_fitted, validate_data

LAB_ROOT = Path(__file__).resolve().parent.parent
if str(LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(LAB_ROOT))

from common.datasets import make_olap_query_dataset  # noqa: E402


class QuantileClipper(OneToOneFeatureMixin, TransformerMixin, BaseEstimator):
    """Minimal custom transformer adhering strictly to scikit-learn's estimator contract.

    Inheriting OneToOneFeatureMixin provides get_feature_names_out() and enables
    set_output(transform="pandas") inside Pipeline and ColumnTransformer.
    """

    def __init__(self, lower_q: float = 0.01, upper_q: float = 0.99) -> None:
        self.lower_q = lower_q
        self.upper_q = upper_q

    def fit(self, X: Any, y: Any = None) -> QuantileClipper:
        X_arr = validate_data(self, X, dtype=np.float64, ensure_all_finite="allow-nan")
        self.lower_bounds_ = np.nanquantile(X_arr, self.lower_q, axis=0)
        self.upper_bounds_ = np.nanquantile(X_arr, self.upper_q, axis=0)
        return self

    def transform(self, X: Any) -> np.ndarray:
        check_is_fitted(self, ["lower_bounds_", "upper_bounds_"])
        X_arr = validate_data(self, X, reset=False, dtype=np.float64, ensure_all_finite="allow-nan")
        return np.clip(X_arr, self.lower_bounds_, self.upper_bounds_)


def run() -> dict[str, Any]:
    # Part A: Data leakage proof on PURE RANDOM NOISE (true signal = 0, true accuracy = 0.50)
    rng = np.random.default_rng(42)
    n_samples, n_features = 200, 1500
    X_noise = rng.normal(size=(n_samples, n_features))
    y_noise = rng.integers(0, 2, size=n_samples)
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

    # WRONG: feature selection outside CV leaks test fold labels into feature ranking
    X_leaked = SelectKBest(f_classif, k=20).fit_transform(X_noise, y_noise)
    leaky_acc = float(
        cross_val_score(LogisticRegression(max_iter=500), X_leaked, y_noise, cv=cv).mean()
    )

    # RIGHT: feature selection inside Pipeline fits strictly on each training fold
    clean_pipe = Pipeline(
        [
            ("select", SelectKBest(f_classif, k=20)),
            ("scale", StandardScaler()),
            ("clf", LogisticRegression(max_iter=500)),
        ]
    )
    clean_acc = float(cross_val_score(clean_pipe, X_noise, y_noise, cv=cv).mean())

    # Part B: ColumnTransformer + custom Estimator + set_output(transform="pandas")
    df, latency_ms = make_olap_query_dataset(n_samples=600, seed=42)
    num_cols = ["scan_rows_m", "join_count", "memory_mb", "cache_hit_ratio", "dop"]
    low_card_cols = ["engine"]
    target_enc_cols = ["workload"]

    num_pipe = Pipeline(
        [
            ("clip", QuantileClipper(lower_q=0.01, upper_q=0.99)),
            ("impute", SimpleImputer(strategy="median")),
            ("scale", StandardScaler()),
        ]
    )
    preprocessor = ColumnTransformer(
        transformers=[
            ("num", num_pipe, num_cols),
            ("ohe", OneHotEncoder(sparse_output=False, handle_unknown="ignore"), low_card_cols),
            (
                "te",
                TargetEncoder(
                    target_type="continuous",
                    cv=KFold(n_splits=5, shuffle=True, random_state=42),
                ),
                target_enc_cols,
            ),
        ]
    ).set_output(transform="pandas")

    transformed = preprocessor.fit_transform(df, latency_ms)
    full_pipe = Pipeline([("prep", preprocessor), ("model", Ridge(alpha=1.0))])
    pipe_r2 = float(cross_val_score(full_pipe, df, latency_ms, cv=5, scoring="r2").mean())

    # Verify estimator contract on QuantileClipper: get_params, clone, unfitted state
    clipper = QuantileClipper(lower_q=0.05, upper_q=0.95)
    cloned = clone(clipper)
    contract_ok = (
        cloned is not clipper
        and cloned.get_params() == {"lower_q": 0.05, "upper_q": 0.95}
        and not hasattr(cloned, "lower_bounds_")
    )
    pandas_output_ok = isinstance(transformed, pd.DataFrame) and len(transformed.columns) > 0

    checks = {
        "leaky_pipeline_inflates_noise_above_0.75": leaky_acc > 0.75,
        "clean_pipeline_stays_near_chance_0.50": 0.38 <= clean_acc <= 0.62,
        "leakage_gap_exceeds_0.25": (leaky_acc - clean_acc) > 0.25,
        "custom_estimator_contract_valid": contract_ok,
        "set_output_preserves_pandas_dataframe": pandas_output_ok,
        "olap_column_transformer_pipeline_learns_signal": pipe_r2 > 0.55,
    }
    return {
        "passed": all(checks.values()),
        "metrics": {
            "pure_noise_leaky_cv_acc": round(leaky_acc, 4),
            "pure_noise_clean_pipeline_cv_acc": round(clean_acc, 4),
            "leakage_optimism_gap": round(leaky_acc - clean_acc, 4),
            "transformed_feature_count": int(transformed.shape[1]),
            "olap_pipeline_cv_r2": round(pipe_r2, 4),
        },
        "checks": checks,
        "takeaway": (
            "On pure random labels, pre-CV feature selection creates an illusory "
            f"{leaky_acc:.2%} accuracy while an inside-Pipeline selector honestly yields "
            f"{clean_acc:.2%}. Always place every data-dependent transform inside Pipeline."
        ),
    }


if __name__ == "__main__":
    print(run())
