/*
 * 并行计数器正确性与不变量压测套件。
 * 覆盖四类核心性质及全部已确认缺陷的回归检查：
 *   1. 多线程纯写守恒性（无丢更新）；
 *   2. 多波次线程动态启停归并（防退出丢数）；
 *   3. 混合加减与并发读一致性；
 *   4. 限额类实现多轮冲顶/抽干的上下界不变量（重点压测 ARM64 弱内存序窃取路径）；
 *   5. 槽位边界校验、重复注册/跨线程注销/跨纪元防护、128 条带不混叠与无幽灵计数；
 *   6. POSIX os_sleep_ms EINTR 续睡、06_lim_sig 信号恢复/阻塞与静默退出防死锁、
 *      08_lim_membarrier 运行期失败 fail-closed 防腐化。
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if OS_POSIX
#include <signal.h>
#include <sys/wait.h>
#endif

#if OS_LINUX && !defined(__SANITIZE_THREAD__)
#include <linux/filter.h>
#include <linux/seccomp.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#ifndef SYS_membarrier
#if ARCH_X86_64
#define SYS_membarrier 324
#elif ARCH_ARM64
#define SYS_membarrier 283
#endif
#endif
#ifndef MEMBARRIER_CMD_PRIVATE_EXPEDITED
#define MEMBARRIER_CMD_PRIVATE_EXPEDITED 8
#endif
#endif

#include "counter.h"

/* 线程创建不得置于 assert() 内，确保 -DNDEBUG 构建仍严格创建并校验工作线程。 */
static void must_create_thread(os_thread_t* t, os_thread_fn_t fn, void* arg) {
    int rc = os_thread_create(t, fn, arg);
    if (rc != 0) {
        fprintf(stderr, "FAIL os_thread_create: rc=%d\n", rc);
        exit(1);
    }
}

/* 压测工作线程上下文：start_flag 充当起跑发令栅栏，放大并发撞车概率。 */
typedef struct {
    int tid;
    uint64_t iters;
    uint64_t ok_adds;
    uint64_t ok_subs;
    _Atomic int* start_flag;
} worker_arg_t;

/* 纯加压测工作线程：累计返回 true 的成功次数，用于校验总守恒与上限不越界。 */
static void* worker_pure_add(void* arg) {
    worker_arg_t* w = (worker_arg_t*)arg;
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

/* 混合加减并周期性穿插 counter_read()，验证并发读不破坏写路径守恒性。 */
static void* worker_add_and_sub(void* arg) {
    worker_arg_t* w = (worker_arg_t*)arg;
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

/* 抽干压测工作线程：持续尝试减 1，用于验证精确下界 0 与防下溢。 */
static void* worker_drain_sub(void* arg) {
    worker_arg_t* w = (worker_arg_t*)arg;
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

/* 验证无上限场景下多线程高并发 counter_add() 最终精确守恒。 */
static void test_pure_add_conservation(int nthreads, uint64_t iters) {
    counter_global_init(0, 256);
    os_thread_t th[MAX_THREADS];
    worker_arg_t args[MAX_THREADS];
    _Atomic int start = 0;

    for (int i = 0; i < nthreads; i++) {
        args[i] = (worker_arg_t) {.tid = i, .iters = iters, .start_flag = &start};
        must_create_thread(&th[i], worker_pure_add, &args[i]);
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
                (unsigned long long)total_ok, (unsigned long long)observed,
                (unsigned long long)expected);
        exit(1);
    }
    counter_global_destroy();
}

/* 模拟 5 波次线程重复复用相同 tid 并退出，检验 unregister 折叠不丢数也不重复计数。 */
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
            args[i] = (worker_arg_t) {.tid = i, .iters = iters, .start_flag = &start};
            must_create_thread(&th[i], worker_pure_add, &args[i]);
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
                (unsigned long long)observed, (unsigned long long)expected_total);
        exit(1);
    }
    counter_global_destroy();
}

/* 验证并发 add/sub/read 混合执行后，最终读值严格等于 total_add - total_sub。 */
static void test_mixed_add_sub_read(int nthreads, uint64_t iters) {
    counter_global_init(0, 128);
    os_thread_t th[MAX_THREADS];
    worker_arg_t args[MAX_THREADS];
    _Atomic int start = 0;

    for (int i = 0; i < nthreads; i++) {
        args[i] = (worker_arg_t) {.tid = i, .iters = iters, .start_flag = &start};
        must_create_thread(&th[i], worker_add_and_sub, &args[i]);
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
                (unsigned long long)total_add, (unsigned long long)total_sub,
                (unsigned long long)observed);
        exit(1);
    }
    counter_global_destroy();
}

/*
 * 紧边界上下界压测：8 线程以 12000 次尝试冲击 limit=4000（batch=64），随后再抽干至 0，
 * 连续 3 轮强迫高频触发 05_lim_atomic 的 swpal 窃取与 06_lim_sig 的 SIGUSR1 窃取。
 *   - 所有 supports_limit 实现必须满足：永不超限（total_ok <= limit）且永不下溢；
 *   - exact_limit 实现还必须满足：每轮精确填满至 limit 且精确抽干至 0。
 */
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
            args[i] = (worker_arg_t) {
                    .tid = i,
                    .iters = attempts_per_thread,
                    .start_flag = &start,
            };
            must_create_thread(&th[i], worker_pure_add, &args[i]);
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
                    round, (unsigned long long)total_ok, (unsigned long long)observed,
                    (unsigned long long)limit);
            exit(1);
        }
        if (info.exact_limit && total_ok != limit) {
            fprintf(stderr, "FAIL exact_limit_fill(round %d): total_ok=%llu expected=%llu\n", round,
                    (unsigned long long)total_ok, (unsigned long long)limit);
            exit(1);
        }

        atomic_store_explicit(&start, 0, memory_order_relaxed);
        for (int i = 0; i < nthreads; i++) {
            args[i] = (worker_arg_t) {
                    .tid = i,
                    .iters = attempts_per_thread,
                    .start_flag = &start,
            };
            must_create_thread(&th[i], worker_drain_sub, &args[i]);
        }
        atomic_store_explicit(&start, 1, memory_order_release);

        uint64_t total_sub = 0;
        for (int i = 0; i < nthreads; i++) {
            os_thread_join(th[i]);
            total_sub += args[i].ok_subs;
        }
        uint64_t after_drain = counter_read();
        if (total_sub > total_ok || after_drain != total_ok - total_sub) {
            fprintf(stderr, "FAIL limit_drain(round %d): total_sub=%llu after=%llu\n", round,
                    (unsigned long long)total_sub, (unsigned long long)after_drain);
            exit(1);
        }
        if (info.exact_limit && after_drain != 0) {
            fprintf(stderr, "FAIL exact_limit_drain(round %d): after_drain=%llu expected=0\n",
                    round, (unsigned long long)after_drain);
            exit(1);
        }
    }
    counter_global_destroy();
}

/* =========================================================================
 * 回归测试：Bug 3 / Bug 4 / Bug 7 / Bug 8（槽位边界、归属、跨纪元与 128 条带）
 * ========================================================================= */

typedef struct {
    int tid;
    uint64_t add_a;
    uint64_t add_b;
    bool do_sub;
    bool op_ok;
    _Atomic int phase;
} slot_guard_ctx_t;

static void* worker_hold_slot(void* arg) {
    slot_guard_ctx_t* c = (slot_guard_ctx_t*)arg;
    counter_thread_register(c->tid);
    if (c->add_a > 0 && !counter_add(c->add_a)) {
        fprintf(stderr, "FAIL hold_slot: initial add(%llu) failed\n", (unsigned long long)c->add_a);
        exit(1);
    }
    if (c->add_b > 0 && !counter_add(c->add_b)) {
        fprintf(stderr, "FAIL hold_slot: second add(%llu) failed\n", (unsigned long long)c->add_b);
        exit(1);
    }
    atomic_store_explicit(&c->phase, 1, memory_order_release);
    while (atomic_load_explicit(&c->phase, memory_order_acquire) < 2) {
        os_thread_yield();
    }
    if (c->do_sub) {
        c->op_ok = counter_sub(1);
    } else if (c->add_a == 0 && c->add_b == 0) {
        c->op_ok = counter_add(1);
    }
    atomic_store_explicit(&c->phase, 3, memory_order_release);
    while (atomic_load_explicit(&c->phase, memory_order_acquire) < 4) {
        os_thread_yield();
    }
    counter_thread_unregister(c->tid);
    return NULL;
}

typedef struct {
    int tid;
    bool do_register;
    bool do_add;
    bool add_ok;
    bool do_unregister;
} intruder_ctx_t;

static void* worker_intruder(void* arg) {
    intruder_ctx_t* c = (intruder_ctx_t*)arg;
    if (c->do_register) {
        counter_thread_register(c->tid);
    }
    if (c->do_add) {
        c->add_ok = counter_add(5);
    }
    if (c->do_unregister) {
        counter_thread_unregister(c->tid);
    }
    return NULL;
}

typedef struct {
    int tid;
    uint64_t attempts;
    uint64_t ok;
} filler_ctx_t;

static void* worker_fill(void* arg) {
    filler_ctx_t* f = (filler_ctx_t*)arg;
    counter_thread_register(f->tid);
    uint64_t ok = 0;
    for (uint64_t i = 0; i < f->attempts; i++) {
        if (counter_add(1)) {
            ok++;
        } else {
            break;
        }
    }
    f->ok = ok;
    counter_thread_unregister(f->tid);
    return NULL;
}

/* Bug 3：同线程/跨线程重复注册活跃槽位不得丢数或泄漏预留额度。 */
static void test_duplicate_register_guard(counter_info_t info) {
    const bool is_slot_based = (strcmp(info.name, "01_atomic") != 0);
    const uint64_t limit = info.supports_limit ? 100 : 0;

    /* 1. 同线程幂等重复注册 */
    counter_global_init(limit, 64);
    counter_thread_register(0);
    if (!counter_add(1) || !counter_add(10)) {
        fprintf(stderr, "FAIL dup_reg same-thread: initial adds failed\n");
        exit(1);
    }
    counter_thread_register(0);
    uint64_t after_dup = counter_read();
    counter_thread_unregister(0);
    uint64_t after_unreg = counter_read();
    if (after_dup != 11 || after_unreg != 11) {
        fprintf(stderr, "FAIL dup_reg same-thread: after_dup=%llu after_unreg=%llu expected=11\n",
                (unsigned long long)after_dup, (unsigned long long)after_unreg);
        exit(1);
    }
    if (info.supports_limit) {
        os_thread_t th;
        filler_ctx_t f = {.tid = 1, .attempts = 200, .ok = 0};
        must_create_thread(&th, worker_fill, &f);
        os_thread_join(th);
        uint64_t final_v = counter_read();
        if (final_v != limit) {
            fprintf(stderr, "FAIL dup_reg same-thread reserve leak: final=%llu limit=%llu\n",
                    (unsigned long long)final_v, (unsigned long long)limit);
            exit(1);
        }
    }
    counter_global_destroy();

    /* 2. 跨线程重复注册活跃槽位（含 limit=3, batch=2 最小预留泄漏模型） */
    counter_global_init(limit, 64);
    slot_guard_ctx_t owner = {.tid = 0, .add_a = 1, .add_b = 10, .do_sub = false, .phase = 0};
    os_thread_t t1, t2;
    must_create_thread(&t1, worker_hold_slot, &owner);
    while (atomic_load_explicit(&owner.phase, memory_order_acquire) < 1) {
        os_thread_yield();
    }

    intruder_ctx_t intr = {
            .tid = 0, .do_register = true, .do_add = true, .add_ok = false, .do_unregister = true};
    must_create_thread(&t2, worker_intruder, &intr);
    os_thread_join(t2);

    atomic_store_explicit(&owner.phase, 2, memory_order_release);
    while (atomic_load_explicit(&owner.phase, memory_order_acquire) < 3) {
        os_thread_yield();
    }
    atomic_store_explicit(&owner.phase, 4, memory_order_release);
    os_thread_join(t1);

    uint64_t expected = 11 + (intr.add_ok ? 5 : 0);
    uint64_t obs = counter_read();
    if ((is_slot_based && intr.add_ok) || obs != expected) {
        fprintf(stderr, "FAIL dup_reg cross-thread: add_ok=%d obs=%llu expected=%llu\n",
                intr.add_ok ? 1 : 0, (unsigned long long)obs, (unsigned long long)expected);
        exit(1);
    }
    if (info.supports_limit) {
        os_thread_t t3;
        filler_ctx_t f = {.tid = 1, .attempts = 200, .ok = 0};
        must_create_thread(&t3, worker_fill, &f);
        os_thread_join(t3);
        uint64_t final_v = counter_read();
        if (final_v != limit) {
            fprintf(stderr, "FAIL dup_reg cross-thread reserve leak: final=%llu limit=%llu\n",
                    (unsigned long long)final_v, (unsigned long long)limit);
            exit(1);
        }
    }
    counter_global_destroy();
}

/* Bug 4：跨线程注销他人槽位以及 counter_global_init() 后的陈旧 TLS 不得孤立计数或泄漏预留。 */
static void test_cross_unreg_and_stale_epoch(counter_info_t info) {
    const bool is_slot_based = (strcmp(info.name, "01_atomic") != 0);
    const uint64_t limit = info.supports_limit ? 10 : 0;

    /* 1. 跨线程 unregister(0) 后，原持有者继续 add(1) 仍计入且不泄漏预留 */
    counter_global_init(limit, 8);
    slot_guard_ctx_t owner = {.tid = 0, .add_a = 0, .add_b = 0, .do_sub = false, .phase = 0};
    os_thread_t t1, t2, t3;
    must_create_thread(&t1, worker_hold_slot, &owner);
    while (atomic_load_explicit(&owner.phase, memory_order_acquire) < 1) {
        os_thread_yield();
    }
    intruder_ctx_t intr = {
            .tid = 0, .do_register = false, .do_add = false, .add_ok = false, .do_unregister = true};
    must_create_thread(&t2, worker_intruder, &intr);
    os_thread_join(t2);

    atomic_store_explicit(&owner.phase, 2, memory_order_release);
    while (atomic_load_explicit(&owner.phase, memory_order_acquire) < 3) {
        os_thread_yield();
    }
    uint64_t r1 = counter_read();
    atomic_store_explicit(&owner.phase, 4, memory_order_release);
    os_thread_join(t1);
    uint64_t r2 = counter_read();
    if (!owner.op_ok || r1 != 1 || r2 != 1) {
        fprintf(stderr, "FAIL cross_unreg add: op_ok=%d r1=%llu r2=%llu\n", owner.op_ok ? 1 : 0,
                (unsigned long long)r1, (unsigned long long)r2);
        exit(1);
    }
    if (info.supports_limit) {
        filler_ctx_t f = {.tid = 1, .attempts = 20, .ok = 0};
        must_create_thread(&t3, worker_fill, &f);
        os_thread_join(t3);
        if (counter_read() != limit || f.ok != 9) {
            fprintf(stderr, "FAIL cross_unreg add reserve: f.ok=%llu read=%llu\n",
                    (unsigned long long)f.ok, (unsigned long long)counter_read());
            exit(1);
        }
    }
    counter_global_destroy();

    /* 2. 跨线程 unregister(0) 后，原持有者继续 sub(1) 仍计入且不泄漏预留 */
    counter_global_init(limit, 8);
    filler_ctx_t seed = {.tid = 1, .attempts = 5, .ok = 0};
    must_create_thread(&t3, worker_fill, &seed);
    os_thread_join(t3);

    slot_guard_ctx_t owner_sub = {.tid = 0, .add_a = 0, .add_b = 0, .do_sub = true, .phase = 0};
    must_create_thread(&t1, worker_hold_slot, &owner_sub);
    while (atomic_load_explicit(&owner_sub.phase, memory_order_acquire) < 1) {
        os_thread_yield();
    }
    must_create_thread(&t2, worker_intruder, &intr);
    os_thread_join(t2);

    atomic_store_explicit(&owner_sub.phase, 2, memory_order_release);
    while (atomic_load_explicit(&owner_sub.phase, memory_order_acquire) < 3) {
        os_thread_yield();
    }
    uint64_t rs1 = counter_read();
    atomic_store_explicit(&owner_sub.phase, 4, memory_order_release);
    os_thread_join(t1);
    uint64_t rs2 = counter_read();
    if (!owner_sub.op_ok || rs1 != 4 || rs2 != 4) {
        fprintf(stderr, "FAIL cross_unreg sub: op_ok=%d rs1=%llu rs2=%llu\n",
                owner_sub.op_ok ? 1 : 0, (unsigned long long)rs1, (unsigned long long)rs2);
        exit(1);
    }
    if (info.supports_limit) {
        filler_ctx_t f = {.tid = 1, .attempts = 20, .ok = 0};
        must_create_thread(&t3, worker_fill, &f);
        os_thread_join(t3);
        if (counter_read() != limit || f.ok != 6) {
            fprintf(stderr, "FAIL cross_unreg sub reserve: f.ok=%llu read=%llu\n",
                    (unsigned long long)f.ok, (unsigned long long)counter_read());
            exit(1);
        }
    }
    counter_global_destroy();

    /* 3. counter_global_init() 重置后，旧线程持有陈旧 tl_tid 调用 add(1) 必须被拒绝且不泄漏 */
    counter_global_init(limit, 8);
    slot_guard_ctx_t stale = {.tid = 0, .add_a = 0, .add_b = 0, .do_sub = false, .phase = 0};
    must_create_thread(&t1, worker_hold_slot, &stale);
    while (atomic_load_explicit(&stale.phase, memory_order_acquire) < 1) {
        os_thread_yield();
    }
    counter_global_init(limit, 8);
    atomic_store_explicit(&stale.phase, 2, memory_order_release);
    while (atomic_load_explicit(&stale.phase, memory_order_acquire) < 3) {
        os_thread_yield();
    }
    uint64_t r_stale = counter_read();
    atomic_store_explicit(&stale.phase, 4, memory_order_release);
    os_thread_join(t1);

    uint64_t expected_stale = stale.op_ok ? 1 : 0;
    if ((is_slot_based && stale.op_ok) || r_stale != expected_stale) {
        fprintf(stderr, "FAIL stale_epoch: op_ok=%d read=%llu expected=%llu\n",
                stale.op_ok ? 1 : 0, (unsigned long long)r_stale,
                (unsigned long long)expected_stale);
        exit(1);
    }
    if (info.supports_limit) {
        filler_ctx_t f = {.tid = 1, .attempts = 20, .ok = 0};
        must_create_thread(&t3, worker_fill, &f);
        os_thread_join(t3);
        if (counter_read() != limit) {
            fprintf(stderr, "FAIL stale_epoch reserve leak: read=%llu limit=%llu\n",
                    (unsigned long long)counter_read(), (unsigned long long)limit);
            exit(1);
        }
    }
    counter_global_destroy();
}

/* Bug 7 & Bug 8：越界 tid、未注册/已注销调用安全拒绝；高 tid（>=64）与 128 线程无混叠/无幽灵计数。 */
static void test_bounds_and_high_tid_stripes(counter_info_t info) {
    const bool is_slot_based = (strcmp(info.name, "01_atomic") != 0);

    /* 1. 未注册、已注销与越界 tid 均不得越界访存或破坏已有计数 */
    counter_global_init(1000, 64);
    bool unreg_add = counter_add(1);
    bool unreg_sub = counter_sub(1);
    if (is_slot_based && (unreg_add || unreg_sub || counter_read() != 0)) {
        fprintf(stderr, "FAIL bounds unregistered: add=%d sub=%d read=%llu\n", unreg_add ? 1 : 0,
                unreg_sub ? 1 : 0, (unsigned long long)counter_read());
        exit(1);
    }

    /* 即使后续有其他线程注册 tid=0，也不得浮现未注册写入的幽灵计数（Bug 8 Case 1） */
    counter_thread_register(0);
    if (is_slot_based && counter_read() != 0) {
        fprintf(stderr, "FAIL phantom count after register(0): read=%llu\n",
                (unsigned long long)counter_read());
        exit(1);
    }
    if (!counter_add(10)) {
        fprintf(stderr, "FAIL bounds valid add(10)\n");
        exit(1);
    }
    counter_thread_unregister(0);

    bool post_sub = counter_sub(1);
    counter_thread_register(-1);
    counter_thread_register(MAX_THREADS);
    counter_thread_register(1000000);
    bool oob_add = counter_add(42);
    counter_thread_unregister(-1);
    counter_thread_unregister(MAX_THREADS);
    counter_thread_unregister(1000000);

    uint64_t after_oob = counter_read();
    if (is_slot_based && (post_sub || oob_add || after_oob != 10)) {
        fprintf(stderr, "FAIL bounds oob: post_sub=%d oob_add=%d read=%llu expected=10\n",
                post_sub ? 1 : 0, oob_add ? 1 : 0, (unsigned long long)after_oob);
        exit(1);
    }
    counter_global_destroy();

    /* 2. 高 tid（0, 64, MAX_THREADS - 1）并发守恒，覆盖 07_striped 128 条带范围 */
    counter_global_init(0, 128);
    const int tids[3] = {0, 64, MAX_THREADS - 1};
    os_thread_t th[3];
    worker_arg_t args[3];
    _Atomic int start = 0;
    for (int i = 0; i < 3; i++) {
        args[i] = (worker_arg_t) {.tid = tids[i], .iters = 10000, .start_flag = &start};
        must_create_thread(&th[i], worker_pure_add, &args[i]);
    }
    atomic_store_explicit(&start, 1, memory_order_release);
    uint64_t total = 0;
    for (int i = 0; i < 3; i++) {
        os_thread_join(th[i]);
        total += args[i].ok_adds;
    }
    if (total != 30000 || counter_read() != 30000) {
        fprintf(stderr, "FAIL high_tid_stripes: total=%llu read=%llu\n", (unsigned long long)total,
                (unsigned long long)counter_read());
        exit(1);
    }
    counter_global_destroy();
}

/* =========================================================================
 * 回归测试：Bug 9（POSIX os_sleep_ms EINTR 续睡）与 Bug 1/5（06_lim_sig）
 * ========================================================================= */

#if OS_POSIX
typedef struct {
    _Atomic int ready;
    _Atomic int thief_done;
    double elapsed_ms;
    int post_errno;
} sleep_eintr_ctx_t;

static void* worker_sleep_during_theft(void* arg) {
    sleep_eintr_ctx_t* c = (sleep_eintr_ctx_t*)arg;
    counter_thread_register(0);
    if (!counter_add(1)) {
        fprintf(stderr, "FAIL sleep_eintr: initial add failed\n");
        exit(1);
    }
    atomic_store_explicit(&c->ready, 1, memory_order_release);
    errno = 0;
    uint64_t t0 = os_monotonic_ns();
    os_sleep_ms(80);
    uint64_t t1 = os_monotonic_ns();
    c->post_errno = errno;
    c->elapsed_ms = (double)(t1 - t0) / 1e6;
    while (!atomic_load_explicit(&c->thief_done, memory_order_acquire)) {
        os_thread_yield();
    }
    counter_thread_unregister(0);
    return NULL;
}

static void* worker_theft_trigger(void* arg) {
    sleep_eintr_ctx_t* c = (sleep_eintr_ctx_t*)arg;
    counter_thread_register(1);
    while (!atomic_load_explicit(&c->ready, memory_order_acquire)) {
        os_thread_yield();
    }
    for (uint64_t i = 0; i < 20050; i++) {
        (void)counter_add(1);
    }
    atomic_store_explicit(&c->thief_done, 1, memory_order_release);
    counter_thread_unregister(1);
    return NULL;
}

/* Bug 9：并发 SIGUSR1 窃取期间，POSIX os_sleep_ms(80) 不得因 EINTR 提前返回或污染 errno。 */
static void test_posix_sleep_eintr(counter_info_t info) {
    if (strcmp(info.name, "06_lim_sig") != 0) {
        return;
    }
    counter_global_init(20000, 64);
    sleep_eintr_ctx_t ctx = {.ready = 0, .thief_done = 0, .elapsed_ms = 0.0, .post_errno = -1};
    os_thread_t t0, t1;
    must_create_thread(&t0, worker_sleep_during_theft, &ctx);
    must_create_thread(&t1, worker_theft_trigger, &ctx);
    os_thread_join(t0);
    os_thread_join(t1);
    uint64_t v = counter_read();
    counter_global_destroy();

    if (ctx.elapsed_ms < 60.0 || ctx.post_errno != 0 || v != 20000) {
        fprintf(stderr, "FAIL sleep_eintr: elapsed_ms=%.2f errno=%d count=%llu\n", ctx.elapsed_ms,
                ctx.post_errno, (unsigned long long)v);
        exit(1);
    }
}

static volatile sig_atomic_t g_test_app_sigusr1_hits = 0;

static void test_app_sigusr1_handler(int sig) {
    (void)sig;
    g_test_app_sigusr1_hits++;
}

typedef struct {
    bool mask_after_register;
    bool exit_silently;
    _Atomic int ready;
    _Atomic int stop;
} sig_victim_ctx_t;

static void* worker_sig_victim(void* arg) {
    sig_victim_ctx_t* c = (sig_victim_ctx_t*)arg;
    counter_thread_register(0);
    if (!counter_add(1)) {
        fprintf(stderr, "FAIL sig_victim: initial add(1) failed\n");
        exit(1);
    }
    if (c->mask_after_register) {
        sigset_t blk;
        sigemptyset(&blk);
        sigaddset(&blk, SIGUSR1);
        (void)pthread_sigmask(SIG_BLOCK, &blk, NULL);
    }
    atomic_store_explicit(&c->ready, 1, memory_order_release);
    if (c->exit_silently) {
        return NULL; /* 故意跳过 counter_thread_unregister(0) */
    }
    while (!atomic_load_explicit(&c->stop, memory_order_acquire)) {
        os_thread_yield();
    }
    counter_thread_unregister(0);
    return NULL;
}

typedef struct {
    uint64_t delta;
    bool ok;
} sig_flusher_ctx_t;

static void* worker_sig_flusher(void* arg) {
    sig_flusher_ctx_t* c = (sig_flusher_ctx_t*)arg;
    counter_thread_register(1);
    c->ok = counter_add(c->delta);
    counter_thread_unregister(1);
    return NULL;
}

/* Bug 1 & Bug 5：06_lim_sig 的信号处理器恢复、继承屏蔽 SIGUSR1、注册后屏蔽防死锁与静默退出回收。 */
static void test_lim_sig_safety(counter_info_t info) {
    if (strcmp(info.name, "06_lim_sig") != 0) {
        return;
    }

    /* 1. Bug 5：保存并恢复自定义 SIGUSR1 处理器与 SIG_DFL，重复 init 不覆盖原始处理器 */
    struct sigaction orig_sa;
    memset(&orig_sa, 0, sizeof(orig_sa));
    if (sigaction(SIGUSR1, NULL, &orig_sa) != 0) {
        perror("sigaction query");
        exit(1);
    }

    g_test_app_sigusr1_hits = 0;
    struct sigaction app_sa;
    memset(&app_sa, 0, sizeof(app_sa));
    app_sa.sa_handler = test_app_sigusr1_handler;
    sigemptyset(&app_sa.sa_mask);
    app_sa.sa_flags = SA_RESTART;
    if (sigaction(SIGUSR1, &app_sa, NULL) != 0) {
        perror("sigaction install app_sa");
        exit(1);
    }
    if (raise(SIGUSR1) != 0 || g_test_app_sigusr1_hits != 1) {
        fprintf(stderr, "FAIL sig_restore pre-check\n");
        exit(1);
    }

    counter_global_init(64, 16);
    counter_global_init(64, 16); /* 二次 init 不得覆写 g_prev_sigusr1 */
    counter_global_destroy();

    struct sigaction after_sa;
    memset(&after_sa, 0, sizeof(after_sa));
    if (sigaction(SIGUSR1, NULL, &after_sa) != 0 ||
        after_sa.sa_handler != test_app_sigusr1_handler) {
        fprintf(stderr, "FAIL sig_restore custom handler not restored\n");
        exit(1);
    }
    if (raise(SIGUSR1) != 0 || g_test_app_sigusr1_hits != 2) {
        fprintf(stderr, "FAIL sig_restore post-destroy signal swallowed (hits=%d)\n",
                (int)g_test_app_sigusr1_hits);
        exit(1);
    }

    struct sigaction dfl_sa;
    memset(&dfl_sa, 0, sizeof(dfl_sa));
    dfl_sa.sa_handler = SIG_DFL;
    sigemptyset(&dfl_sa.sa_mask);
    if (sigaction(SIGUSR1, &dfl_sa, NULL) != 0) {
        perror("sigaction install SIG_DFL");
        exit(1);
    }
    counter_global_init(64, 16);
    counter_global_destroy();
    memset(&after_sa, 0, sizeof(after_sa));
    if (sigaction(SIGUSR1, NULL, &after_sa) != 0 || after_sa.sa_handler != SIG_DFL) {
        fprintf(stderr, "FAIL sig_restore SIG_DFL not restored\n");
        exit(1);
    }
    (void)sigaction(SIGUSR1, &orig_sa, NULL);

    /* 2. Bug 1A-1：主线程阻塞 SIGUSR1 后派生工作线程，注册时自动解除阻塞，窃取成功 */
    sigset_t blk, oldmask;
    sigemptyset(&blk);
    sigaddset(&blk, SIGUSR1);
    if (pthread_sigmask(SIG_BLOCK, &blk, &oldmask) != 0) {
        perror("pthread_sigmask");
        exit(1);
    }
    counter_global_init(100, 32);
    sig_victim_ctx_t v1 = {
            .mask_after_register = false, .exit_silently = false, .ready = 0, .stop = 0};
    os_thread_t t1, t2;
    must_create_thread(&t1, worker_sig_victim, &v1);
    while (!atomic_load_explicit(&v1.ready, memory_order_acquire)) {
        os_thread_yield();
    }
    (void)pthread_sigmask(SIG_SETMASK, &oldmask, NULL);

    sig_flusher_ctx_t f1 = {.delta = 70, .ok = false};
    must_create_thread(&t2, worker_sig_flusher, &f1);
    os_thread_join(t2);
    uint64_t r1 = counter_read();
    atomic_store_explicit(&v1.stop, 1, memory_order_release);
    os_thread_join(t1);
    counter_global_destroy();
    if (!f1.ok || r1 != 71) {
        fprintf(stderr, "FAIL sig_inherited_mask: ok=%d read=%llu expected=71\n", f1.ok ? 1 : 0,
                (unsigned long long)r1);
        exit(1);
    }

    /* 3. Bug 1A-2：线程在注册后主动屏蔽 SIGUSR1，慢路径超时撤销窃取而不死锁全局锁 */
    counter_global_init(100, 32);
    sig_victim_ctx_t v2 = {
            .mask_after_register = true, .exit_silently = false, .ready = 0, .stop = 0};
    must_create_thread(&t1, worker_sig_victim, &v2);
    while (!atomic_load_explicit(&v2.ready, memory_order_acquire)) {
        os_thread_yield();
    }
    sig_flusher_ctx_t f2 = {.delta = 70, .ok = false};
    must_create_thread(&t2, worker_sig_flusher, &f2);
    os_thread_join(t2); /* 若死锁将永不返回 */
    uint64_t r2 = counter_read();
    atomic_store_explicit(&v2.stop, 1, memory_order_release);
    os_thread_join(t1);

    /* 屏蔽线程注销后，剩余全部 99 容量必须可精确分配（无预留泄漏） */
    sig_flusher_ctx_t f2_after = {.delta = 99, .ok = false};
    must_create_thread(&t2, worker_sig_flusher, &f2_after);
    os_thread_join(t2);
    uint64_t r2_final = counter_read();
    counter_global_destroy();
    if (f2.ok || r2 != 1 || !f2_after.ok || r2_final != 100) {
        fprintf(stderr,
                "FAIL sig_post_reg_mask: f2.ok=%d r2=%llu f2_after.ok=%d r2_final=%llu\n",
                f2.ok ? 1 : 0, (unsigned long long)r2, f2_after.ok ? 1 : 0,
                (unsigned long long)r2_final);
        exit(1);
    }

    /* 4. Bug 1B：线程未调用 unregister 静默退出后，槽位与预留必须被完整回收且不死锁 */
    counter_global_init(100, 32);
    sig_victim_ctx_t v3 = {
            .mask_after_register = false, .exit_silently = true, .ready = 0, .stop = 0};
    must_create_thread(&t1, worker_sig_victim, &v3);
    os_thread_join(t1);

    sig_flusher_ctx_t f3 = {.delta = 99, .ok = false};
    must_create_thread(&t2, worker_sig_flusher, &f3);
    os_thread_join(t2);
    uint64_t r3 = counter_read();
    counter_global_destroy();
    if (!f3.ok || r3 != 100) {
        fprintf(stderr, "FAIL sig_silent_exit: ok=%d read=%llu expected=100\n", f3.ok ? 1 : 0,
                (unsigned long long)r3);
        exit(1);
    }
}
#endif

#if OS_LINUX && !defined(__SANITIZE_THREAD__) && defined(SYS_membarrier)
static int install_seccomp_deny_membarrier(void) {
    struct sock_filter filter[] = {
            BPF_STMT(BPF_LD | BPF_W | BPF_ABS, (unsigned int)offsetof(struct seccomp_data, nr)),
            BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, (uint32_t)SYS_membarrier, 0, 1),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ERRNO | (EPERM & SECCOMP_RET_DATA)),
            BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW),
    };
    struct sock_fprog prog = {
            .len = (unsigned short)(sizeof(filter) / sizeof(filter[0])),
            .filter = filter,
    };
    if (prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0) {
        return -1;
    }
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &prog) != 0) {
        return -1;
    }
    return 0;
}

typedef struct {
    _Atomic int ready;
    _Atomic int stop;
} mb_holder_ctx_t;

static void* worker_mb_holder(void* arg) {
    mb_holder_ctx_t* c = (mb_holder_ctx_t*)arg;
    counter_thread_register(0);
    (void)counter_add(1);
    atomic_store_explicit(&c->ready, 1, memory_order_release);
    while (!atomic_load_explicit(&c->stop, memory_order_acquire)) {
        os_thread_yield();
    }
    counter_thread_unregister(0);
    return NULL;
}

/* Bug 2：08_lim_membarrier 初始化前被拒时安全回退；初始化后运行期被拒时 fail-closed 中止。 */
static void test_membarrier_failure_handling(counter_info_t info) {
    if (strcmp(info.name, "08_lim_membarrier") != 0) {
        return;
    }

    /* Sub-test A：init 前拒绝 SYS_membarrier -> 自动回退到对称 seq_cst 屏障，精确上限仍通过 */
    pid_t pid_a = fork();
    if (pid_a == 0) {
        if (install_seccomp_deny_membarrier() != 0) {
            _exit(0); /* 受限容器不支持 seccomp 时安全跳过 */
        }
        counter_global_init(100, 32);
        os_thread_t th[2];
        worker_arg_t args[2];
        _Atomic int start = 0;
        for (int i = 0; i < 2; i++) {
            args[i] = (worker_arg_t) {.tid = i, .iters = 100, .start_flag = &start};
            must_create_thread(&th[i], worker_pure_add, &args[i]);
        }
        atomic_store_explicit(&start, 1, memory_order_release);
        uint64_t total_ok = 0;
        for (int i = 0; i < 2; i++) {
            os_thread_join(th[i]);
            total_ok += args[i].ok_adds;
        }
        uint64_t obs = counter_read();
        counter_global_destroy();
        _exit((total_ok == 100 && obs == 100) ? 0 : 1);
    }
    if (pid_a > 0) {
        int st = 0;
        (void)waitpid(pid_a, &st, 0);
        if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) {
            fprintf(stderr, "FAIL membarrier pre-init fallback: status=0x%x\n", st);
            exit(1);
        }
    }

    /* Sub-test B：init 注册成功后再拒绝 SYS_membarrier -> 慢路径 fail-closed (SIGABRT) */
    pid_t pid_b = fork();
    if (pid_b == 0) {
        /* 重定向子进程 stderr，避免预期中的 FATAL 诊断信息干扰正常测试输出。 */
        FILE* devnull = freopen("/dev/null", "w", stderr);
        (void)devnull;
        counter_global_init(100, 32);
        if (syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0) != 0) {
            counter_global_destroy();
            _exit(0); /* 宿主内核不支持 PRIVATE_EXPEDITED 时跳过 */
        }
        if (install_seccomp_deny_membarrier() != 0) {
            counter_global_destroy();
            _exit(0);
        }
        mb_holder_ctx_t h = {.ready = 0, .stop = 0};
        os_thread_t t0;
        must_create_thread(&t0, worker_mb_holder, &h);
        while (!atomic_load_explicit(&h.ready, memory_order_acquire)) {
            os_thread_yield();
        }
        counter_thread_register(1);
        /* 触发 flush_local_count_locked -> slowpath_asymmetric_barrier -> abort() */
        (void)counter_add(99);
        /* 若未中止则说明静默忽略了 SYS_membarrier 失败 */
        atomic_store_explicit(&h.stop, 1, memory_order_release);
        os_thread_join(t0);
        counter_thread_unregister(1);
        counter_global_destroy();
        _exit(42);
    }
    if (pid_b > 0) {
        int st = 0;
        (void)waitpid(pid_b, &st, 0);
        bool skipped = (WIFEXITED(st) && WEXITSTATUS(st) == 0);
        bool aborted = (WIFSIGNALED(st) && WTERMSIG(st) == SIGABRT);
        if (!skipped && !aborted) {
            fprintf(stderr, "FAIL membarrier post-init fail-closed: status=0x%x\n", st);
            exit(1);
        }
    }
}
#endif

int main(void) {
    counter_info_t info = counter_info();
    test_pure_add_conservation(8, 50000);
    test_thread_lifecycle_churn();
    test_mixed_add_sub_read(8, 30000);
    test_limit_enforcement(info);
    test_duplicate_register_guard(info);
    test_cross_unreg_and_stale_epoch(info);
    test_bounds_and_high_tid_stripes(info);
#if OS_POSIX
    test_posix_sleep_eintr(info);
    test_lim_sig_safety(info);
#endif
#if OS_LINUX && !defined(__SANITIZE_THREAD__) && defined(SYS_membarrier)
    test_membarrier_failure_handling(info);
#endif
    printf("PASS %-18s (os=%s arch=%s ref=%-18s limit=%d exact=%d cl=%d)\n", info.name, OS_NAME,
           ARCH_NAME, info.perfbook_ref, info.supports_limit ? 1 : 0, info.exact_limit ? 1 : 0,
           CACHE_LINE_SIZE);
    return 0;
}
