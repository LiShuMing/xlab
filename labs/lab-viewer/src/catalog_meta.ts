/**
 * Domain grouping, concise engineering notes, and primary-metric selection
 * for `labs/DASHBOARD.html`.
 */

import type { BenchMetricSpec, MetricRow, NormalizedReport } from "./loader.ts";

export interface DomainDef {
  readonly id: string;
  readonly title: string;
  readonly badge: string;
  readonly accentKey: "indigo" | "emerald" | "amber" | "sky" | "slate";
  readonly description: string;
  readonly labs: readonly string[];
}

export interface LabNarrative {
  readonly shortTitle: string;
  readonly brief: string;
  readonly note: string;
  readonly highlight?: {
    readonly stat: string;
    readonly caption: string;
  };
  readonly focusMetric?: string;
  readonly focusSection?: string;
  readonly resultsDoc?: string;
}

export const DOMAINS: readonly DomainDef[] = [
  {
    id: "storage-ds",
    title: "数据结构与存储",
    badge: "存储",
    accentKey: "indigo",
    description:
      "哈希表探查、缓存淘汰、SkipList 内存表和 SIMD 向量化——这一组都贴着单机 CPU 缓存与内存带宽跑。",
    labs: ["hashmap", "cache", "tinykv", "lowlevel", "slatedb-oss", "duckdb-oss-compare"],
  },
  {
    id: "concurrency-kernel",
    title: "并发与内核",
    badge: "并发",
    accentKey: "emerald",
    description:
      "从 96 核计数器、无锁窃取线程池，到 Linux 调度往返延迟和 Go 控制面收敛，主要看多核争用下的扩展性。",
    labs: ["counting", "runtime", "linux", "k8s-lab", "ebpf", "async-io"],
  },
  {
    id: "query-compiler",
    title: "查询优化与编译",
    badge: "优化/编译",
    accentKey: "amber",
    description: "代价优化器的搜索剪枝、Rust 增量视图维护，以及一个三层套娃自举的 C 解释器。",
    labs: ["query-optimizer", "ivm", "interpreter"],
  },
  {
    id: "distributed-ml",
    title: "数据引擎与分布式",
    badge: "数据/分布",
    accentKey: "sky",
    description: "Daft 列式执行里的 UDF 批大小开销，以及 Ray 对象存储打满后的落盘与回读实测。",
    labs: ["daft", "raylab", "sklearn", "llm-observability", "datus-lab"],
  },
];

export const FALLBACK_DOMAIN: DomainDef = {
  id: "other",
  title: "其他实验",
  badge: "其他",
  accentKey: "slate",
  description: "暂未归类到以上分组的实验记录。",
  labs: [],
};

export const LAB_NARRATIVES: Readonly<Record<string, LabNarrative>> = {
  hashmap: {
    shortTitle: "SwissTable 哈希表",
    brief: "构表 8.37x，0% 命中平均探查 1.004 次",
    note: "按 uint64 / short64 / short256 / long256 四类键对比 std::unordered_map、线性探查和 16-way SSE2 SwissTable。7-bit H2 控制字节加空槽消除把 build-reserved/uint64 压到 12.62 ns/op（8.37x），churn 快 5.00x，未命中查找几乎一次命中空槽结束。",
    highlight: { stat: "8.37×", caption: "SwissTable 构表 vs unordered_map (12.62 ns/op)" },
    focusMetric: "median_ns_per_op",
    focusSection: "build-reserved / uint64",
    resultsDoc: "hashmap/RESULTS.md",
  },
  cache: {
    shortTitle: "缓存淘汰策略（8 策略含 S3-FIFO / SIEVE）",
    brief: "684 任务：SIEVE 0.62–0.84x LRU 全场最快，S3-FIFO 攻克 loop 46.6%",
    note: "在 8 条确定性轨迹 × 3 容量 × 3 种子上完整对比 FIFO、LRU、LFU、SLRU、W-TinyLFU、ARC、S3-FIFO（SOSP'23）与 SIEVE（NSDI'24）。SIEVE 零额外元数据且 8 负载 CPU 仅 0.62–0.84x LRU、zipf 80.7% / scan_mix 点查 99.3% / 全容量 recency_bursts 75.0%；S3-FIFO 凭借 Ghost 队列在 loop(C=512) 取得 46.6%、zipf 80.9%。",
    focusMetric: "hit_rate_pct",
    focusSection: "zipf (capacity=512)",
    resultsDoc: "cache/RESULTS.md",
  },
  tinykv: {
    shortTitle: "LSM-Tree 存储引擎（MemTable + WAL + SSTable）",
    brief: "10-bit Bloom 拒绝 99.17%（115.6 ns，246x），WAL 恢复 1.48M/s",
    note: "C++17/20 自研持久化 LSM 引擎（MemTable + Castagnoli CRC32C WAL + 4 KiB 块 SSTable + 10-bit Bloom + 自动 Flush/Compaction + 原子 MANIFEST + 崩溃撕裂尾自愈）。顺序扫描 31.2 Mops/s，10-bit Bloom 将负向查找从 28.45 µs 压至 115.6 ns（246x，99.17% 拒绝率），WAL 重放 674 ns/record，Release 与 ASan/UBSan/LSan 均通过 1,500 步差分对拍。",
    focusMetric: "ns_per_op_p50",
    focusSection: "LSM Phase 2",
    resultsDoc: "tinykv/RESULTS.md",
  },
  lowlevel: {
    shortTitle: "SIMD N-body 向量化",
    brief: "AVX2+FMA 7.77x（35.85 GFLOP/s），略快于 AVX-512",
    note: "同一个二进制里跑 65,539 粒子的引力核心循环，依次对比标量（AoS/SoA）、SSE、AVX2+FMA 和 AVX-512F 并核对浮点误差。AVX-512F（35.05 GFLOP/s）在这颗 Skylake-X 上反而比 AVX2（35.85 GFLOP/s）略慢，512-bit 降频加上开方与除法吞吐抵消了宽向量收益。",
    focusMetric: "median_us",
  },
  counting: {
    shortTitle: "96 核并行计数器",
    brief: "96T Per-Thread 29,445 Mops/s（1,005x），membarrier 5.33x",
    note: "照 perfbook 第 5 章在 96 线程 Xeon 上把 8 种计数器拉通测了一遍。全局原子加在 96 核下掉到 29 Mops/s，Per-Thread 跑到 29,445 Mops/s；新补的 membarrier 限流（补齐 glibc 2.17 缺失的 SYS_membarrier=324）单线程 230 Mops/s 且不用发信号，限流窃取公平性 0.937；64B 对齐消除伪共享快了 20.95x。",
    highlight: { stat: "1,005×", caption: "96T Per-Thread 29.4 Gops/s vs 全局原子加" },
    focusMetric: "mops_s",
    focusSection: "96",
    resultsDoc: "counting/RESULTS_X86_64.md",
  },
  runtime: {
    shortTitle: "Chase-Lev 窃取线程池",
    brief: "16T 4,362.6 kops/s（领先全局队列 5.98x），TSan 零告警",
    note: "在 1–16 线程非均衡 fork-join（32,000 任务）上对比全局锁队列、互斥窃取队列和无锁 Chase-Lev 双端队列。低线程数下无锁内存序开销略高于互斥队列，到 16 核争用上来后 chase_lev_lf 反超到 7.34 ms（4,362.6 kops/s，比 mutex_ws 快 1.52x、比全局队列快 5.98x），TSan 跑完无竞态。",
    highlight: { stat: "5.98×", caption: "16T 无锁 Chase-Lev (4.36M ops/s) vs 全局队列" },
    focusMetric: "kops_s",
    focusSection: "threads=16",
    resultsDoc: "runtime/pool/RESULTS.md",
  },
  linux: {
    shortTitle: "kernel-lens 宿主机底数",
    brief: "管道调度 P50 9.35 µs / P99 12.25 µs，拷贝 6.70 GiB/s",
    note: "用 Rust kernel-lens 给这台机器测一组底数：单核整数循环 413.4 M iters/s，顺序拷贝 6.70 GiB/s，跨线程管道往返延迟 P50 9.35 µs、P99 12.25 µs，TCP 回环 4.17 GiB/s。看其他实验的绝对耗时时可以拿这组数对照。",
    focusMetric: "rtt_p50_us",
    resultsDoc: "linux/RESULTS.md",
  },
  "k8s-lab": {
    shortTitle: "mini Kubernetes 控制面",
    brief: "Workqueue 217 ns/op（0 alloc），60 Pod 扩容 5.22 ms 收敛",
    note: "纯 Go 标准库写的 MVCC 存储、指数退避 Workqueue 和 ReplicaSet 调谐循环，外加前缀感知路由与 PD 分离模拟。队列入出队 217 ns/op 且零分配，20 / 60 Pod 扩容分别在 2.40 ms 和 5.22 ms 内收敛，P99 reconcile 162 µs，前缀路由命中率 86.0%。",
    focusMetric: "ns_per_op",
    resultsDoc: "k8s-lab/RESULTS.md",
  },
  "query-optimizer": {
    shortTitle: "Cascades vs Volcano 优化器",
    brief: "13 组查询总编译快 2.49–2.55x，star-schema 代价 -40.9%",
    note: "在 13 组链式、星型与过滤下推查询上对比 Volcano 和带 Group-ID Memo 去重、下界分支定界剪枝的 Cascades。Cascades 编译总耗时从约 305 ms 降到 118.6–124.8 ms（触发 222 次下界剪枝与 167 次 Memo 命中），修完多级过滤下推丢谓词后 star-schema 代价降了 40.9%，与 DP 精确解全部对上。",
    focusMetric: "cascades_compile_ms",
    resultsDoc: "query-optimizer/RESULTS.md",
  },
  ivm: {
    shortTitle: "Rust DBSP 增量视图与 Join",
    brief: "N=50k 增量查询 177x，N=3000 Spine Join 139.6x",
    note: "对比每次写入 16 条变更时增量维护和全量重算的差距。把 TimeSeries::apply_batch 里的 O(N) 克隆改成按 delta 暂存提交后，N=50k 增量查询只要 1.73 µs（全量 305.4 µs，177x）；新写的二项堆 Spine + 双线性增量 Join 在 N=3000 上是 175.9 µs 对 24.55 ms（139.6x）。",
    highlight: { stat: "177×", caption: "DBSP TimeSeries N=50k 增量查询 (1.73 µs)" },
    focusMetric: "inc_query_us",
    resultsDoc: "ivm/rust/RESULTS.md",
  },
  interpreter: {
    shortTitle: "自举 C 解释器三层套娃",
    brief: "1/2/3 层自举均算对 fib(10)=89，耗时 0.90 → 5.21 → 334.34 ms",
    note: "修掉 xc.c 里写死的 debug/assembly 开关并补上 /* ... */ 块注释后，拿 fibonacci(10)=89 跑通了一到三层真自举。套一层解释器慢 5.79x，套两层放大到 371.5x，适合后面改 threaded code 或字节码调度时观察收益。",
    focusMetric: "wall_ms",
    resultsDoc: "interpreter/RESULTS.md",
  },
  daft: {
    shortTitle: "Daft 列式执行与 UDF",
    brief: "batch-16384 14.84 ms 逼近 builtin（13.65 ms），行级慢 39x",
    note: "在隔离 rootfs（4 核、10 万行 Parquet）下测 builtin 表达式、行级/批级 Python UDF 和有状态 UDF。行级 UDF 跑到 533.8 ms，比 builtin 慢 39 倍；把 batch 调到 16384 后降到 14.84 ms（6.74M rows/s），和 Rust builtin（13.65 ms）只差 9%；复用线程状态比无状态快 10 倍。",
    focusMetric: "query_ms",
    focusSection: "Case: compute",
    resultsDoc: "daft/RESULTS.md",
  },
  raylab: {
    shortTitle: "Ray Plasma 落盘 Spill",
    brief: "80 MiB Plasma 写入 128 MiB，实测落盘 88 MiB、回读 175.25 MiB/s",
    note: "在本地 Ray 3.0.0.dev0 上把 Plasma 锁到 80 MiB，连续生成 16 个 8 MiB 数组（128 MiB）逼出对象落盘。Plasma 稳态停在 64 MiB（80% 水位），磁盘合并写出 4 个文件共 88 MiB，逐个 ray.get 校验全部一致（175.25 MiB/s），删掉引用 GC 后内存降回 8 MiB。",
    focusMetric: "restore_throughput_mib_s",
    resultsDoc: "raylab/RESULTS.md",
  },
};

const SKIP_PRIMARY_METRICS = new Set([
  "repeats",
  "iterations",
  "sample_count",
  "threads",
  "rows",
  "seed",
  "groups",
  "cases",
  "l0_flushes",
  "num_objects",
  "object_store_mib",
  "payload_mib_each",
  "verified_objects",
  "spill_files_after_produce",
  "batch_calls",
  "udf_input_rows",
  "initializations",
  "experiments_run",
  "experiments_passed",
]);

const LOWER_IS_BETTER_RE =
  /(?:_ns|_us|_ms|_sec|_s|ns_per_op|ns_per_task|latency|time|duration|bytes|rss|pss|mib|mem|err|miss|probe|rehash|alloc|cost|spread|cv_pct|slowdown)/i;
const HIGHER_IS_BETTER_RE =
  /(?:ops_per_sec|mops|kops|qps|rps|tps|tokens_s|throughput|hit_rate|hit_pct|gib_s|gflop|iters_per_s|rows_per_sec|speedup|goodput|accuracy|fairness)/i;

export function getDomainForLab(lab: string): DomainDef {
  for (const domain of DOMAINS) {
    if (domain.labs.includes(lab)) return domain;
  }
  return FALLBACK_DOMAIN;
}

export function getLabNarrative(lab: string): LabNarrative | undefined {
  return LAB_NARRATIVES[lab];
}

export function describeDirection(
  metricKey: string,
  metricSpecs?: Readonly<Record<string, BenchMetricSpec>>,
): { readonly arrow: string; readonly label: string; readonly unit: string } {
  const spec = metricSpecs?.[metricKey];
  const unit = spec?.unit ?? "";
  let dir = spec?.direction;
  if (dir === undefined) {
    if (HIGHER_IS_BETTER_RE.test(metricKey)) dir = "higher_is_better";
    else if (LOWER_IS_BETTER_RE.test(metricKey)) dir = "lower_is_better";
    else dir = "info";
  }
  if (dir === "lower_is_better") return { arrow: "↓", label: "越低越好", unit };
  if (dir === "higher_is_better") return { arrow: "↑", label: "越高越好", unit };
  return { arrow: "", label: "", unit };
}

function isPositiveChartable(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value) && value >= 0;
}

/**
 * Pick the most informative numeric metric column for a section chart or summary,
 * avoiding configuration/metadata integers such as `repeats` or `iterations`.
 */
export function selectPrimaryMetricKey(
  rows: readonly MetricRow[],
  metricSpecs?: Readonly<Record<string, BenchMetricSpec>>,
  preferredKey?: string,
): string | undefined {
  const cols: string[] = [];
  const seen = new Set<string>();
  for (const row of rows) {
    for (const key of Object.keys(row.metrics)) {
      if (!seen.has(key)) {
        seen.add(key);
        cols.push(key);
      }
    }
  }
  const chartable = cols.filter((c) => rows.some((r) => isPositiveChartable(r.metrics[c])));
  if (chartable.length === 0) return undefined;

  if (preferredKey !== undefined && chartable.includes(preferredKey)) {
    return preferredKey;
  }
  if (metricSpecs !== undefined) {
    const specMatch = chartable.find(
      (c) => metricSpecs[c] !== undefined && !SKIP_PRIMARY_METRICS.has(c),
    );
    if (specMatch !== undefined) return specMatch;
  }
  const meaningful = chartable.find((c) => !SKIP_PRIMARY_METRICS.has(c));
  return meaningful ?? chartable[0];
}

export function formatDisplayNumber(val: number): string {
  if (!Number.isFinite(val)) return String(val);
  if (Number.isInteger(val)) return val.toLocaleString("en-US");
  const abs = Math.abs(val);
  if (abs >= 1000) {
    return val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }
  if (abs >= 10) return Number(val.toFixed(2)).toString();
  if (abs >= 0.01) return Number(val.toFixed(3)).toString();
  return Number(val.toFixed(4)).toString();
}

export function formatPrimarySnapshot(report: NormalizedReport): string {
  const narrative = getLabNarrative(report.lab);
  let targetSec = report.sections[0];
  if (narrative?.focusSection !== undefined) {
    const matched = report.sections.find((s) =>
      s.heading.toLowerCase().includes(narrative.focusSection!.toLowerCase()),
    );
    if (matched !== undefined) targetSec = matched;
  }
  if (targetSec === undefined || targetSec.rows.length === 0) return "—";

  const key = selectPrimaryMetricKey(targetSec.rows, report.metricSpecs, narrative?.focusMetric);
  if (key === undefined) return "—";

  const dir = describeDirection(key, report.metricSpecs);
  const values = targetSec.rows
    .map((r) => ({ label: r.label, val: r.metrics[key] }))
    .filter((p): p is { label: string; val: number } => isPositiveChartable(p.val));
  if (values.length === 0) return "—";

  let chosen = values[0];
  if (chosen === undefined) return "—";
  if (dir.arrow === "↑") {
    for (const v of values) if (v.val > chosen.val) chosen = v;
  } else if (dir.arrow === "↓") {
    for (const v of values) if (v.val < chosen.val && v.val > 0) chosen = v;
  }
  const unitSuffix = dir.unit ? ` ${dir.unit}` : "";
  return `${key} = ${formatDisplayNumber(chosen.val)}${unitSuffix}`;
}
