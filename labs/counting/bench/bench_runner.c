#include "os_platform.h"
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

typedef struct {
    int tid;
    int total_threads;
    uint32_t read_threshold; /* out of 10000 */
    _Atomic int *phase;      /* 0=wait, 1=warmup, 2=measure, 3=stop */
    uint64_t ops;
    uint64_t read_sink;
} bench_worker_t;

typedef struct {
    uint64_t total_ops;
    double elapsed_ms;
    double mops_s;
    double ns_per_op;
    double fairness_min_max; /* min(thread_ops) / max(thread_ops), 1.0 = ideal */
} sample_t;

static inline uint32_t xorshift32(uint32_t *state) {
    uint32_t x = *state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return x;
}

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
    if (w->read_threshold == 0) {
        while (atomic_load_explicit(w->phase, memory_order_relaxed) == 2) {
            for (int k = 0; k < 64; k++) {
                counter_add(1);
            }
            ops += 64;
        }
    } else {
        while (atomic_load_explicit(w->phase, memory_order_relaxed) == 2) {
            for (int k = 0; k < 64; k++) {
                uint32_t r = xorshift32(&rng) % 10000U;
                if (r < w->read_threshold) {
                    sink += counter_read();
                } else {
                    counter_add(1);
                }
            }
            ops += 64;
        }
    }

    w->ops = ops;
    w->read_sink = sink;
    counter_thread_unregister(w->tid);
    return NULL;
}

static int cmp_sample_mops(const void *a, const void *b) {
    const sample_t *sa = (const sample_t *)a;
    const sample_t *sb = (const sample_t *)b;
    if (sa->mops_s < sb->mops_s) return -1;
    if (sa->mops_s > sb->mops_s) return 1;
    return 0;
}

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
    uint64_t total_sink = 0;
    uint64_t min_ops = UINT64_MAX;
    uint64_t max_ops = 0;
    for (int i = 0; i < nthreads; i++) {
        os_thread_join(th[i]);
        total_ops += workers[i].ops;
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
        .elapsed_ms = elapsed_s * 1000.0,
        .mops_s = ((double)total_ops / elapsed_s) / 1e6,
        .ns_per_op = ((double)(t1 - t0) * (double)nthreads) / (double)(total_ops ? total_ops : 1),
        .fairness_min_max = max_ops ? ((double)min_ops / (double)max_ops) : 1.0,
    };
}

static void usage(const char *prog) {
    fprintf(stderr,
            "Usage: %s [--threads N] [--duration-ms MS] [--warmup-ms MS] "
            "[--repeats R] [--read-pct P] [--batch B] [--limit L] [--csv]\n",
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
    if (csv) {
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
