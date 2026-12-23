/*
 * T2: Approximate Limit Counter (perfbook: CodeSamples/count/count_lim.c)
 *
 * Each thread holds a local reservation [0, countermax] carved out from the
 * global budget. Fast path never acquires a lock or executes an atomic RMW.
 * Slow path acquires g_gblcnt_mutex to globalize and rebalance local budget.
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>
#include <stdbool.h>

#include "counter.h"

/*
 * 核心不变量（在 g_gblcnt_mutex 保护下维护）：
 *   1. g_globalcount + g_globalreserve <= g_globalcountmax
 *   2. 任意活跃线程满足 0 <= counter <= countermax，且 sum(countermax) == g_globalreserve
 * 因此真实总数 g_globalcount + sum(counter) 严格落在 [0, g_globalcountmax] 内。
 */
typedef struct {
    ALIGN_CACHE _Atomic uint64_t counter;
    _Atomic uint64_t countermax;
    uintptr_t owner_id;
    bool active;
} lim_slot_t;

static lim_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static OS_ALIGNAS(64) _Atomic uint64_t g_init_epoch = 1;
static OS_TLS int tl_tid = -1;
static OS_TLS uint64_t tl_epoch = 0;

/* 将本线程的局部计数与剩余预留全部归还全局池；调用方必须已持有 g_gblcnt_mutex。 */
static void globalize_count_locked(int tid) {
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    g_globalcount += c;
    g_globalreserve -= cmax;
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
}

/*
 * 从全局剩余预算中批发最多一半（且不超过 g_batch_max）作为本线程局部上限，
 * 并将初始局部计数置于 new_max/2（受 g_globalcount 约束），使后续 add/sub 均可走快路径。
 * 调用方必须已持有 g_gblcnt_mutex 且此前已调用 globalize_count_locked(tid)。
 */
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
            .name = "04_lim_simple",
            .perfbook_ref = "count_lim.c",
            .category = "limit-approx",
            .supports_limit = true,
            .exact_limit = false,
            .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    os_mutex_lock(&g_gblcnt_mutex);
    g_globalcountmax = (limit == 0) ? (1ULL << 60) : limit;
    g_batch_max = (batch_size == 0) ? 1024 : batch_size;
    g_globalcount = 0;
    g_globalreserve = 0;
    for (int i = 0; i < MAX_THREADS; i++) {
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
        g_slots[tid].active = false;
        g_slots[tid].owner_id = 0;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = -1;
    tl_epoch = 0;
}

/*
 * 快路径：仅检查并更新本线程私有 counter（无锁、无 RMW）。
 * 慢路径：持全局锁归还并检查全局剩余额度；不回收其他线程预留，因此上限为近似值。
 */
bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    if (cmax >= c && cmax - c >= delta) {
        atomic_store_explicit(&g_slots[tid].counter, c + delta, memory_order_relaxed);
        return true;
    }

    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    if (epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed) ||
        !g_slots[tid].active || g_slots[tid].owner_id != self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
    globalize_count_locked(tid);
    if (g_globalcountmax - g_globalcount - g_globalreserve < delta) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
    g_globalcount += delta;
    balance_count_locked(tid);
    os_mutex_unlock(&g_gblcnt_mutex);
    return true;
}

/* 快路径本地扣减；余额不足时走慢路径从 g_globalcount 扣减并重新平衡局部额度。 */
bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    if (c >= delta) {
        atomic_store_explicit(&g_slots[tid].counter, c - delta, memory_order_relaxed);
        return true;
    }

    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    if (epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed) ||
        !g_slots[tid].active || g_slots[tid].owner_id != self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
    globalize_count_locked(tid);
    if (g_globalcount < delta) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
    g_globalcount -= delta;
    balance_count_locked(tid);
    os_mutex_unlock(&g_gblcnt_mutex);
    return true;
}

/* 持全局锁汇总 g_globalcount 与全部活跃线程局部计数，避免与 globalize/balance 并发冲突。 */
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
