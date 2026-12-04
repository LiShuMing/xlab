/*
 * T2: Approximate Limit Counter (perfbook: CodeSamples/count/count_lim.c)
 *
 * Each thread holds a local reservation [0, countermax] carved out from the
 * global budget. Fast path never acquires a lock or executes an atomic RMW.
 * Slow path acquires g_gblcnt_mutex to globalize and rebalance local budget.
 */

#include "os_platform.h"
#include <stdatomic.h>
#include <stdbool.h>
#include "counter.h"

typedef struct {
    ALIGN_CACHE _Atomic uint64_t counter;
    _Atomic uint64_t countermax;
    bool active;
} lim_slot_t;

static lim_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static OS_TLS int tl_tid = -1;

static void globalize_count_locked(int tid) {
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    g_globalcount += c;
    g_globalreserve -= cmax;
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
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
    return (counter_info_t){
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
        g_slots[i].active = false;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
}

void counter_global_destroy(void) {}

void counter_thread_register(int tid) {
    os_mutex_lock(&g_gblcnt_mutex);
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
    g_slots[tid].active = true;
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = tid;
}

void counter_thread_unregister(int tid) {
    os_mutex_lock(&g_gblcnt_mutex);
    if (g_slots[tid].active) {
        globalize_count_locked(tid);
        g_slots[tid].active = false;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = -1;
}

bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    if (cmax - c >= delta) {
        atomic_store_explicit(&g_slots[tid].counter, c + delta, memory_order_relaxed);
        return true;
    }

    os_mutex_lock(&g_gblcnt_mutex);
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

bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    if (c >= delta) {
        atomic_store_explicit(&g_slots[tid].counter, c - delta, memory_order_relaxed);
        return true;
    }

    os_mutex_lock(&g_gblcnt_mutex);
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
