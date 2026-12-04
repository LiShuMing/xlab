/*
 * T3: Atomic Fast-Path Exact Limit Counter
 * (perfbook: CodeSamples/count/count_lim_atomic.c)
 *
 * Packs (counter, countermax) into a single 64-bit atomic word per thread
 * (low 32 bits = counter, high 32 bits = countermax).
 * Fully portable across macOS, Linux, and Windows (no POSIX signals needed).
 */

#include "os_platform.h"
#include <stdatomic.h>
#include <stdbool.h>
#include "counter.h"

#define MAX_LOCAL_PACKED ((uint64_t)0x7FFFFFFFULL)

typedef struct {
    ALIGN_CACHE _Atomic uint64_t cm;
    bool active;
} lim_atomic_slot_t;

static lim_atomic_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static OS_TLS int tl_tid = -1;

static inline uint64_t pack_cm(uint32_t c, uint32_t cmax) {
    return ((uint64_t)cmax << 32) | (uint64_t)c;
}

static inline void unpack_cm(uint64_t v, uint32_t *c, uint32_t *cmax) {
    *c = (uint32_t)(v & 0xFFFFFFFFULL);
    *cmax = (uint32_t)(v >> 32);
}

static void globalize_count_locked(int tid) {
    uint64_t old = atomic_exchange_explicit(&g_slots[tid].cm, 0, memory_order_acq_rel);
    uint32_t c, cmax;
    unpack_cm(old, &c, &cmax);
    g_globalcount += c;
    g_globalreserve -= cmax;
}

static void flush_local_count_locked(void) {
    for (int i = 0; i < MAX_THREADS; i++) {
        if (!g_slots[i].active) {
            continue;
        }
        uint64_t old = atomic_exchange_explicit(&g_slots[i].cm, 0, memory_order_acq_rel);
        if (old != 0) {
            uint32_t c, cmax;
            unpack_cm(old, &c, &cmax);
            g_globalcount += c;
            g_globalreserve -= cmax;
        }
    }
}

static void balance_count_locked(int tid) {
    uint64_t avail = g_globalcountmax - g_globalcount - g_globalreserve;
    uint64_t new_max = avail / 2;
    if (new_max > g_batch_max) {
        new_max = g_batch_max;
    }
    if (new_max > MAX_LOCAL_PACKED) {
        new_max = MAX_LOCAL_PACKED;
    }
    g_globalreserve += new_max;
    uint64_t move = new_max / 2;
    if (move > g_globalcount) {
        move = g_globalcount;
    }
    g_globalcount -= move;
    atomic_store_explicit(&g_slots[tid].cm,
                          pack_cm((uint32_t)move, (uint32_t)new_max),
                          memory_order_release);
}

counter_info_t counter_info(void) {
    return (counter_info_t){
        .name = "05_lim_atomic",
        .perfbook_ref = "count_lim_atomic.c",
        .category = "limit-exact-atomic",
        .supports_limit = true,
        .exact_limit = true,
        .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    os_mutex_lock(&g_gblcnt_mutex);
    g_globalcountmax = (limit == 0) ? (1ULL << 60) : limit;
    g_batch_max = (batch_size == 0) ? 1024 : batch_size;
    if (g_batch_max > MAX_LOCAL_PACKED) {
        g_batch_max = MAX_LOCAL_PACKED;
    }
    g_globalcount = 0;
    g_globalreserve = 0;
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].cm, 0, memory_order_relaxed);
        g_slots[i].active = false;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
}

void counter_global_destroy(void) {}

void counter_thread_register(int tid) {
    os_mutex_lock(&g_gblcnt_mutex);
    atomic_store_explicit(&g_slots[tid].cm, 0, memory_order_relaxed);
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
    if (delta <= MAX_LOCAL_PACKED) {
        uint64_t old = atomic_load_explicit(&g_slots[tid].cm, memory_order_relaxed);
        for (;;) {
            uint32_t c, cmax;
            unpack_cm(old, &c, &cmax);
            if ((uint64_t)(cmax - c) < delta) {
                break;
            }
            uint64_t next = pack_cm(c + (uint32_t)delta, cmax);
            if (atomic_compare_exchange_weak_explicit(
                    &g_slots[tid].cm, &old, next,
                    memory_order_relaxed, memory_order_relaxed)) {
                return true;
            }
        }
    }

    os_mutex_lock(&g_gblcnt_mutex);
    globalize_count_locked(tid);
    if (g_globalcountmax - g_globalcount - g_globalreserve < delta) {
        flush_local_count_locked();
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
    if (delta <= MAX_LOCAL_PACKED) {
        uint64_t old = atomic_load_explicit(&g_slots[tid].cm, memory_order_relaxed);
        for (;;) {
            uint32_t c, cmax;
            unpack_cm(old, &c, &cmax);
            if ((uint64_t)c < delta) {
                break;
            }
            uint64_t next = pack_cm(c - (uint32_t)delta, cmax);
            if (atomic_compare_exchange_weak_explicit(
                    &g_slots[tid].cm, &old, next,
                    memory_order_relaxed, memory_order_relaxed)) {
                return true;
            }
        }
    }

    os_mutex_lock(&g_gblcnt_mutex);
    globalize_count_locked(tid);
    if (g_globalcount < delta) {
        flush_local_count_locked();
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
            uint32_t c, cmax;
            unpack_cm(atomic_load_explicit(&g_slots[i].cm, memory_order_relaxed), &c, &cmax);
            sum += c;
        }
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    return sum;
}
