/*
 * T4: Signal-Theft Exact Limit Counter
 * (perfbook: CodeSamples/count/count_lim_sig.c)
 *
 * Eliminates the per-operation atomic RMW from 05_lim_atomic while preserving
 * EXACT upper and lower limits via POSIX SIGUSR1 (OS_MACOS / OS_LINUX).
 *
 * Portability note:
 *   Windows lacks POSIX per-thread asynchronous signals (OS_HAS_POSIX_SIGNALS == 0).
 *   On Windows, use 05_lim_atomic.c for exact limits, or extend the #else branch
 *   below with FlushProcessWriteBuffers() (Windows' asymmetric memory barrier,
 *   analogous to Linux membarrier(2)) so the slow path can synchronize without
 *   signals.
 */

#include "os_platform.h"
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include "counter.h"

#if OS_HAS_POSIX_SIGNALS
#include <signal.h>

enum {
    THEFT_IDLE = 0,
    THEFT_REQ = 1,
    THEFT_ACK = 2,
    THEFT_READY = 3,
};

typedef struct {
    ALIGN_CACHE _Atomic int theft;
    _Atomic int counting;
    _Atomic uint64_t counter;
    _Atomic uint64_t countermax;
    pthread_t pthread_id;
    bool active;
} lim_sig_slot_t;

static lim_sig_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static OS_TLS int tl_tid = -1;

static void flush_local_count_sig(int unused) {
    (void)unused;
    int tid = tl_tid;
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    lim_sig_slot_t *s = &g_slots[tid];
    if (atomic_load_explicit(&s->theft, memory_order_acquire) != THEFT_REQ) {
        return;
    }
    atomic_store_explicit(&s->theft, THEFT_ACK, memory_order_release);
    atomic_signal_fence(memory_order_seq_cst);
    if (!atomic_load_explicit(&s->counting, memory_order_relaxed)) {
        atomic_store_explicit(&s->theft, THEFT_READY, memory_order_release);
    }
}

static void globalize_count_locked(int tid) {
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    g_globalcount += c;
    g_globalreserve -= cmax;
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
}

static void flush_local_count_locked(int self_tid) {
    bool signaled[MAX_THREADS] = {false};
    int pending = 0;

    for (int i = 0; i < MAX_THREADS; i++) {
        if (i == self_tid || !g_slots[i].active) {
            continue;
        }
        if (atomic_load_explicit(&g_slots[i].countermax, memory_order_relaxed) == 0) {
            continue;
        }
        atomic_store_explicit(&g_slots[i].theft, THEFT_REQ, memory_order_release);
        pthread_kill(g_slots[i].pthread_id, SIGUSR1);
        signaled[i] = true;
        pending++;
    }

    int rounds = 0;
    while (pending > 0) {
        rounds++;
        for (int i = 0; i < MAX_THREADS; i++) {
            if (!signaled[i]) {
                continue;
            }
            int st = atomic_load_explicit(&g_slots[i].theft, memory_order_acquire);
            if (st == THEFT_READY) {
                uint64_t c = atomic_load_explicit(&g_slots[i].counter, memory_order_relaxed);
                uint64_t cmax = atomic_load_explicit(&g_slots[i].countermax, memory_order_relaxed);
                g_globalcount += c;
                g_globalreserve -= cmax;
                atomic_store_explicit(&g_slots[i].counter, 0, memory_order_relaxed);
                atomic_store_explicit(&g_slots[i].countermax, 0, memory_order_relaxed);
                atomic_store_explicit(&g_slots[i].theft, THEFT_IDLE, memory_order_release);
                signaled[i] = false;
                pending--;
            } else if (st == THEFT_REQ && (rounds % 2048 == 0)) {
                pthread_kill(g_slots[i].pthread_id, SIGUSR1);
            }
        }
        if (pending > 0) {
            if (rounds < 256) {
                os_cpu_relax();
            } else {
                os_thread_yield();
            }
        }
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
    return (counter_info_t){
        .name = "06_lim_sig",
        .perfbook_ref = "count_lim_sig.c",
        .category = "limit-exact-signal",
        .supports_limit = true,
        .exact_limit = true,
        .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    struct sigaction sa;
    sa.sa_handler = flush_local_count_sig;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = SA_RESTART;
    sigaction(SIGUSR1, &sa, NULL);

    os_mutex_lock(&g_gblcnt_mutex);
    g_globalcountmax = (limit == 0) ? (1ULL << 60) : limit;
    g_batch_max = (batch_size == 0) ? 1024 : batch_size;
    g_globalcount = 0;
    g_globalreserve = 0;
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].theft, THEFT_IDLE, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].counting, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].counter, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].countermax, 0, memory_order_relaxed);
        g_slots[i].active = false;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
}

void counter_global_destroy(void) {}

void counter_thread_register(int tid) {
    tl_tid = tid; /* Touch TLS before thread becomes visible to signals. */
    os_mutex_lock(&g_gblcnt_mutex);
    atomic_store_explicit(&g_slots[tid].theft, THEFT_IDLE, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].counting, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
    g_slots[tid].pthread_id = pthread_self();
    g_slots[tid].active = true;
    os_mutex_unlock(&g_gblcnt_mutex);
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

static inline void fastpath_exit(lim_sig_slot_t *s) {
    atomic_signal_fence(memory_order_seq_cst);
    atomic_store_explicit(&s->counting, 0, memory_order_relaxed);
    atomic_signal_fence(memory_order_seq_cst);
    if (atomic_load_explicit(&s->theft, memory_order_acquire) == THEFT_ACK) {
        atomic_store_explicit(&s->theft, THEFT_READY, memory_order_release);
    }
}

bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    lim_sig_slot_t *s = &g_slots[tid];

    atomic_store_explicit(&s->counting, 1, memory_order_relaxed);
    atomic_signal_fence(memory_order_seq_cst);

    /* Acquire theft BEFORE reading counter/countermax (ARM64 ordering). */
    int st = atomic_load_explicit(&s->theft, memory_order_acquire);
    if (st <= THEFT_REQ) {
        uint64_t c = atomic_load_explicit(&s->counter, memory_order_relaxed);
        uint64_t cmax = atomic_load_explicit(&s->countermax, memory_order_relaxed);
        if (cmax - c >= delta) {
            atomic_store_explicit(&s->counter, c + delta, memory_order_relaxed);
            fastpath_exit(s);
            return true;
        }
    }
    fastpath_exit(s);

    os_mutex_lock(&g_gblcnt_mutex);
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
    lim_sig_slot_t *s = &g_slots[tid];

    atomic_store_explicit(&s->counting, 1, memory_order_relaxed);
    atomic_signal_fence(memory_order_seq_cst);

    int st = atomic_load_explicit(&s->theft, memory_order_acquire);
    if (st <= THEFT_REQ) {
        uint64_t c = atomic_load_explicit(&s->counter, memory_order_relaxed);
        if (c >= delta) {
            atomic_store_explicit(&s->counter, c - delta, memory_order_relaxed);
            fastpath_exit(s);
            return true;
        }
    }
    fastpath_exit(s);

    os_mutex_lock(&g_gblcnt_mutex);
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

#else
/*
 * Non-POSIX fallback (e.g., OS_WINDOWS):
 * Signal-theft requires POSIX SIGUSR1/pthread_kill. On Windows, prefer
 * 05_lim_atomic.c or implement asymmetric barriers via FlushProcessWriteBuffers().
 */
#error "06_lim_sig.c requires OS_HAS_POSIX_SIGNALS (macOS / Linux); on Windows build 05_lim_atomic.c instead."
#endif
