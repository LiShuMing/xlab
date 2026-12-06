"""Experiment 07: PCA compression, KMeans vs HDBSCAN clustering, and IsolationForest."""

from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.cluster import HDBSCAN, KMeans
from sklearn.datasets import make_moons
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest
from sklearn.metrics import adjusted_rand_score, average_precision_score, f1_score
from sklearn.preprocessing import StandardScaler


def run() -> dict[str, Any]:
    rng = np.random.default_rng(42)

    # Part A: PCA dimensionality reduction on correlated 24-dim system telemetry (intrinsic rank 4)
    n_tel = 800
    latent = rng.normal(size=(n_tel, 4))
    proj = rng.normal(size=(4, 24))
    X_tel = latent @ proj + rng.normal(scale=0.15, size=(n_tel, 24))
    X_tel_scaled = StandardScaler().fit_transform(X_tel)

    pca = PCA(n_components=4, random_state=42).fit(X_tel_scaled)
    explained_4 = float(np.sum(pca.explained_variance_ratio_))

    # Part B: KMeans vs HDBSCAN on non-spherical two-moons clusters + 25 scattered outliers
    X_moons, y_moons = make_moons(n_samples=400, noise=0.06, random_state=42)
    X_outliers = rng.uniform(low=[-1.8, -1.2], high=[2.8, 1.8], size=(25, 2))
    # Keep outliers reasonably separated from the two dense moons
    X_cluster = np.vstack([X_moons, X_outliers])
    n_inliers = len(X_moons)

    km_labels = KMeans(n_clusters=2, n_init="auto", random_state=42).fit_predict(X_cluster)
    hdb_labels = HDBSCAN(min_cluster_size=18, min_samples=6, copy=True).fit_predict(X_cluster)

    km_ari_inliers = float(adjusted_rand_score(y_moons, km_labels[:n_inliers]))
    hdb_ari_inliers = float(adjusted_rand_score(y_moons, hdb_labels[:n_inliers]))
    hdb_noise_detected = int(np.sum(hdb_labels == -1))

    # Part C: Unsupervised anomaly detection with IsolationForest (no labels during fit)
    n_normal = 1000
    n_anom = 40
    X_norm = rng.multivariate_normal(
        mean=[0.0, 0.0, 0.0, 0.0],
        cov=[
            [1.0, 0.6, 0.2, 0.0],
            [0.6, 1.0, 0.3, 0.1],
            [0.2, 0.3, 1.0, 0.2],
            [0.0, 0.1, 0.2, 1.0],
        ],
        size=n_normal,
    )
    X_anom = rng.uniform(low=3.5, high=6.5, size=(n_anom, 4)) * rng.choice(
        [-1.0, 1.0], size=(n_anom, 4)
    )
    X_det = np.vstack([X_norm, X_anom])
    y_det = np.array([0] * n_normal + [1] * n_anom)

    iso = IsolationForest(
        n_estimators=200,
        contamination=n_anom / (n_normal + n_anom),
        random_state=42,
        n_jobs=1,
    ).fit(X_det)
    # decision_function: lower score = more anomalous
    anom_scores = -iso.decision_function(X_det)
    anom_preds = (iso.predict(X_det) == -1).astype(int)
    iso_pr_auc = float(average_precision_score(y_det, anom_scores))
    iso_f1 = float(f1_score(y_det, anom_preds))

    checks = {
        "pca_4_components_capture_over_95pct_variance": explained_4 > 0.95,
        "hdbscan_beats_kmeans_on_non_spherical_clusters": hdb_ari_inliers > km_ari_inliers + 0.4,
        "hdbscan_labels_outliers_as_noise": hdb_noise_detected >= 10,
        "isolation_forest_detects_unlabeled_anomalies": iso_pr_auc > 0.95 and iso_f1 > 0.85,
    }

    return {
        "passed": all(checks.values()),
        "metrics": {
            "pca_4_of_24_explained_variance": round(explained_4, 4),
            "kmeans_moons_ari": round(km_ari_inliers, 4),
            "hdbscan_moons_ari": round(hdb_ari_inliers, 4),
            "hdbscan_noise_points_found": hdb_noise_detected,
            "isolation_forest_pr_auc": round(iso_pr_auc, 4),
            "isolation_forest_f1": round(iso_f1, 4),
        },
        "checks": checks,
        "takeaway": (
            f"PCA compresses 24 correlated metrics to 4 dims ({explained_4:.1%} variance); "
            f"HDBSCAN separates non-spherical clusters (ARI={hdb_ari_inliers:.3f} vs KMeans "
            f"{km_ari_inliers:.3f}) and flags {hdb_noise_detected} outliers; IsolationForest hits "
            f"PR-AUC={iso_pr_auc:.3f} without labels."
        ),
    }


if __name__ == "__main__":
    print(run())
