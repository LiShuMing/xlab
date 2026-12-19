//! Offline incremental vs full-recompute benchmark emitting bench-report-v1.1 JSON.
//!
//! Run:
//!   cargo run --manifest-path labs/ivm/rust/Cargo.toml --release --offline --locked --example bench_ivm

use std::{
    env, fs,
    path::{Path, PathBuf},
    process::Command,
    time::{Instant, SystemTime, UNIX_EPOCH},
};

use ivm_radix_lab::{
    Batch, IncrementalJoin, IndexedBatch, SumCount, SumCountAggregator, TimeSeries, ZSet,
};

struct XorShift64(u64);

impl XorShift64 {
    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }
}

fn full_timeseries_range(input: &ZSet<(u64, i64)>, from: u64, to: u64) -> Option<SumCount> {
    let mut sum = 0i128;
    let mut count = 0i128;
    for (&(ts, val), w) in input.iter() {
        if ts >= from && ts <= to {
            sum += i128::from(val) * i128::from(w);
            count += i128::from(w);
        }
    }
    if count > 0 {
        Some(SumCount { sum, count })
    } else {
        None
    }
}

fn full_equi_join_count(left: &ZSet<(u64, i64)>, right: &ZSet<(u64, i64)>) -> usize {
    let joined = left
        .join(
            right,
            |&(lk, lv), &(rk, rv)| {
                if lk == rk {
                    Some((lk, lv, rv))
                } else {
                    None
                }
            },
        )
        .expect("join should not overflow");
    joined.len()
}

struct TsBenchRow {
    label: String,
    inc_update_us: f64,
    inc_query_us: f64,
    full_query_us: f64,
    query_speedup: f64,
    nodes_visited: usize,
}

fn bench_timeseries(n_events: usize, delta_size: usize, rounds: usize) -> TsBenchRow {
    let mut rng = XorShift64(42 + n_events as u64);
    let mut init = Vec::with_capacity(n_events);
    for i in 0..n_events {
        let ts = (i as u64) * 10 + (rng.next() % 7);
        let val = (rng.next() % 1000) as i64;
        init.push(((ts, val), 1));
    }
    let init_batch = Batch::from_updates(init).unwrap();
    let mut series = TimeSeries::<SumCountAggregator>::new();
    series.apply_batch(&init_batch).unwrap();

    let max_ts = (n_events as u64) * 10;
    let q_from = max_ts / 5;
    let q_to = (max_ts * 4) / 5;

    let mut deltas = Vec::with_capacity(rounds);
    for r in 0..rounds {
        let mut updates = Vec::with_capacity(delta_size);
        for j in 0..delta_size {
            let ts = ((r * delta_size + j) as u64 % n_events as u64) * 10 + (rng.next() % 7);
            let val = (rng.next() % 1000) as i64;
            updates.push(((ts, val), 1));
        }
        deltas.push(Batch::from_updates(updates).unwrap());
    }

    // Measure incremental apply_batch
    let t0 = Instant::now();
    for d in &deltas {
        series.apply_batch(d).unwrap();
    }
    let inc_update_us = t0.elapsed().as_secs_f64() * 1e6 / rounds as f64;

    // Verify exact agreement before timing range queries
    let (inc_res, stats) = series.tree().query_with_stats(q_from, q_to).unwrap();
    let full_res = full_timeseries_range(series.input(), q_from, q_to);
    assert_eq!(inc_res, full_res, "radix query must match full scan");

    let q_iters = 500usize;
    let t1 = Instant::now();
    let mut sink = 0i128;
    for _ in 0..q_iters {
        if let Some(sc) = series.query(q_from, q_to).unwrap() {
            sink ^= sc.sum;
        }
    }
    let inc_query_us = t1.elapsed().as_secs_f64() * 1e6 / q_iters as f64;

    let full_iters = if n_events >= 50_000 { 20 } else { 50 };
    let t2 = Instant::now();
    for _ in 0..full_iters {
        if let Some(sc) = full_timeseries_range(series.input(), q_from, q_to) {
            sink ^= sc.sum;
        }
    }
    let full_query_us = t2.elapsed().as_secs_f64() * 1e6 / full_iters as f64;
    std::hint::black_box(sink);

    TsBenchRow {
        label: format!("ts_n{n_events}_d{delta_size}"),
        inc_update_us: round2(inc_update_us),
        inc_query_us: round2(inc_query_us),
        full_query_us: round2(full_query_us),
        query_speedup: round2(full_query_us / inc_query_us.max(1e-6)),
        nodes_visited: stats.node_visits,
    }
}

struct JoinBenchRow {
    label: String,
    inc_step_us: f64,
    full_join_us: f64,
    speedup: f64,
    spine_layers: usize,
    compactions: u64,
}

fn bench_spine_join(n_rows: usize, delta_size: usize, rounds: usize) -> JoinBenchRow {
    let mut rng = XorShift64(999 + n_rows as u64);
    let key_space = (n_rows as u64).max(16);
    let mut left_init = Vec::with_capacity(n_rows);
    let mut right_init = Vec::with_capacity(n_rows);
    for i in 0..n_rows {
        left_init.push((((i as u64) % key_space, (rng.next() % 100) as i64), 1));
        right_init.push((((i as u64) % key_space, (rng.next() % 100) as i64), 1));
    }

    let mut inc = IncrementalJoin::<u64, i64, i64>::new();
    let init_l = IndexedBatch::from_updates(left_init.clone()).unwrap();
    let init_r = IndexedBatch::from_updates(right_init.clone()).unwrap();
    inc.step(&init_l, &init_r).unwrap();

    let mut left_full = ZSet::from_updates(left_init).unwrap();
    let mut right_full = ZSet::from_updates(right_init).unwrap();

    let mut delta_pairs = Vec::with_capacity(rounds);
    for _ in 0..rounds {
        let mut dl = Vec::with_capacity(delta_size);
        let mut dr = Vec::with_capacity(delta_size);
        for _ in 0..delta_size {
            dl.push(((rng.next() % key_space, (rng.next() % 100) as i64), 1));
            dr.push(((rng.next() % key_space, (rng.next() % 100) as i64), 1));
        }
        delta_pairs.push((
            IndexedBatch::from_updates(dl.clone()).unwrap(),
            IndexedBatch::from_updates(dr.clone()).unwrap(),
            Batch::from_updates(dl).unwrap(),
            Batch::from_updates(dr).unwrap(),
        ));
    }

    let t0 = Instant::now();
    let mut sink = 0usize;
    for (dl, dr, _, _) in &delta_pairs {
        sink += inc.step(dl, dr).unwrap().len();
    }
    let inc_step_us = t0.elapsed().as_secs_f64() * 1e6 / rounds as f64;

    // Compare against full nested-loop join recomputation on 3 steps
    let full_rounds = rounds.min(3);
    let t1 = Instant::now();
    for (_, _, bl, br) in delta_pairs.iter().take(full_rounds) {
        left_full.apply_batch(bl).unwrap();
        right_full.apply_batch(br).unwrap();
        sink += full_equi_join_count(&left_full, &right_full);
    }
    let full_join_us = t1.elapsed().as_secs_f64() * 1e6 / full_rounds as f64;
    std::hint::black_box(sink);

    JoinBenchRow {
        label: format!("join_n{n_rows}_d{delta_size}"),
        inc_step_us: round2(inc_step_us),
        full_join_us: round2(full_join_us),
        speedup: round2(full_join_us / inc_step_us.max(1e-6)),
        spine_layers: inc.left_spine().layer_count() + inc.right_spine().layer_count(),
        compactions: inc.left_spine().compactions() + inc.right_spine().compactions(),
    }
}

fn round2(v: f64) -> f64 {
    (v * 100.0).round() / 100.0
}

fn git_sha() -> String {
    Command::new("git")
        .args(["rev-parse", "HEAD"])
        .output()
        .ok()
        .and_then(|o| {
            if o.status.success() {
                Some(String::from_utf8_lossy(&o.stdout).trim().to_string())
            } else {
                None
            }
        })
        .filter(|s| !s.is_empty())
        .unwrap_or_else(|| "unknown".to_string())
}

fn cpu_model() -> String {
    if let Ok(text) = fs::read_to_string("/proc/cpuinfo") {
        for line in text.lines() {
            if let Some(val) = line.strip_prefix("model name") {
                if let Some((_, rhs)) = val.split_once(':') {
                    let trimmed = rhs.trim();
                    if !trimmed.is_empty() {
                        return trimmed.to_string();
                    }
                }
            }
        }
    }
    format!("{}-{}", env::consts::OS, env::consts::ARCH)
}

fn json_escape(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for ch in s.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            _ => out.push(ch),
        }
    }
    out
}

fn main() {
    let start = Instant::now();
    let out_arg = env::args().nth(1).unwrap_or_else(|| "auto".to_string());

    let ts_rows = vec![
        bench_timeseries(1_000, 16, 40),
        bench_timeseries(10_000, 16, 40),
        bench_timeseries(50_000, 16, 40),
    ];
    let join_rows = vec![
        bench_spine_join(500, 16, 20),
        bench_spine_join(1_500, 16, 20),
        bench_spine_join(3_000, 16, 20),
    ];

    let sha = git_sha();
    let sha8: String = sha.chars().take(8).collect();
    let epoch = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs();
    let run_id = format!("run-{epoch}-{sha8}");
    let out_path: PathBuf = if out_arg == "auto" {
        Path::new("..")
            .join(".local/runs")
            .join(&run_id)
            .join("bench-report.json")
    } else {
        PathBuf::from(&out_arg)
    };
    if let Some(parent) = out_path.parent() {
        fs::create_dir_all(parent).expect("create output dir");
    }

    let cpu = cpu_model();
    let cores = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(1);
    let dur = round2(start.elapsed().as_secs_f64());

    let ts_json: Vec<String> = ts_rows
        .iter()
        .map(|r| {
            format!(
                "        {{\"label\": \"{}\", \"metrics\": {{\"inc_update_us\": {}, \"inc_query_us\": {}, \"full_query_us\": {}, \"query_speedup\": {}, \"nodes_visited\": {}}}}}",
                r.label, r.inc_update_us, r.inc_query_us, r.full_query_us, r.query_speedup, r.nodes_visited
            )
        })
        .collect();
    let join_json: Vec<String> = join_rows
        .iter()
        .map(|r| {
            format!(
                "        {{\"label\": \"{}\", \"metrics\": {{\"inc_step_us\": {}, \"full_join_us\": {}, \"speedup\": {}, \"spine_layers\": {}, \"compactions\": {}}}}}",
                r.label, r.inc_step_us, r.full_join_us, r.speedup, r.spine_layers, r.compactions
            )
        })
        .collect();

    let payload = format!(
        r#"{{
  "schema_version": "1.1",
  "lab": "ivm",
  "title": "Rust IVM Incremental vs Full Recompute Benchmark",
  "seed": 42,
  "suite": "quick",
  "env": {{
    "os": "{os}-{arch}",
    "cpu": "{cpu}",
    "git_sha": "{sha}",
    "arch": "{arch}",
    "cpu_cores_logical": {cores},
    "runtime": "rustc-stdlib-only"
  }},
  "summary": {{
    "ts_50k_update_us": {ts50_upd},
    "ts_50k_query_speedup": {ts50_spd},
    "join_3k_step_us": {j3k_step},
    "join_3k_speedup": {j3k_spd},
    "zero_external_crates": true
  }},
  "sections": [
    {{
      "heading": "TimeSeries Incremental Apply & Radix Range Query vs Full Scan",
      "rows": [
{ts_rows_str}
      ]
    }},
    {{
      "heading": "Spine Indexed Incremental Join vs Full ZSet Join",
      "rows": [
{join_rows_str}
      ]
    }}
  ],
  "notes": [
    "TimeSeries::apply_batch uses O(|delta| log N) staged validation instead of O(N) full ZSet cloning.",
    "IncrementalJoin maintains binomial-heap Spine traces and computes Δ(L ⋈ R) = (ΔL ⋈ R_old) + (L_old ⋈ ΔR) + (ΔL ⋈ ΔR)."
  ],
  "run": {{
    "run_id": "{run_id}",
    "command": "cargo run --release --offline --locked --example bench_ivm",
    "tags": ["quick", "rust", "ivm", "spine"],
    "duration_s": {dur},
    "status": "ok"
  }},
  "metric_specs": {{
    "inc_update_us": {{"unit": "us", "direction": "lower_is_better", "warn_pct": 15, "fail_pct": 35, "kind": "latency"}},
    "inc_query_us": {{"unit": "us", "direction": "lower_is_better", "warn_pct": 15, "fail_pct": 35, "kind": "latency"}},
    "full_query_us": {{"unit": "us", "direction": "lower_is_better", "kind": "latency"}},
    "query_speedup": {{"unit": "x", "direction": "higher_is_better", "warn_pct": 15, "fail_pct": 30, "kind": "ratio"}},
    "inc_step_us": {{"unit": "us", "direction": "lower_is_better", "warn_pct": 15, "fail_pct": 35, "kind": "latency"}},
    "full_join_us": {{"unit": "us", "direction": "lower_is_better", "kind": "latency"}},
    "speedup": {{"unit": "x", "direction": "higher_is_better", "warn_pct": 15, "fail_pct": 30, "kind": "ratio"}}
  }}
}}
"#,
        os = env::consts::OS,
        arch = env::consts::ARCH,
        cpu = json_escape(&cpu),
        sha = json_escape(&sha),
        cores = cores,
        ts50_upd = ts_rows[2].inc_update_us,
        ts50_spd = ts_rows[2].query_speedup,
        j3k_step = join_rows[2].inc_step_us,
        j3k_spd = join_rows[2].speedup,
        ts_rows_str = ts_json.join(",\n"),
        join_rows_str = join_json.join(",\n"),
        run_id = run_id,
        dur = dur,
    );

    let tmp_path = out_path.with_extension("tmp");
    fs::write(&tmp_path, payload).expect("write temp report");
    fs::rename(&tmp_path, &out_path).expect("atomic rename report");

    println!("ivm benchmark complete ({dur}s) -> {}", out_path.display());
    for r in &ts_rows {
        println!(
            "  {:18} update={:7.2}us  radix_query={:6.2}us vs full={:8.2}us ({:6.1}x, visited={})",
            r.label,
            r.inc_update_us,
            r.inc_query_us,
            r.full_query_us,
            r.query_speedup,
            r.nodes_visited
        );
    }
    for r in &join_rows {
        println!(
            "  {:18} inc_step={:7.2}us vs full_join={:9.2}us ({:6.1}x, layers={}, compactions={})",
            r.label, r.inc_step_us, r.full_join_us, r.speedup, r.spine_layers, r.compactions
        );
    }
}
