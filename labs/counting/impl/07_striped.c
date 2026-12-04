/*
 * T5: Striped Atomic Counter (Engineering Control: LongAdder / per-CPU style)
 *
 * Each thread uses an uncontended atomic_fetch_add on its own cache-line-aligned
 * stripe. Tracks max active stripe so counter_read() only scans used stripes.
 */

#include "os_platform.h"
#include <stdatomic.h>
#include "counter.h"

#define NUM_STRIPES 64

typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} stripe_cell_t;

static stripe_cell_t g_stripes[NUM_STRIPES];
static _Atomic int g_max_stripe = -1;
static OS_TLS int tl_stripe = 0;

counter_info_t counter_info(void) {
    return (counter_info_t){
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

void counter_thread_register(int tid) {
    int idx = tid & (NUM_STRIPES - 1);
    tl_stripe = idx;
    int prev = atomic_load_explicit(&g_max_stripe, memory_order_relaxed);
    while (idx > prev &&
           !atomic_compare_exchange_weak_explicit(
               &g_max_stripe, &prev, idx,
               memory_order_release, memory_order_relaxed)) {
    }
}

void counter_thread_unregister(int tid) {
    (void)tid;
}

bool counter_add(uint64_t delta) {
    atomic_fetch_add_explicit(&g_stripes[tl_stripe].value, delta, memory_order_relaxed);
    return true;
}

bool counter_sub(uint64_t delta) {
    atomic_fetch_sub_explicit(&g_stripes[tl_stripe].value, delta, memory_order_relaxed);
    return true;
}

uint64_t counter_read(void) {
    int max_s = atomic_load_explicit(&g_max_stripe, memory_order_acquire);
    uint64_t sum = 0;
    for (int i = 0; i <= max_s; i++) {
        sum += atomic_load_explicit(&g_stripes[i].value, memory_order_relaxed);
    }
    return sum;
}
