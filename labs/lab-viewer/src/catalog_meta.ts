/**
 * Domain taxonomy, Chinese explanatory narratives, and smart primary-metric selection
 * for cross-lab catalog dashboards (`labs/DASHBOARD.md` & `labs/DASHBOARD.html`).
 */

import type { BenchMetricSpec, MetricRow, NormalizedReport } from "./loader.ts";

export interface DomainDef {
  readonly id: string;
  readonly title: string;
  readonly badge: string;
  readonly description: string;
  readonly labs: readonly string[];
}

export interface LabNarrative {
  readonly shortTitle: string;
  readonly what: string;
  readonly takeaway: string;
  readonly focusMetric?: string;
  readonly focusSection?: string;
  readonly resultsDoc?: string;
}

export const DOMAINS: readonly DomainDef[] = [
  {
    id: "storage-ds",
    title: "一、数据结构、缓存与存储引擎",
    badge: "存储与底层",
    description:
      "聚焦单机核心数据结构、CPU 缓存/SIMD 微架构与存储内存表：量化哈希探查、缓存准入淘汰策略、SkipList MemTable 及 AVX2/AVX-512 向量化的真实性能边界。",
    labs: ["hashmap", "cache", "tinykv", "lowlevel", "slatedb-oss", "duckdb-oss-compare"],
  },
  {
    id: "concurrency-kernel",
    title: "二、并发、运行时与内核控制面",
    badge: "并发与内核",
    description:
      "覆盖多核并行计数与伪共享、无锁 Work-Stealing 线程池、Linux 调度/内存/网络基线以及 Kubernetes 控制器收敛循环，直观展示锁竞争与无锁/分片设计在多核下的分化。",
    labs: ["counting", "runtime", "linux", "k8s-lab", "ebpf", "async-io"],
  },
  {
    id: "query-compiler",
    title: "三、查询优化、增量计算与编译器",
    badge: "优化与编译",
    description:
      "覆盖 Volcano/Cascades 代价优化器搜索与剪枝、Rust DBSP 增量视图维护与双线性增量 Join，以及自举 C 解释器的多层解释开销标定。",
    labs: ["query-optimizer", "ivm", "interpreter"],
  },
  {
    id: "distributed-ml",
    title: "四、分布式数据与执行引擎",
    badge: "数据与分布式",
    description:
      "验证列式引擎向量化执行与 Python UDF 批大小效应（Daft），以及分布式对象存储内存压力下的自动落盘 Spill 与回读恢复机制（Ray）。",
    labs: ["daft", "raylab", "sklearn", "llm-observability", "datus-lab"],
  },
];

export const FALLBACK_DOMAIN: DomainDef = {
  id: "other",
  title: "五、其他实验轨道",
  badge: "其他",
  description: "尚未归类到预设技术域的扩展实验报告。",
  labs: [],
};

export const LAB_NARRATIVES: Readonly<Record<string, LabNarrative>> = {
  hashmap: {
    shortTitle: "SIMD SwissTable 哈希表",
    what: "在 uint64 / short64 / short256 / long256 四类键型与 build / lookup / churn 负载下，横向对比 std::unordered_map、Linear Probing 与 16-way SSE2 SwissTable。",
    takeaway:
      "7-bit H2 控制字节组探查 + Abseil 空槽消除使 build-reserved/uint64 提速 8.37x（12.62 ns/op）、churn 提速 5.00x、0%-hit 查找平均探查压低至 1.004 次。",
    focusMetric: "median_ns_per_op",
    focusSection: "build-reserved / uint64",
    resultsDoc: "hashmap/RESULTS.md",
  },
  cache: {
    shortTitle: "缓存准入与淘汰策略矩阵",
    what: "在 hot_shift、zipf、scan_mix 等确定性访问轨迹上对比 LRU、FIFO、LFU、SLRU、ARC 与 W-TinyLFU 的命中率、单次开销与内部事件计数。",
    takeaway:
      "抗扫描负载中 W-TinyLFU 与 ARC 明显优于纯 LRU；本矩阵同时记录准入/淘汰/幽灵命中与延迟分位，便于持续评估 S3-FIFO/SIEVE 等新策略。",
    focusMetric: "hit_rate_pct",
  },
  tinykv: {
    shortTitle: "C++ MemTable (Arena + SkipList)",
    what: "测量无外部依赖的 Arena + SkipList MemTable 顺序/随机写、点查、全表顺序扫描与 4 线程 90R/10W 并发延迟，并与 std::map / std::unordered_map 对照。",
    takeaway:
      "顺序迭代器扫描达 31.6–33.4 Mops/s（~30 ns/entry），单条记录 Arena 内存开销稳定在 114.4 B；点查与并发吞吐为后续 WAL/SSTable Phase 2 提供基线。",
    focusMetric: "ns_per_op_p50",
  },
  lowlevel: {
    shortTitle: "SIMD 向量化（Scalar → SSE → AVX2 → AVX-512）",
    what: "在 65,539 个粒子的牛顿引力 N-body 核心循环上，同二进制校验并对比 AoS/SoA 标量、SSE、AVX2+FMA 与 AVX-512F 吞吐与浮点精度。",
    takeaway:
      "AVX2+FMA 达 35.85 GFLOP/s（7.77x 加速）；AVX-512F 实测 35.05 GFLOP/s（7.59x），直观呈现 Skylake-X 512-bit 降频与除法吞吐瓶颈。",
    focusMetric: "median_us",
  },
  counting: {
    shortTitle: "96 核并行计数器与 membarrier 限流",
    what: "基于 perfbook 第 5 章在 1–96 线程 Xeon 上对比全局原子加、Per-Thread 统计、Striped 与精准限流（含 Linux membarrier 快速路径）及伪共享对齐。",
    takeaway:
      "96T 下 Per-Thread 达 29,445 Mops/s（领先全局原子加 1,005.6x）；08_lim_membarrier 零信号单线程达 230.05 Mops/s（5.33x 提速）且窃取公平性 0.937；cl64 消除伪共享提速 20.95x。",
    focusMetric: "mops_s",
    focusSection: "96",
    resultsDoc: "counting/RESULTS_X86_64.md",
  },
  runtime: {
    shortTitle: "无锁 Chase-Lev Work-Stealing 线程池",
    what: "在 1–16 线程非均衡 fork-join（32,000 子任务）负载下，对比全局锁队列、互斥窃取队列与无锁 Chase-Lev 双端队列的吞吐、窃取数与 CAS 冲突。",
    takeaway:
      "16 线程下 chase_lev_lf 达 4,362.6 kops/s（7.34 ms），领先 global_queue 5.98x、领先 mutex_ws 1.52x，并通过 ThreadSanitizer 零竞态验证。",
    focusMetric: "kops_s",
    focusSection: "threads=16",
    resultsDoc: "runtime/pool/RESULTS.md",
  },
  linux: {
    shortTitle: "Linux kernel-lens 微基准与调度分位",
    what: "通过 Rust kernel-lens 标定宿主机的单核整数 ALU、顺序内存拷贝、跨线程管道调度往返延迟（含 P50/P95/P99）及本机 TCP 回环带宽。",
    takeaway:
      "建立本机底层硬件参考尺：ALU 413.37 M iters/s、内存拷贝 6.70 GiB/s、管道调度往返 P50 9.35 µs / P99 12.25 µs、TCP 回环 4.17 GiB/s。",
    focusMetric: "rtt_p50_us",
    resultsDoc: "linux/RESULTS.md",
  },
  "k8s-lab": {
    shortTitle: "mini Kubernetes 控制面收敛与组件基准",
    what: "端到端测量纯 Go 实现的 MVCC Store、指数退避 RateLimitingQueue、ReplicaSet 扩缩容/自愈收敛，以及 LLM 前缀感知路由与 PD 分离模拟延迟。",
    takeaway:
      "Workqueue Add/Get/Done 仅 217 ns/op（0 allocs）；20/60 Pod 扩容分别在 2.40 ms / 5.22 ms 内收敛（P99 reconcile 162 µs）；前缀感知路由命中率 86.0%。",
    focusMetric: "ns_per_op",
    resultsDoc: "k8s-lab/RESULTS.md",
  },
  "query-optimizer": {
    shortTitle: "Cascades vs Volcano 查询优化器",
    what: "在 13 组连接拓扑（链式、星型、过滤下推、DP 精确对照）上比较自底向上 Volcano 与带 Group-ID Memo 去重及下界分支定界剪枝的 Cascades 优化器。",
    takeaway:
      "Cascades 总编译耗时 118.6–124.8 ms，较 Volcano 提速 2.49–2.55x（222 次下界剪枝 + 167 次 Memo 去重命中），star-schema 代价下降 40.9% 且 13/13 最优性一致。",
    focusMetric: "cascades_compile_ms",
    resultsDoc: "query-optimizer/RESULTS.md",
  },
  ivm: {
    shortTitle: "Rust DBSP 增量时间序列与 Spine Join",
    what: "在 N=1k–50k 时间序列与 N=500–3000 双表连接上，对比每次小批次变更（|δ|=16）增量维护与全量重算的延迟和加速比。",
    takeaway:
      "TimeSeries::apply_batch 消除 O(N) 克隆后，N=50k 增量查询仅 1.73 µs（177.0x 加速）；二项堆 Spine + 双线性增量 Join 在 N=3000 达 175.9 µs（139.6x 加速）。",
    focusMetric: "inc_query_us",
    resultsDoc: "ivm/rust/RESULTS.md",
  },
  interpreter: {
    shortTitle: "自举 C 解释器三层套娃扩展性",
    what: "以 fibonacci(0..10) 为校验程序，测量原生编译 xc（Layer 1）、自举解释 xc.c（Layer 2）与双层自举解释（Layer 3）的耗时与放大倍率。",
    takeaway:
      "修复 xc.c 硬编码调试开关与块注释词法后，三层真自举全部输出 fibonacci(10) = 89，开销梯度 0.90 ms → 5.21 ms（5.79x）→ 334.34 ms（371.49x）。",
    focusMetric: "wall_ms",
    resultsDoc: "interpreter/RESULTS.md",
  },
  daft: {
    shortTitle: "Daft 列式执行与 Python UDF 批大小",
    what: "在隔离 rootfs（4 核 `RAYON_NUM_THREADS=4`、10 万行 Parquet）中对比 Rust builtin 表达式、行级/批级 Python UDF、批大小（64/1024/16384）及有状态 UDF。",
    takeaway:
      "行级 UDF 慢于 builtin 39.1x；批大小升至 16384 后耗时从 1,202 ms 骤降至 14.84 ms（6.74M rows/s，接近 builtin 13.65 ms）；有状态线程 UDF 较无状态快 10.06x。",
    focusMetric: "query_ms",
    focusSection: "Case: compute",
    resultsDoc: "daft/RESULTS.md",
  },
  raylab: {
    shortTitle: "Ray Plasma 内存压力与对象落盘 Spill",
    what: "在 80 MiB Plasma 对象存储上限下生成 16×8 MiB（128 MiB）不可变数组，观测 Ray 自动落盘 spill、回读校验与引用释放回收全链路。",
    takeaway:
      "Plasma 稳态控制在 64.0 MiB（80% 水位），实测落盘 88.0 MiB（4 个融合文件），16/16 回读校验通过且吞吐 175.25 MiB/s，释放引用后内存回落至 8.0 MiB。",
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
  if (targetSec === undefined || targetSec.rows.length === 0) return "-";

  const key = selectPrimaryMetricKey(targetSec.rows, report.metricSpecs, narrative?.focusMetric);
  if (key === undefined) return "-";

  const dir = describeDirection(key, report.metricSpecs);
  const values = targetSec.rows
    .map((r) => ({ label: r.label, val: r.metrics[key] }))
    .filter((p): p is { label: string; val: number } => isPositiveChartable(p.val));
  if (values.length === 0) return "-";

  // Pick the best row when direction is known, else first row.
  let chosen = values[0];
  if (chosen === undefined) return "-";
  if (dir.arrow === "↑") {
    for (const v of values) if (v.val > chosen.val) chosen = v;
  } else if (dir.arrow === "↓") {
    for (const v of values) if (v.val < chosen.val && v.val > 0) chosen = v;
  }
  const unitSuffix = dir.unit ? ` ${dir.unit}` : "";
  return `${key} = ${formatDisplayNumber(chosen.val)}${unitSuffix} (${chosen.label})`;
}
