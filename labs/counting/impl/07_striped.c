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

/* 条带数必须为 2 的幂，便于用位与替代取模映射线程槽位。 */
#define NUM_STRIPES 64

typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} stripe_cell_t;

static stripe_cell_t g_stripes[NUM_STRIPES];
/* 已使用条带的最大下标，避免 counter_read() 扫描未使用的空条带。 */
static _Atomic int g_max_stripe = -1;
static OS_TLS int tl_stripe = 0;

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
    }
}

void counter_global_destroy(void) {}

/* 将 tid 映射到固定条带并发布新的 g_max_stripe 上界（与 counter_read 的 acquire 配对）。 */
void counter_thread_register(int tid) {
    int idx = tid & (NUM_STRIPES - 1);
    tl_stripe = idx;
    int prev = atomic_load_explicit(&g_max_stripe, memory_order_relaxed);
    while (idx > prev &&
           !atomic_compare_exchange_weak_explicit(&g_max_stripe, &prev, idx, memory_order_release,
                                                  memory_order_relaxed)) {
    }
}

void counter_thread_unregister(int tid) {
    (void)tid;
}

/* 对本线程专属条带执行无竞争原子加，用于与 01_atomic（跨核竞争）和 02_stat（非 RMW）做三层对照。 */
bool counter_add(uint64_t delta) {
    atomic_fetch_add_explicit(&g_stripes[tl_stripe].value, delta, memory_order_relaxed);
    return true;
}

bool counter_sub(uint64_t delta) {
    atomic_fetch_sub_explicit(&g_stripes[tl_stripe].value, delta, memory_order_relaxed);
    return true;
}

/* 累加活跃条带前缀 [0, max_s]；并发写入期间返回近似快照。 */
uint64_t counter_read(void) {
    int max_s = atomic_load_explicit(&g_max_stripe, memory_order_acquire);
    uint64_t sum = 0;
    for (int i = 0; i <= max_s; i++) {
        sum += atomic_load_explicit(&g_stripes[i].value, memory_order_relaxed);
    }
    return sum;
}
