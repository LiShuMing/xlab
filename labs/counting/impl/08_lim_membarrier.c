/*
 * T5: Linux membarrier(2) Exact Limit Counter
 * (Modern Linux replacement for perfbook count_lim_sig.c — zero signals, zero fast-path RMW)
 *
 * On Linux >= 4.14 (with SYS_membarrier PRIVATE_EXPEDITED), the slow-path flusher
 * issues membarrier(MEMBARRIER_CMD_PRIVATE_EXPEDITED), which delivers an IPI full
 * memory barrier across all cores currently executing threads of this process.
 * That asymmetric barrier pairs with a zero-instruction compiler barrier
 * (atomic_signal_fence) on the worker fast path, removing SIGUSR1 / pthread_kill
 * async-signal-safety hazards while preserving exact [0, limit] bounds.
 *
 * Portability / TSan fallback:
 *   When not on Linux, when SYS_membarrier registration fails, or under
 *   ThreadSanitizer (__SANITIZE_THREAD__), falls back cleanly to explicit
 *   atomic_thread_fence(memory_order_seq_cst) so correctness and TSan remain 100% clean.
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdio.h>

#include "counter.h"

#if OS_LINUX && !defined(__SANITIZE_THREAD__)
#include <errno.h>
#include <sys/syscall.h>
#if defined(__has_include)
#if __has_include(<linux/membarrier.h>)
#include <linux/membarrier.h>
#endif
#endif
#ifndef SYS_membarrier
#if ARCH_X86_64
#define SYS_membarrier 324
#elif ARCH_ARM64
#define SYS_membarrier 283
#endif
#endif
#ifndef MEMBARRIER_CMD_GLOBAL
#define MEMBARRIER_CMD_GLOBAL 1
#endif
#ifndef MEMBARRIER_CMD_PRIVATE_EXPEDITED
#define MEMBARRIER_CMD_PRIVATE_EXPEDITED 8
#endif
#ifndef MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED
#define MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED 16
#endif
#endif

enum {
    MB_THEFT_IDLE = 0,
    MB_THEFT_REQ = 1,
};

typedef struct {
    ALIGN_CACHE _Atomic int theft; /* Slow-path reclaim request flag */
    _Atomic int counting;          /* 1 while worker is inside fast-path critical window */
    _Atomic uint64_t counter;
    _Atomic uint64_t countermax;
    uintptr_t owner_id;
    bool active;
} lim_mb_slot_t;

static lim_mb_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static _Atomic bool g_use_membarrier = false;
static OS_ALIGNAS(64) _Atomic uint64_t g_init_epoch = 1;
static OS_TLS int tl_tid = -1;
static OS_TLS uint64_t tl_epoch = 0;

static void init_membarrier_support(void) {
#if OS_LINUX && defined(SYS_membarrier) && !defined(__SANITIZE_THREAD__)
    if (syscall(SYS_membarrier, MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED, 0) == 0) {
        atomic_store_explicit(&g_use_membarrier, true, memory_order_release);
        return;
    }
#endif
    atomic_store_explicit(&g_use_membarrier, false, memory_order_release);
}

/*
 * 慢路径非对称全进程内存屏障：
 * 若 g_use_membarrier 已启用，快路径仅使用编译器屏障（atomic_signal_fence），
 * 因此必须由进程级 SYS_membarrier 强制所有运行中的对端 CPU 刷新写缓冲。
 * 运行期失败时依次尝试重新注册与 MEMBARRIER_CMD_GLOBAL；若仍失败则 fail-closed 中止，
 * 避免静默破坏快/慢路径互斥与精确上下界不变量。
 */
static inline void slowpath_asymmetric_barrier(void) {
#if OS_LINUX && defined(SYS_membarrier) && !defined(__SANITIZE_THREAD__)
    if (atomic_load_explicit(&g_use_membarrier, memory_order_relaxed)) {
        if (syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0) == 0) {
            return;
        }
        int saved_err = errno;
        if (saved_err == EPERM &&
            syscall(SYS_membarrier, MEMBARRIER_CMD_REGISTER_PRIVATE_EXPEDITED, 0) == 0 &&
            syscall(SYS_membarrier, MEMBARRIER_CMD_PRIVATE_EXPEDITED, 0) == 0) {
            return;
        }
        if (syscall(SYS_membarrier, MEMBARRIER_CMD_GLOBAL, 0) == 0) {
            return;
        }
        fprintf(stderr,
                "FATAL: 08_lim_membarrier: SYS_membarrier failed at runtime "
                "(private_expedited errno=%d, global errno=%d)\n",
                saved_err, errno);
        abort();
    }
#endif
    atomic_thread_fence(memory_order_seq_cst);
}

static inline void fastpath_asymmetric_barrier(void) {
#if OS_LINUX && defined(SYS_membarrier) && !defined(__SANITIZE_THREAD__)
    if (atomic_load_explicit(&g_use_membarrier, memory_order_relaxed)) {
        atomic_signal_fence(memory_order_seq_cst);
        return;
    }
#endif
    atomic_thread_fence(memory_order_seq_cst);
}

static void globalize_count_locked(int tid) {
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    g_globalcount += c;
    g_globalreserve -= cmax;
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
}

/*
 * Slow-path exact reclaim without signals:
 *   1. Mark all active peer slots with countermax > 0 as MB_THEFT_REQ (release).
 *   2. Issue one process-wide expedited membarrier (pairs with worker's
 *      fastpath_asymmetric_barrier between counting=1 and reading theft).
 *   3. For each marked peer, wait until counting == 0 (acquire), reclaim its
 *      local counter/countermax, then clear theft back to MB_THEFT_IDLE (release).
 */
static void flush_local_count_locked(int self_tid) {
    bool targeted[MAX_THREADS] = {false};
    int pending = 0;

    for (int i = 0; i < MAX_THREADS; i++) {
        if (i == self_tid || !g_slots[i].active) {
            continue;
        }
        if (atomic_load_explicit(&g_slots[i].countermax, memory_order_relaxed) == 0) {
            continue;
        }
        atomic_store_explicit(&g_slots[i].theft, MB_THEFT_REQ, memory_order_release);
        targeted[i] = true;
        pending++;
    }
    if (pending == 0) {
        return;
    }

    slowpath_asymmetric_barrier();

    for (int i = 0; i < MAX_THREADS; i++) {
        if (!targeted[i]) {
            continue;
        }
        unsigned int spins = 0;
        while (atomic_load_explicit(&g_slots[i].counting, memory_order_acquire) != 0) {
            if (spins < 256U) {
                ++spins;
                os_cpu_relax();
            } else {
                os_thread_yield();
            }
        }
        uint64_t c = atomic_load_explicit(&g_slots[i].counter, memory_order_relaxed);
        uint64_t cmax = atomic_load_explicit(&g_slots[i].countermax, memory_order_relaxed);
        g_globalcount += c;
        g_globalreserve -= cmax;
        atomic_store_explicit(&g_slots[i].counter, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].countermax, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].theft, MB_THEFT_IDLE, memory_order_release);
    }
}

static void balance_count_locked(int tid) {
    uint64_t avail = g_globalcountmax - g_globalcount - g_globalreserve;
    uint64_t new_max = avail / 2;
    if (new_max > g_batch_max) {
        new_max = g_batch_max;
    }
    g_globalreserve += new_max;
    uint64_t move = new_max / 2;
    if (move > g_globalcount) {
        move = g_globalcount;
    }
    g_globalcount -= move;
    atomic_store_explicit(&g_slots[tid].counter, move, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, new_max, memory_order_relaxed);
}

counter_info_t counter_info(void) {
    return (counter_info_t) {
            .name = "08_lim_membarrier",
            .perfbook_ref = "count_lim_sig.c (membarrier)",
            .category = "limit-exact-membarrier",
            .supports_limit = true,
            .exact_limit = true,
            .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    os_mutex_lock(&g_gblcnt_mutex);
    init_membarrier_support();
    g_globalcountmax = (limit == 0) ? (1ULL << 60) : limit;
    g_batch_max = (batch_size == 0) ? 1024 : batch_size;
    g_globalcount = 0;
    g_globalreserve = 0;
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].theft, MB_THEFT_IDLE, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].counting, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].counter, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].countermax, 0, memory_order_relaxed);
        g_slots[i].owner_id = 0;
        g_slots[i].active = false;
    }
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = -1;
    tl_epoch = 0;
}

void counter_global_destroy(void) {
    os_mutex_lock(&g_gblcnt_mutex);
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    for (int i = 0; i < MAX_THREADS; i++) {
        g_slots[i].owner_id = 0;
        g_slots[i].active = false;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = -1;
    tl_epoch = 0;
}

void counter_thread_register(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_relaxed);
    if (tl_epoch == epoch && tl_tid == tid && g_slots[tid].active &&
        g_slots[tid].owner_id == self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return;
    }
    if ((tl_epoch == epoch && tl_tid >= 0 && tl_tid < MAX_THREADS && tl_tid != tid) ||
        g_slots[tid].active) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return;
    }
    atomic_store_explicit(&g_slots[tid].theft, MB_THEFT_IDLE, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].counting, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
    g_slots[tid].owner_id = self;
    g_slots[tid].active = true;
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = tid;
    tl_epoch = epoch;
}

void counter_thread_unregister(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_relaxed);
    if (tl_epoch != epoch || tl_tid != tid) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return;
    }
    if (g_slots[tid].active && g_slots[tid].owner_id == self) {
        globalize_count_locked(tid);
        atomic_store_explicit(&g_slots[tid].counting, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[tid].theft, MB_THEFT_IDLE, memory_order_release);
        g_slots[tid].active = false;
        g_slots[tid].owner_id = 0;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = -1;
    tl_epoch = 0;
}

bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    lim_mb_slot_t* s = &g_slots[tid];

    atomic_store_explicit(&s->counting, 1, memory_order_relaxed);
    fastpath_asymmetric_barrier();

    if (atomic_load_explicit(&s->theft, memory_order_acquire) == MB_THEFT_IDLE) {
        uint64_t c = atomic_load_explicit(&s->counter, memory_order_relaxed);
        uint64_t cmax = atomic_load_explicit(&s->countermax, memory_order_relaxed);
        if (cmax >= c && cmax - c >= delta) {
            atomic_store_explicit(&s->counter, c + delta, memory_order_relaxed);
            atomic_store_explicit(&s->counting, 0, memory_order_release);
            return true;
        }
    }
    atomic_store_explicit(&s->counting, 0, memory_order_release);

    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    if (epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed) ||
        !g_slots[tid].active || g_slots[tid].owner_id != self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
    globalize_count_locked(tid);
    if (g_globalcountmax - g_globalcount - g_globalreserve < delta) {
        flush_local_count_locked(tid);
        if (g_globalcountmax - g_globalcount - g_globalreserve < delta) {
            os_mutex_unlock(&g_gblcnt_mutex);
            return false;
        }
    }
    g_globalcount += delta;
    balance_count_locked(tid);
    os_mutex_unlock(&g_gblcnt_mutex);
    return true;
}

bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    lim_mb_slot_t* s = &g_slots[tid];

    atomic_store_explicit(&s->counting, 1, memory_order_relaxed);
    fastpath_asymmetric_barrier();

    if (atomic_load_explicit(&s->theft, memory_order_acquire) == MB_THEFT_IDLE) {
        uint64_t c = atomic_load_explicit(&s->counter, memory_order_relaxed);
        if (c >= delta) {
            atomic_store_explicit(&s->counter, c - delta, memory_order_relaxed);
            atomic_store_explicit(&s->counting, 0, memory_order_release);
            return true;
        }
    }
    atomic_store_explicit(&s->counting, 0, memory_order_release);

    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    if (epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed) ||
        !g_slots[tid].active || g_slots[tid].owner_id != self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
    globalize_count_locked(tid);
    if (g_globalcount < delta) {
        flush_local_count_locked(tid);
        if (g_globalcount < delta) {
            os_mutex_unlock(&g_gblcnt_mutex);
            return false;
        }
    }
    g_globalcount -= delta;
    balance_count_locked(tid);
    os_mutex_unlock(&g_gblcnt_mutex);
    return true;
}

uint64_t counter_read(void) {
    uint64_t sum;
    os_mutex_lock(&g_gblcnt_mutex);
    sum = g_globalcount;
    for (int i = 0; i < MAX_THREADS; i++) {
        if (g_slots[i].active) {
            sum += atomic_load_explicit(&g_slots[i].counter, memory_order_relaxed);
        }
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    return sum;
}
