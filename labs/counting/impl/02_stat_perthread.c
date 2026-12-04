/*
 * T1a: Statistical Per-Thread Counter (perfbook: CodeSamples/count/count_stat.c)
 *
 * Each thread updates its own slot using plain non-RMW relaxed load+store
 * (equivalent to READ_ONCE/WRITE_ONCE). Reads sum active slots 0..max_tid.
 *
 * Compile with -DCACHE_LINE_SIZE=8, 64, 128 on Apple Silicon (128B lines)
 * to observe false sharing directly.
 */

#include "os_platform.h"
#include <stdatomic.h>
#include "counter.h"

typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} stat_slot_t;

static stat_slot_t g_slots[MAX_THREADS];
static _Atomic int g_max_tid = -1;
static OS_TLS int tl_tid = -1;

counter_info_t counter_info(void) {
    return (counter_info_t){
        .name = "02_stat_perthread",
        .perfbook_ref = "count_stat.c",
        .category = "statistical",
        .supports_limit = false,
        .exact_limit = false,
        .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    (void)limit;
    (void)batch_size;
    atomic_store_explicit(&g_max_tid, -1, memory_order_relaxed);
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].value, 0, memory_order_relaxed);
    }
}

void counter_global_destroy(void) {}

void counter_thread_register(int tid) {
    tl_tid = tid;
    int prev = atomic_load_explicit(&g_max_tid, memory_order_relaxed);
    while (tid > prev &&
           !atomic_compare_exchange_weak_explicit(
               &g_max_tid, &prev, tid,
               memory_order_release, memory_order_relaxed)) {
    }
}

void counter_thread_unregister(int tid) {
    (void)tid;
    tl_tid = -1;
}

bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    uint64_t cur = atomic_load_explicit(&g_slots[tid].value, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].value, cur + delta, memory_order_relaxed);
    return true;
}

bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    uint64_t cur = atomic_load_explicit(&g_slots[tid].value, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].value, cur - delta, memory_order_relaxed);
    return true;
}

uint64_t counter_read(void) {
    int max_tid = atomic_load_explicit(&g_max_tid, memory_order_acquire);
    uint64_t sum = 0;
    for (int i = 0; i <= max_tid; i++) {
        sum += atomic_load_explicit(&g_slots[i].value, memory_order_relaxed);
    }
    return sum;
}
