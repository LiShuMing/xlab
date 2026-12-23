/*
 * T3: Atomic Fast-Path Exact Limit Counter
 * (perfbook: CodeSamples/count/count_lim_atomic.c)
 *
 * Packs (counter, countermax) into a single 64-bit atomic word per thread
 * (low 32 bits = counter, high 32 bits = countermax).
 * Fully portable across macOS, Linux, and Windows (no POSIX signals needed).
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>
#include <stdbool.h>

#include "counter.h"

/* 局部打包字段单侧上限（留出最高位防 32 位算术溢出）。 */
#define MAX_LOCAL_PACKED ((uint64_t)0x7FFFFFFFULL)

/* 每线程将 (counter, countermax) 合并进单字 cm，使远端线程可原子整字窃取归零。 */
typedef struct {
    ALIGN_CACHE _Atomic uint64_t cm;
    uintptr_t owner_id;
    bool active;
} lim_atomic_slot_t;

static lim_atomic_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static OS_ALIGNAS(64) _Atomic uint64_t g_init_epoch = 1;
static OS_TLS int tl_tid = -1;
static OS_TLS uint64_t tl_epoch = 0;

/* 将 32 位 (counter, countermax) 打包为低 32 位 / 高 32 位，避免字节序与严格别名问题。 */
static inline uint64_t pack_cm(uint32_t c, uint32_t cmax) {
    return ((uint64_t)cmax << 32) | (uint64_t)c;
}

/* 解包单字 cm 中的局部计数 c 与局部上限 cmax。 */
static inline void unpack_cm(uint64_t v, uint32_t* c, uint32_t* cmax) {
    *c = (uint32_t)(v & 0xFFFFFFFFULL);
    *cmax = (uint32_t)(v >> 32);
}

/* 原子清零本线程打包字并将 (c, cmax) 归还全局池；调用方须持有 g_gblcnt_mutex。 */
static void globalize_count_locked(int tid) {
    uint64_t old = atomic_exchange_explicit(&g_slots[tid].cm, 0, memory_order_acq_rel);
    uint32_t c, cmax;
    unpack_cm(old, &c, &cmax);
    g_globalcount += c;
    g_globalreserve -= cmax;
}

/*
 * 精确上下界核心：通过 atomic_exchange(0, acq_rel) 原子“偷回”所有活跃线程的局部预留。
 * 与目标线程快路径 CAS 互斥：谁先成功谁负责记账，保证计数严格守恒、零丢数。
 * 调用方须持有 g_gblcnt_mutex。
 */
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

/* 重新分配本线程打包预算；使用 release 写发布给后续可能发生窃取的慢路径线程。 */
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
    atomic_store_explicit(&g_slots[tid].cm, pack_cm((uint32_t)move, (uint32_t)new_max),
                          memory_order_release);
}

counter_info_t counter_info(void) {
    return (counter_info_t) {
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
    atomic_store_explicit(&g_slots[tid].cm, 0, memory_order_relaxed);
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
 * 快路径：对本线程私有 cm 做本地无竞争 CAS（仅在被慢路径 flush 抢走时才重试/回退）。
 * 慢路径：全局剩余不足时调用 flush_local_count_locked() 回收全部预留，保证精确上限。
 */
bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    if (delta <= MAX_LOCAL_PACKED) {
        uint64_t old = atomic_load_explicit(&g_slots[tid].cm, memory_order_relaxed);
        for (;;) {
            uint32_t c, cmax;
            unpack_cm(old, &c, &cmax);
            if (cmax < c || (uint64_t)(cmax - c) < delta) {
                break;
            }
            uint64_t next = pack_cm(c + (uint32_t)delta, cmax);
            if (atomic_compare_exchange_weak_explicit(&g_slots[tid].cm, &old, next,
                                                      memory_order_relaxed, memory_order_relaxed)) {
                return true;
            }
        }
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

/* 与 counter_add 对称：本地余额不足时进入慢路径，必要时回收全部线程计数以保证精确下界 0。 */
bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    if (delta <= MAX_LOCAL_PACKED) {
        uint64_t old = atomic_load_explicit(&g_slots[tid].cm, memory_order_relaxed);
        for (;;) {
            uint32_t c, cmax;
            unpack_cm(old, &c, &cmax);
            if ((uint64_t)c < delta) {
                break;
            }
            uint64_t next = pack_cm(c - (uint32_t)delta, cmax);
            if (atomic_compare_exchange_weak_explicit(&g_slots[tid].cm, &old, next,
                                                      memory_order_relaxed, memory_order_relaxed)) {
                return true;
            }
        }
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
