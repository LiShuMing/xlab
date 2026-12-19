/*
 * 统一并行计数器微基准驱动。
 * 通过 phase 状态机（0=就绪等待 -> 1=预热 -> 2=计时采样 -> 3=停止）同步全部工作线程，
 * 支持线程数、读写比例、batch 大小、多轮中位数采样（--repeats）与线程公平性（fair=min/max）统计。
 */

#include "os_platform.h"
#include <math.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "counter.h"

#ifndef ARCH_TAG
#define ARCH_TAG ARCH_NAME
#endif

/* 单个压测工作线程的运行配置与输出统计。 */
typedef struct {
    int tid;
    int total_threads;
    uint32_t read_threshold; /* 万分比读概率阈值（0..10000，例如 1% -> 100） */
    _Atomic int *phase;      /* 全局阶段字：0=wait, 1=warmup, 2=measure, 3=stop */
    uint64_t ops;
    uint64_t rejects;        /* counter_add 返回 false 的次数（触发上限窃取/拒绝） */
    uint64_t read_sink;      /* 累加读结果，防止编译器死代码消除 counter_read() */
} bench_worker_t;

/* 单轮采样的聚合指标；多轮采样按 mops_s 排序取中位数以抑制抖动。 */
typedef struct {
    uint64_t total_ops;
    uint64_t limit_rejects;
    double elapsed_ms;
    double mops_s;
    double ns_per_op;
    double fairness_min_max; /* min(thread_ops) / max(thread_ops)，越接近 1.0 越公平 */
} sample_t;

/* 极轻量每线程 PRNG，避免读写混合基准被 rand() 全局锁污染。 */
static inline uint32_t xorshift32(uint32_t *state) {
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return x;
}

/*
 * 工作线程主循环：
 * 内层以 64 次操作为一批摊薄 phase 原子检查开销；纯写模式单独拆分支，
 * 避免在 read_pct == 0 时引入 PRNG 与分支预测噪声。
 */
static void *bench_thread(void *arg) {
    bench_worker_t *w = (bench_worker_t *)arg;
    os_thread_tune_worker(w->tid, w->total_threads);
    counter_thread_register(w->tid);

    uint32_t rng = (uint32_t)(w->tid + 1) * 2654435761U;
    uint64_t sink = 0;

    while (atomic_load_explicit(w->phase, memory_order_acquire) == 0) {
        os_cpu_relax();
    }

    while (atomic_load_explicit(w->phase, memory_order_relaxed) == 1) {
        for (int k = 0; k < 64; k++) {
            counter_add(1);
        }
    }

    uint64_t ops = 0;
    uint64_t rejects = 0;
    if (w->read_threshold == 0) {
        while (atomic_load_explicit(w->phase, memory_order_relaxed) == 2) {
            for (int k = 0; k < 64; k++) {
                if (!counter_add(1)) {
                    rejects++;
                }
            }
            ops += 64;
        }
    } else {
        while (atomic_load_explicit(w->phase, memory_order_relaxed) == 2) {
            for (int k = 0; k < 64; k++) {
                uint32_t r = xorshift32(&rng) % 10000U;
                if (r < w->read_threshold) {
                    sink += counter_read();
                } else if (!counter_add(1)) {
                    rejects++;
                }
            }
            ops += 64;
        }
    }

    w->ops = ops;
    w->rejects = rejects;
    w->read_sink = sink;
    counter_thread_unregister(w->tid);
    return NULL;
}

/* qsort 比较器：按总吞吐 mops_s 升序排列以选取中位数样本。 */
static int cmp_sample_mops(const void *a, const void *b) {
    const sample_t *sa = (const sample_t *)a;
    const sample_t *sb = (const sample_t *)b;
    if (sa->mops_s < sb->mops_s) return -1;
    if (sa->mops_s > sb->mops_s) return 1;
    return 0;
}

/*
 * 执行单轮完整压测（初始化 -> 预热 -> 定时采样 -> 汇总吞吐与公平性）。
 * 注意：warmup_ms 默认 200ms，用于给 Apple Silicon DVFS 留出升频稳定窗口。
 */
static sample_t run_once(int nthreads, uint32_t duration_ms, uint32_t warmup_ms,
                         uint32_t read_threshold, uint64_t limit, uint64_t batch) {
    counter_global_init(limit, batch);

    os_thread_t th[MAX_THREADS];
    bench_worker_t workers[MAX_THREADS];
    _Atomic int phase = 0;

    for (int i = 0; i < nthreads; i++) {
        workers[i] = (bench_worker_t){
            .tid = i,
            .total_threads = nthreads,
            .read_threshold = read_threshold,
            .phase = &phase,
            .ops = 0,
            .read_sink = 0,
        };
        if (os_thread_create(&th[i], bench_thread, &workers[i]) != 0) {
            fprintf(stderr, "os_thread_create failed\n");
            exit(1);
        }
    }

    atomic_store_explicit(&phase, 1, memory_order_release);
    os_sleep_ms(warmup_ms);

    uint64_t t0 = os_monotonic_ns();
    atomic_store_explicit(&phase, 2, memory_order_release);
    os_sleep_ms(duration_ms);
    atomic_store_explicit(&phase, 3, memory_order_release);
    uint64_t t1 = os_monotonic_ns();

    uint64_t total_ops = 0;
    uint64_t total_rejects = 0;
    uint64_t total_sink = 0;
    uint64_t min_ops = UINT64_MAX;
    uint64_t max_ops = 0;
    for (int i = 0; i < nthreads; i++) {
        os_thread_join(th[i]);
        total_ops += workers[i].ops;
        total_rejects += workers[i].rejects;
        total_sink += workers[i].read_sink;
        if (workers[i].ops < min_ops) min_ops = workers[i].ops;
        if (workers[i].ops > max_ops) max_ops = workers[i].ops;
    }

    volatile uint64_t prevent_opt = total_sink + counter_read();
    (void)prevent_opt;
    counter_global_destroy();

    double elapsed_s = (double)(t1 - t0) / 1e9;
    return (sample_t){
        .total_ops = total_ops,
        .limit_rejects = total_rejects,
        .elapsed_ms = elapsed_s * 1000.0,
        .mops_s = ((double)total_ops / elapsed_s) / 1e6,
        .ns_per_op = ((double)(t1 - t0) * (double)nthreads) / (double)(total_ops ? total_ops : 1),
        .fairness_min_max = max_ops ? ((double)min_ops / (double)max_ops) : 1.0,
    };
}

static void usage(const char *prog) {
    fprintf(stderr,
            "Usage: %s [--threads N] [--duration-ms MS] [--warmup-ms MS] "
            "[--repeats R] [--read-pct P] [--batch B] [--limit L] [--csv|--json]\n",
            prog);
}

int main(int argc, char **argv) {
    int nthreads = 1;
    uint32_t duration_ms = 500;
    uint32_t warmup_ms = 200;
    int repeats = 1;
    double read_pct = 0.0;
    uint64_t batch = 1024;
    uint64_t limit = 0;
    bool csv = false;
    bool json_out = false;

    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--threads") == 0 && i + 1 < argc) {
            nthreads = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--duration-ms") == 0 && i + 1 < argc) {
            duration_ms = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--warmup-ms") == 0 && i + 1 < argc) {
            warmup_ms = (uint32_t)strtoul(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--repeats") == 0 && i + 1 < argc) {
            repeats = atoi(argv[++i]);
        } else if (strcmp(argv[i], "--read-pct") == 0 && i + 1 < argc) {
            read_pct = atof(argv[++i]);
        } else if (strcmp(argv[i], "--batch") == 0 && i + 1 < argc) {
            batch = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--limit") == 0 && i + 1 < argc) {
            limit = strtoull(argv[++i], NULL, 10);
        } else if (strcmp(argv[i], "--csv") == 0) {
            csv = true;
        } else if (strcmp(argv[i], "--json") == 0) {
            json_out = true;
        } else {
            usage(argv[0]);
            return 1;
        }
    }

    if (nthreads < 1 || nthreads > MAX_THREADS) {
        fprintf(stderr, "threads must be in [1, %d]\n", MAX_THREADS);
        return 1;
    }
    if (repeats < 1 || repeats > 31) {
        fprintf(stderr, "repeats must be in [1, 31]\n");
        return 1;
    }

    uint32_t read_threshold = (uint32_t)(read_pct * 100.0 + 0.5);
    if (read_threshold > 10000U) {
        read_threshold = 10000U;
    }

    sample_t samples[31];
    for (int r = 0; r < repeats; r++) {
        samples[r] = run_once(nthreads, duration_ms, warmup_ms, read_threshold, limit, batch);
    }
    qsort(samples, (size_t)repeats, sizeof(sample_t), cmp_sample_mops);
    sample_t med = samples[repeats / 2];

    counter_info_t info = counter_info();
    if (json_out) {
        double sum = 0.0;
        for (int r = 0; r < repeats; r++) {
            sum += samples[r].mops_s;
        }
        double mean = sum / (double)repeats;
        double var = 0.0;
        for (int r = 0; r < repeats; r++) {
            double d = samples[r].mops_s - mean;
            var += d * d;
        }
        double stddev = (repeats > 1) ? sqrt(var / (double)(repeats - 1)) : 0.0;
        double cv_pct = (mean > 0.0) ? (stddev / mean) * 100.0 : 0.0;
        printf("{\"name\":\"%s\",\"os\":\"%s\",\"arch\":\"%s\",\"cache_line_size\":%d,"
               "\"threads\":%d,\"read_pct\":%.2f,\"batch\":%llu,\"limit\":%llu,"
               "\"total_ops\":%llu,\"limit_rejects\":%llu,\"elapsed_ms\":%.2f,"
               "\"mops_s\":%.2f,\"ns_per_op\":%.2f,\"fairness_min_max\":%.3f,"
               "\"min_mops_s\":%.2f,\"max_mops_s\":%.2f,\"cv_pct\":%.2f,\"repeats\":%d,"
               "\"samples_mops_s\":[",
               info.name,
               OS_NAME,
               ARCH_TAG,
               CACHE_LINE_SIZE,
               nthreads,
               read_pct,
               (unsigned long long)batch,
               (unsigned long long)limit,
               (unsigned long long)med.total_ops,
               (unsigned long long)med.limit_rejects,
               med.elapsed_ms,
               med.mops_s,
               med.ns_per_op,
               med.fairness_min_max,
               samples[0].mops_s,
               samples[repeats - 1].mops_s,
               cv_pct,
               repeats);
        for (int r = 0; r < repeats; r++) {
            printf("%s%.2f", (r > 0 ? "," : ""), samples[r].mops_s);
        }
        printf("]}\n");
    } else if (csv) {
        printf("%s,%s,%s,%d,%d,%.2f,%llu,%llu,%.2f,%.2f,%.2f,%.3f\n",
               info.name,
               OS_NAME,
               ARCH_TAG,
               CACHE_LINE_SIZE,
               nthreads,
               read_pct,
               (unsigned long long)batch,
               (unsigned long long)med.total_ops,
               med.elapsed_ms,
               med.mops_s,
               med.ns_per_op,
               med.fairness_min_max);
    } else {
        printf("%-18s os=%-5s arch=%-9s cl=%-3d T=%-2d read=%5.2f%% batch=%-5llu | %8.2f Mops/s | %6.2f ns/op | fair=%.2f\n",
               info.name,
               OS_NAME,
               ARCH_TAG,
               CACHE_LINE_SIZE,
               nthreads,
               read_pct,
               (unsigned long long)batch,
               med.mops_s,
               med.ns_per_op,
               med.fairness_min_max);
    }
    return 0;
}
