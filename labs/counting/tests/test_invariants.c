#include "os_platform.h"
#include <assert.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include "counter.h"

typedef struct {
    int tid;
    uint64_t iters;
    uint64_t ok_adds;
    uint64_t ok_subs;
    _Atomic int *start_flag;
} worker_arg_t;

static void *worker_pure_add(void *arg) {
    worker_arg_t *w = (worker_arg_t *)arg;
    counter_thread_register(w->tid);
    while (!atomic_load_explicit(w->start_flag, memory_order_acquire)) {
        os_cpu_relax();
    }
    uint64_t ok = 0;
    for (uint64_t i = 0; i < w->iters; i++) {
        if (counter_add(1)) {
            ok++;
        }
    }
    w->ok_adds = ok;
    counter_thread_unregister(w->tid);
    return NULL;
}

static void *worker_add_and_sub(void *arg) {
    worker_arg_t *w = (worker_arg_t *)arg;
    counter_thread_register(w->tid);
    while (!atomic_load_explicit(w->start_flag, memory_order_acquire)) {
        os_cpu_relax();
    }
    uint64_t ok_a = 0, ok_s = 0;
    for (uint64_t i = 0; i < w->iters; i++) {
        if (counter_add(3)) {
            ok_a += 3;
        }
        if (counter_sub(1)) {
            ok_s += 1;
        }
        if ((i & 255) == 0) {
            (void)counter_read();
        }
    }
    w->ok_adds = ok_a;
    w->ok_subs = ok_s;
    counter_thread_unregister(w->tid);
    return NULL;
}

static void *worker_drain_sub(void *arg) {
    worker_arg_t *w = (worker_arg_t *)arg;
    counter_thread_register(w->tid);
    while (!atomic_load_explicit(w->start_flag, memory_order_acquire)) {
        os_cpu_relax();
    }
    uint64_t ok = 0;
    for (uint64_t i = 0; i < w->iters; i++) {
        if (counter_sub(1)) {
            ok++;
        }
    }
    w->ok_subs = ok;
    counter_thread_unregister(w->tid);
    return NULL;
}

static void test_pure_add_conservation(int nthreads, uint64_t iters) {
    counter_global_init(0, 256);
    os_thread_t th[MAX_THREADS];
    worker_arg_t args[MAX_THREADS];
    _Atomic int start = 0;

    for (int i = 0; i < nthreads; i++) {
        args[i] = (worker_arg_t){.tid = i, .iters = iters, .start_flag = &start};
        assert(os_thread_create(&th[i], worker_pure_add, &args[i]) == 0);
    }
    atomic_store_explicit(&start, 1, memory_order_release);

    uint64_t total_ok = 0;
    for (int i = 0; i < nthreads; i++) {
        os_thread_join(th[i]);
        total_ok += args[i].ok_adds;
    }

    uint64_t expected = (uint64_t)nthreads * iters;
    uint64_t observed = counter_read();
    if (total_ok != expected || observed != expected) {
        fprintf(stderr, "FAIL pure_add: total_ok=%llu observed=%llu expected=%llu\n",
                (unsigned long long)total_ok,
                (unsigned long long)observed,
                (unsigned long long)expected);
        exit(1);
    }
    counter_global_destroy();
}

static void test_thread_lifecycle_churn(void) {
    counter_global_init(0, 128);
    uint64_t expected_total = 0;
    for (int wave = 0; wave < 5; wave++) {
        int nthreads = 6;
        uint64_t iters = 10000;
        os_thread_t th[6];
        worker_arg_t args[6];
        _Atomic int start = 0;
        for (int i = 0; i < nthreads; i++) {
            args[i] = (worker_arg_t){.tid = i, .iters = iters, .start_flag = &start};
            assert(os_thread_create(&th[i], worker_pure_add, &args[i]) == 0);
        }
        atomic_store_explicit(&start, 1, memory_order_release);
        for (int i = 0; i < nthreads; i++) {
            os_thread_join(th[i]);
            expected_total += args[i].ok_adds;
        }
    }
    uint64_t observed = counter_read();
    if (observed != expected_total) {
        fprintf(stderr, "FAIL lifecycle_churn: observed=%llu expected=%llu\n",
                (unsigned long long)observed,
                (unsigned long long)expected_total);
        exit(1);
    }
    counter_global_destroy();
}

static void test_mixed_add_sub_read(int nthreads, uint64_t iters) {
    counter_global_init(0, 128);
    os_thread_t th[MAX_THREADS];
    worker_arg_t args[MAX_THREADS];
    _Atomic int start = 0;

    for (int i = 0; i < nthreads; i++) {
        args[i] = (worker_arg_t){.tid = i, .iters = iters, .start_flag = &start};
        assert(os_thread_create(&th[i], worker_add_and_sub, &args[i]) == 0);
    }
    atomic_store_explicit(&start, 1, memory_order_release);

    uint64_t total_add = 0, total_sub = 0;
    for (int i = 0; i < nthreads; i++) {
        os_thread_join(th[i]);
        total_add += args[i].ok_adds;
        total_sub += args[i].ok_subs;
    }
    uint64_t observed = counter_read();
    if (total_add < total_sub || observed != total_add - total_sub) {
        fprintf(stderr, "FAIL mixed_add_sub: add=%llu sub=%llu observed=%llu\n",
                (unsigned long long)total_add,
                (unsigned long long)total_sub,
                (unsigned long long)observed);
        exit(1);
    }
    counter_global_destroy();
}

static void test_limit_enforcement(counter_info_t info) {
    if (!info.supports_limit) {
        return;
    }

    const int nthreads = 8;
    const uint64_t limit = 4000;
    const uint64_t attempts_per_thread = 1500;
    const uint64_t batch = 64;

    counter_global_init(limit, batch);
    for (int round = 0; round < 3; round++) {
        os_thread_t th[MAX_THREADS];
        worker_arg_t args[MAX_THREADS];
        _Atomic int start = 0;

        for (int i = 0; i < nthreads; i++) {
            args[i] = (worker_arg_t){
                .tid = i,
                .iters = attempts_per_thread,
                .start_flag = &start,
            };
            assert(os_thread_create(&th[i], worker_pure_add, &args[i]) == 0);
        }
        atomic_store_explicit(&start, 1, memory_order_release);

        uint64_t total_ok = 0;
        for (int i = 0; i < nthreads; i++) {
            os_thread_join(th[i]);
            total_ok += args[i].ok_adds;
        }
        uint64_t observed = counter_read();
        if (total_ok > limit || observed != total_ok) {
            fprintf(stderr, "FAIL limit_fill(round %d): total_ok=%llu observed=%llu limit=%llu\n",
                    round,
                    (unsigned long long)total_ok,
                    (unsigned long long)observed,
                    (unsigned long long)limit);
            exit(1);
        }
        if (info.exact_limit && total_ok != limit) {
            fprintf(stderr, "FAIL exact_limit_fill(round %d): total_ok=%llu expected=%llu\n",
                    round,
                    (unsigned long long)total_ok,
                    (unsigned long long)limit);
            exit(1);
        }

        atomic_store_explicit(&start, 0, memory_order_relaxed);
        for (int i = 0; i < nthreads; i++) {
            args[i] = (worker_arg_t){
                .tid = i,
                .iters = attempts_per_thread,
                .start_flag = &start,
            };
            assert(os_thread_create(&th[i], worker_drain_sub, &args[i]) == 0);
        }
        atomic_store_explicit(&start, 1, memory_order_release);

        uint64_t total_sub = 0;
        for (int i = 0; i < nthreads; i++) {
            os_thread_join(th[i]);
            total_sub += args[i].ok_subs;
        }
        uint64_t after_drain = counter_read();
        if (total_sub > total_ok || after_drain != total_ok - total_sub) {
            fprintf(stderr, "FAIL limit_drain(round %d): total_sub=%llu after=%llu\n",
                    round,
                    (unsigned long long)total_sub,
                    (unsigned long long)after_drain);
            exit(1);
        }
        if (info.exact_limit && after_drain != 0) {
            fprintf(stderr, "FAIL exact_limit_drain(round %d): after_drain=%llu expected=0\n",
                    round,
                    (unsigned long long)after_drain);
            exit(1);
        }
    }
    counter_global_destroy();
}

int main(void) {
    counter_info_t info = counter_info();
    test_pure_add_conservation(8, 50000);
    test_thread_lifecycle_churn();
    test_mixed_add_sub_read(8, 30000);
    test_limit_enforcement(info);
    printf("PASS %-18s (os=%s arch=%s ref=%-18s limit=%d exact=%d cl=%d)\n",
           info.name,
           OS_NAME,
           ARCH_NAME,
           info.perfbook_ref,
           info.supports_limit ? 1 : 0,
           info.exact_limit ? 1 : 0,
           CACHE_LINE_SIZE);
    return 0;
}
