"""Deterministic engineering-flavored datasets for reproducible sklearn labs.

All generators run offline with fixed seeds so every experiment reproduces identical
mechanistic contrasts across machines.
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def make_olap_query_dataset(
    n_samples: int = 2400,
    seed: int = 42,
    missing_rate: float = 0.08,
) -> tuple[pd.DataFrame, np.ndarray]:
    """Synthetic OLAP query latency dataset (milliseconds).

    Features combine numeric execution stats and categorical plan attributes, with a
    genuine monotonic relationship between scan_rows/join_count and latency plus
    realistic missingness in telemetry columns.
    """
    rng = np.random.default_rng(seed)

    scan_rows_m = rng.lognormal(mean=1.2, sigma=0.9, size=n_samples)  # millions of rows
    join_count = rng.integers(0, 6, size=n_samples)
    memory_mb = np.clip(scan_rows_m * 18.0 + rng.normal(0, 40, size=n_samples), 16.0, None)
    cache_hit_ratio = rng.beta(a=4.0, b=2.0, size=n_samples)
    dop = rng.choice([1, 2, 4, 8, 16], size=n_samples, p=[0.1, 0.2, 0.35, 0.25, 0.1])

    engines = rng.choice(
        ["vectorized", "row_store", "spill_disk"], size=n_samples, p=[0.55, 0.3, 0.15]
    )
    workloads = rng.choice(["bi_dash", "adhoc", "etl_batch", "point_lookup"], size=n_samples)

    engine_penalty = np.select(
        [engines == "vectorized", engines == "row_store", engines == "spill_disk"],
        [1.0, 2.1, 4.2],
    )
    workload_bias = np.select(
        [
            workloads == "point_lookup",
            workloads == "bi_dash",
            workloads == "adhoc",
            workloads == "etl_batch",
        ],
        [8.0, 35.0, 95.0, 140.0],
    )

    # Non-linear ground truth with strict positive dependence on scan_rows_m and join_count
    latency_ms = (
        workload_bias
        + engine_penalty * (18.0 * np.power(scan_rows_m, 0.85) + 45.0 * join_count)
        + 120.0 * (1.0 - cache_hit_ratio) * np.log1p(scan_rows_m)
        + 160.0 / np.sqrt(dop)
        + rng.normal(0.0, 25.0, size=n_samples)
    )
    latency_ms = np.clip(latency_ms, 5.0, None)

    df = pd.DataFrame(
        {
            "scan_rows_m": scan_rows_m,
            "join_count": join_count.astype(float),
            "memory_mb": memory_mb,
            "cache_hit_ratio": cache_hit_ratio,
            "dop": dop.astype(float),
            "engine": pd.Categorical(engines),
            "workload": pd.Categorical(workloads),
        }
    )

    # Inject realistic missing telemetry in two columns
    if missing_rate > 0:
        for col in ("memory_mb", "cache_hit_ratio"):
            mask = rng.random(n_samples) < missing_rate
            df.loc[mask, col] = np.nan

    return df, latency_ms


def make_grouped_tenant_dataset(
    n_tenants: int = 30,
    rows_per_tenant: int = 25,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Dataset where samples share strong tenant-level signatures.

    A model can memorize tenant fingerprints when the same tenant appears in both
    train and validation folds, creating a large gap between KFold and GroupKFold.
    """
    rng = np.random.default_rng(seed)
    n_total = n_tenants * rows_per_tenant
    n_signal = 4
    n_fingerprint = 12

    groups = np.repeat(np.arange(n_tenants), rows_per_tenant)
    tenant_fingerprints = rng.normal(0.0, 3.0, size=(n_tenants, n_fingerprint))
    tenant_bias = rng.normal(0.0, 1.8, size=n_tenants)

    x_signal = rng.normal(0.0, 1.0, size=(n_total, n_signal))
    x_fp = tenant_fingerprints[groups] + rng.normal(0.0, 0.12, size=(n_total, n_fingerprint))
    x_all = np.hstack([x_signal, x_fp])

    # Generalizable signal is modest; tenant-specific baseline is large
    true_w = np.array([0.8, -0.6, 0.5, 0.4])
    logits = x_signal @ true_w + tenant_bias[groups] + rng.normal(0.0, 0.4, size=n_total)
    y = (logits > np.median(logits)).astype(int)
    return x_all, y, groups


def make_temporal_drift_dataset(
    n_steps: int = 600,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Time-ordered regression series with gradual concept drift and autocorrelated state."""
    rng = np.random.default_rng(seed)
    t = np.linspace(0.0, 1.0, n_steps)

    # Autocorrelated regime feature + local predictors
    regime = np.cumsum(rng.normal(0.0, 0.15, size=n_steps))
    f1 = np.sin(6.0 * np.pi * t) + rng.normal(0.0, 0.25, size=n_steps)
    f2 = rng.normal(0.0, 1.0, size=n_steps)
    f3 = 0.5 * regime + rng.normal(0.0, 0.3, size=n_steps)

    # Coefficients drift smoothly over time (future distribution shifts from past)
    w1 = 2.0 - 3.2 * t
    w2 = 0.5 + 2.5 * t
    y = w1 * f1 + w2 * f2 + 0.9 * regime + rng.normal(0.0, 0.35, size=n_steps)
    x_all = np.column_stack([f1, f2, f3, t])
    return x_all, y


def make_llm_routing_corpus(
    n_samples: int = 1200,
    seed: int = 42,
) -> tuple[list[str], np.ndarray, list[str]]:
    """Deterministic synthetic LLM prompt dataset for small-vs-large model routing.

    Label 0 = simple/routine request (small model handles accurately at 1x cost).
    Label 1 = hard/reasoning/system request (requires large model at 15x cost).
    """
    rng = np.random.default_rng(seed)

    simple_templates = [
        ("format", "format this {obj} into clean {fmt} table with header {kw}"),
        ("format", "convert {obj} snippet to {fmt} and fix indentation for {kw}"),
        ("translate", "translate this short {obj} status message to {lang} about {kw}"),
        ("translate", "summarize this three sentence {obj} update in {lang} mentioning {kw}"),
        ("lookup", "what is the standard cli flag for {tool} to inspect {kw}"),
        ("lookup", "give a concise regex example to match {kw} in {obj} logs"),
    ]
    hard_templates = [
        (
            "debug_concurrency",
            "diagnose intermittent deadlock in distributed {sys} under {load} with {kw} trace",
        ),
        (
            "debug_concurrency",
            "explain memory ordering bug between lockfree ringbuffer and {sys} during "
            "{kw} recovery",
        ),
        (
            "query_opt",
            "derive optimal join reorder and cardinality bound for {sys} skew on {kw} under {load}",
        ),
        (
            "query_opt",
            "prove equivalence of incremental view maintenance delta rule for {sys} "
            "outer join {kw}",
        ),
        (
            "arch_design",
            "design multi-region consensus failover protocol for {sys} tolerating {load} and {kw}",
        ),
        (
            "arch_design",
            "analyze tail latency roofline bottleneck in {sys} kv cache scheduling with "
            "{kw} batching",
        ),
    ]

    objs = ["json", "yaml", "csv", "markdown", "config", "changelog"]
    fmts = ["markdown", "json", "csv", "toml"]
    langs = ["chinese", "english", "japanese"]
    tools = ["git", "tar", "rsync", "jq", "awk", "sed"]
    systems = [
        "olap-engine",
        "lsm-store",
        "raft-cluster",
        "kv-router",
        "scheduler",
        "query-planner",
    ]
    loads = ["burst-traffic", "skewed-partitions", "node-preemption", "network-partition"]
    shared_kws = [
        "timeout",
        "partition",
        "metrics",
        "checkpoint",
        "schema",
        "index",
        "pipeline",
        "latency",
        "cache",
        "token",
    ]

    prompts: list[str] = []
    labels: list[int] = []
    categories: list[str] = []

    n_simple = int(n_samples * 0.65)
    n_hard = n_samples - n_simple

    for _ in range(n_simple):
        cat, tmpl = simple_templates[int(rng.integers(len(simple_templates)))]
        text = tmpl.format(
            obj=objs[int(rng.integers(len(objs)))],
            fmt=fmts[int(rng.integers(len(fmts)))],
            lang=langs[int(rng.integers(len(langs)))],
            tool=tools[int(rng.integers(len(tools)))],
            kw=shared_kws[int(rng.integers(len(shared_kws)))],
        )
        # Occasional borderline phrasing to create realistic ambiguity / badcases
        if rng.random() < 0.08:
            sys_name = systems[int(rng.integers(len(systems)))]
            load_name = loads[int(rng.integers(len(loads)))]
            text += f" related to {sys_name} {load_name}"
        prompts.append(text)
        labels.append(0)
        categories.append(cat)

    for _ in range(n_hard):
        cat, tmpl = hard_templates[int(rng.integers(len(hard_templates)))]
        text = tmpl.format(
            sys=systems[int(rng.integers(len(systems)))],
            load=loads[int(rng.integers(len(loads)))],
            kw=shared_kws[int(rng.integers(len(shared_kws)))],
        )
        if rng.random() < 0.08:
            text += f" and format summary as {fmts[int(rng.integers(len(fmts)))]} table"
        prompts.append(text)
        labels.append(1)
        categories.append(cat)

    order = rng.permutation(n_samples)
    prompts = [prompts[i] for i in order]
    labels_arr = np.array([labels[i] for i in order], dtype=int)
    categories = [categories[i] for i in order]
    return prompts, labels_arr, categories
