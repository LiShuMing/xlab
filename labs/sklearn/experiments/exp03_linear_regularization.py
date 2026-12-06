"""Experiment 03: Regularized linear models, collinearity, sparsity, and closed-form check."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.linear_model import ElasticNet, Lasso, LinearRegression, Ridge
from sklearn.metrics import root_mean_squared_error
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def _manual_ridge_closed_form(
    X: np.ndarray,
    y: np.ndarray,
    alpha: float,
) -> tuple[np.ndarray, float]:
    """Closed-form Ridge regression via centered normal equations:
    w = (X_c^T X_c + alpha * I)^(-1) X_c^T y_c,  b = y_mean - X_mean @ w.
    """
    x_mean = X.mean(axis=0)
    y_mean = float(y.mean())
    Xc = X - x_mean
    yc = y - y_mean
    gram = Xc.T @ Xc + alpha * np.eye(X.shape[1])
    coef = np.linalg.solve(gram, Xc.T @ yc)
    intercept = float(y_mean - x_mean @ coef)
    return coef, intercept


def run() -> dict[str, Any]:
    rng = np.random.default_rng(42)
    n_samples = 400

    # Construct 3 latent factors -> 6 highly collinear features + 24 pure noise features
    z = rng.normal(size=(n_samples, 3))
    collinear_pair = z + rng.normal(scale=1e-3, size=(n_samples, 3))
    noise_cols = rng.normal(size=(n_samples, 24))
    X = np.hstack([z, collinear_pair, noise_cols])

    # True signal depends only on first 3 latent features
    y = 3.5 * z[:, 0] - 2.2 * z[:, 1] + 1.8 * z[:, 2] + rng.normal(scale=0.6, size=n_samples)

    X_train, X_test, y_train, y_test = train_test_split(X, y, test_size=0.3, random_state=42)

    ols = LinearRegression().fit(X_train, y_train)
    ridge = Ridge(alpha=10.0, solver="cholesky").fit(X_train, y_train)
    lasso = Lasso(alpha=0.15, max_iter=5000).fit(X_train, y_train)
    enet = ElasticNet(alpha=0.15, l1_ratio=0.5, max_iter=5000).fit(X_train, y_train)

    ols_rmse = float(root_mean_squared_error(y_test, ols.predict(X_test)))
    ridge_rmse = float(root_mean_squared_error(y_test, ridge.predict(X_test)))
    lasso_rmse = float(root_mean_squared_error(y_test, lasso.predict(X_test)))
    enet_rmse = float(root_mean_squared_error(y_test, enet.predict(X_test)))

    ols_l2 = float(np.linalg.norm(ols.coef_))
    ridge_l2 = float(np.linalg.norm(ridge.coef_))
    lasso_nonzero = int(np.sum(np.abs(lasso.coef_) > 1e-6))

    # Numerical cross-check: manual closed-form Ridge vs sklearn.linear_model.Ridge
    manual_coef, manual_intercept = _manual_ridge_closed_form(X_train, y_train, alpha=10.0)
    coef_max_diff = float(np.max(np.abs(manual_coef - ridge.coef_)))
    intercept_diff = float(abs(manual_intercept - float(ridge.intercept_)))

    # Scale sensitivity check: rescaling latent factor 0 (both col 0 and its collinear twin col 3)
    # by 1e-3 (e.g. changing units from mm to m) causes unscaled L2 penalty to crush its weight.
    X_bad_scale = X.copy()
    X_bad_scale[:, [0, 3]] *= 1e-3
    X_bs_tr, X_bs_te, y_bs_tr, y_bs_te = train_test_split(
        X_bad_scale, y, test_size=0.3, random_state=42
    )
    unscaled_rmse = float(
        root_mean_squared_error(
            y_bs_te, Ridge(alpha=10.0).fit(X_bs_tr, y_bs_tr).predict(X_bs_te)
        )
    )
    scaled_pipe = Pipeline([("scale", StandardScaler()), ("ridge", Ridge(alpha=10.0))])
    scaled_rmse = float(
        root_mean_squared_error(y_bs_te, scaled_pipe.fit(X_bs_tr, y_bs_tr).predict(X_bs_te))
    )

    checks = {
        "collinearity_explodes_ols_weights_vs_ridge": ols_l2 > ridge_l2 * 5.0,
        "lasso_zeroes_out_most_noise_features": lasso_nonzero <= 10,
        "manual_ridge_matches_sklearn_coef": coef_max_diff < 1e-10,
        "manual_ridge_matches_sklearn_intercept": intercept_diff < 1e-10,
        "standard_scaler_fixes_regularization_scale_bias": scaled_rmse < unscaled_rmse * 0.6,
    }

    return {
        "passed": all(checks.values()),
        "metrics": {
            "ols_coef_l2_norm": round(ols_l2, 2),
            "ridge_coef_l2_norm": round(ridge_l2, 2),
            "ols_test_rmse": round(ols_rmse, 4),
            "ridge_test_rmse": round(ridge_rmse, 4),
            "lasso_test_rmse": round(lasso_rmse, 4),
            "elasticnet_test_rmse": round(enet_rmse, 4),
            "lasso_nonzero_features_of_30": lasso_nonzero,
            "manual_vs_sklearn_ridge_max_diff": f"{coef_max_diff:.2e}",
            "unscaled_ridge_rmse_1e-3_feature": round(unscaled_rmse, 4),
            "scaled_ridge_rmse_1e-3_feature": round(scaled_rmse, 4),
        },
        "checks": checks,
        "takeaway": (
            f"Collinearity inflates OLS ||w||_2 to {ols_l2:.1f} vs Ridge {ridge_l2:.2f}; "
            f"Lasso trims 30 features down to {lasso_nonzero}; manual normal equations match "
            f"sklearn Ridge within {coef_max_diff:.1e}; "
            "scaling is mandatory before L1/L2 penalties."
        ),
    }


if __name__ == "__main__":
    print(run())
