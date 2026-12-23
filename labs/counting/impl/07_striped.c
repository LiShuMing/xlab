/*
 * T5: Striped Atomic Counter (Engineering Control: LongAdder / per-CPU style)
 *
 * Each thread uses an uncontended atomic_fetch_add on its own cache-line-aligned
 * stripe. Tracks max active stripe so counter_read() only scans used stripes.
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>

#include "counter.h"

/* 条带数与 MAX_THREADS 对齐且必须为 2 的幂，消除 tid >= 64 的条带混叠。 */
#define NUM_STRIPES MAX_THREADS
_Static_assert((NUM_STRIPES & (NUM_STRIPES - 1)) == 0, "NUM_STRIPES must be a power of two");

typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} stripe_cell_t;

static stripe_cell_t g_stripes[NUM_STRIPES];
/* 单调递增的初始化纪元，使未注册或跨 init 遗留的旧线程 TLS 无法静默写入隐藏条带。 */
static OS_ALIGNAS(64) _Atomic uint64_t g_init_epoch = 1;
/* 已使用条带的最大下标，避免 counter_read() 扫描未使用的空条带。 */
static OS_ALIGNAS(64) _Atomic int g_max_stripe = -1;
static _Atomic uintptr_t g_stripe_owners[NUM_STRIPES];
static OS_TLS int tl_stripe = -1;
static OS_TLS uint64_t tl_epoch = 0;

counter_info_t counter_info(void) {
    return (counter_info_t) {
            .name = "07_striped",
            .perfbook_ref = "engineering-control (LongAdder/per-CPU)",
            .category = "striped-atomic",
            .supports_limit = false,
            .exact_limit = false,
            .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    (void)limit;
    (void)batch_size;
    atomic_store_explicit(&g_max_stripe, -1, memory_order_relaxed);
    for (int i = 0; i < NUM_STRIPES; i++) {
        atomic_store_explicit(&g_stripes[i].value, 0, memory_order_relaxed);
        atomic_store_explicit(&g_stripe_owners[i], 0, memory_order_relaxed);
    }
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    tl_stripe = -1;
    tl_epoch = 0;
}

void counter_global_destroy(void) {
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    tl_stripe = -1;
    tl_epoch = 0;
}

/* 将 tid 映射到固定条带并发布新的 g_max_stripe 上界（与 counter_read 的 acquire 配对）。 */
void counter_thread_register(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    int idx = tid & (NUM_STRIPES - 1);
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_acquire);
    uintptr_t self = os_current_thread_token();
    if (tl_epoch == epoch && tl_stripe == idx &&
        atomic_load_explicit(&g_stripe_owners[idx], memory_order_relaxed) == self) {
        return;
    }
    if (tl_epoch == epoch && tl_stripe >= 0 && tl_stripe < NUM_STRIPES && tl_stripe != idx) {
        return;
    }
    uintptr_t expected = 0;
    if (!atomic_compare_exchange_strong_explicit(&g_stripe_owners[idx], &expected, self,
                                                 memory_order_acq_rel, memory_order_acquire)) {
        return;
    }
    tl_stripe = idx;
    tl_epoch = epoch;
    int prev = atomic_load_explicit(&g_max_stripe, memory_order_relaxed);
    while (idx > prev &&
           !atomic_compare_exchange_weak_explicit(&g_max_stripe, &prev, idx, memory_order_release,
                                                  memory_order_relaxed)) {
    }
}

void counter_thread_unregister(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    int idx = tid & (NUM_STRIPES - 1);
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_acquire);
    if (tl_epoch != epoch || tl_stripe != idx) {
        return;
    }
    uintptr_t self = os_current_thread_token();
    (void)atomic_compare_exchange_strong_explicit(&g_stripe_owners[idx], &self, (uintptr_t)0,
                                                  memory_order_release, memory_order_relaxed);
    tl_stripe = -1;
    tl_epoch = 0;
}

/* 对本线程专属条带执行无竞争原子加，用于与 01_atomic（跨核竞争）和 02_stat（非 RMW）做三层对照。 */
bool counter_add(uint64_t delta) {
    int idx = tl_stripe;
    if (idx < 0 || idx >= NUM_STRIPES ||
        tl_epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    atomic_fetch_add_explicit(&g_stripes[idx].value, delta, memory_order_relaxed);
    return true;
}

bool counter_sub(uint64_t delta) {
    int idx = tl_stripe;
    if (idx < 0 || idx >= NUM_STRIPES ||
        tl_epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    atomic_fetch_sub_explicit(&g_stripes[idx].value, delta, memory_order_relaxed);
    return true;
}

/* 累加活跃条带前缀 [0, max_s]；并发写入期间返回近似快照。 */
uint64_t counter_read(void) {
    int max_s = atomic_load_explicit(&g_max_stripe, memory_order_acquire);
    if (max_s >= NUM_STRIPES) {
        max_s = NUM_STRIPES - 1;
    }
    uint64_t sum = 0;
    for (int i = 0; i <= max_s; i++) {
        sum += atomic_load_explicit(&g_stripes[i].value, memory_order_relaxed);
    }
    return sum;
}
