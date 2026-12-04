/*
 * T1b: Eventually Consistent Per-Thread Counter with Thread Exit
 * (perfbook: CodeSamples/count/count_end.c)
 *
 * Extends 02_stat_perthread to handle dynamic thread creation/exit cleanly:
 * exiting threads fold their local count into finalcount under final_mutex.
 * Fast-path updates still use zero locks and zero atomic RMW instructions.
 */

#include "os_platform.h"
#include <stdatomic.h>
#include <stddef.h>
#include "counter.h"

typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} end_slot_t;

static end_slot_t g_slots[MAX_THREADS];
static _Atomic uint64_t *g_slot_ptrs[MAX_THREADS];
static os_mutex_t g_final_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_finalcount = 0;
static OS_TLS int tl_tid = -1;

counter_info_t counter_info(void) {
    return (counter_info_t){
        .name = "03_stat_end",
        .perfbook_ref = "count_end.c",
        .category = "statistical-lifecycle",
        .supports_limit = false,
        .exact_limit = false,
        .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    (void)limit;
    (void)batch_size;
    os_mutex_lock(&g_final_mutex);
    g_finalcount = 0;
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].value, 0, memory_order_relaxed);
        g_slot_ptrs[i] = NULL;
    }
    os_mutex_unlock(&g_final_mutex);
}

void counter_global_destroy(void) {}

void counter_thread_register(int tid) {
    os_mutex_lock(&g_final_mutex);
    atomic_store_explicit(&g_slots[tid].value, 0, memory_order_relaxed);
    g_slot_ptrs[tid] = &g_slots[tid].value;
    os_mutex_unlock(&g_final_mutex);
    tl_tid = tid;
}

void counter_thread_unregister(int tid) {
    os_mutex_lock(&g_final_mutex);
    if (g_slot_ptrs[tid] != NULL) {
        g_finalcount += atomic_load_explicit(g_slot_ptrs[tid], memory_order_relaxed);
        atomic_store_explicit(g_slot_ptrs[tid], 0, memory_order_relaxed);
        g_slot_ptrs[tid] = NULL;
    }
    os_mutex_unlock(&g_final_mutex);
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
    uint64_t sum;
    os_mutex_lock(&g_final_mutex);
    sum = g_finalcount;
    for (int i = 0; i < MAX_THREADS; i++) {
        if (g_slot_ptrs[i] != NULL) {
            sum += atomic_load_explicit(g_slot_ptrs[i], memory_order_relaxed);
        }
    }
    os_mutex_unlock(&g_final_mutex);
    return sum;
}
