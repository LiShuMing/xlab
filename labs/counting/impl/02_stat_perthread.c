/*
 * T1a: Statistical Per-Thread Counter (perfbook: CodeSamples/count/count_stat.c)
 *
 * Each thread updates its own slot using plain non-RMW relaxed load+store
 * (equivalent to READ_ONCE/WRITE_ONCE). Reads sum active slots 0..max_tid.
 *
 * Compile with -DCACHE_LINE_SIZE=8, 64, 128 on Apple Silicon (128B lines)
 * to observe false sharing directly.
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>

#include "counter.h"

/* 每线程独占一个按 CACHE_LINE_SIZE 对齐的槽位，消除核间伪共享。 */
typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} stat_slot_t;

static stat_slot_t g_slots[MAX_THREADS];
/* 单调递增的初始化纪元，使跨 counter_global_init() 遗留的旧线程 TLS 立即失效。 */
static OS_ALIGNAS(64) _Atomic uint64_t g_init_epoch = 1;
/* 单调递增的已注册最大 tid，使 counter_read() 仅扫描活跃前缀 [0, g_max_tid]。 */
static OS_ALIGNAS(64) _Atomic int g_max_tid = -1;
/* 每槽位当前持有者线程标识（0 表示空闲），防止重复注册覆写或跨线程注销。 */
static _Atomic uintptr_t g_slot_owners[MAX_THREADS];
static OS_TLS int tl_tid = -1;
static OS_TLS uint64_t tl_epoch = 0;

counter_info_t counter_info(void) {
    return (counter_info_t) {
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
        atomic_store_explicit(&g_slot_owners[i], 0, memory_order_relaxed);
    }
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    tl_tid = -1;
    tl_epoch = 0;
}

void counter_global_destroy(void) {
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    tl_tid = -1;
    tl_epoch = 0;
}

/*
 * 绑定线程槽位并以 CAS(release) 推进 g_max_tid，与 counter_read() 中的
 * acquire 读配对，保证读线程看到新槽位上界时不会漏读先前初始化的槽位。
 */
void counter_thread_register(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_acquire);
    uintptr_t self = os_current_thread_token();
    if (tl_epoch == epoch && tl_tid == tid &&
        atomic_load_explicit(&g_slot_owners[tid], memory_order_relaxed) == self) {
        return;
    }
    if (tl_epoch == epoch && tl_tid >= 0 && tl_tid < MAX_THREADS && tl_tid != tid) {
        return;
    }
    uintptr_t expected = 0;
    if (!atomic_compare_exchange_strong_explicit(&g_slot_owners[tid], &expected, self,
                                                 memory_order_acq_rel, memory_order_acquire)) {
        return;
    }
    tl_tid = tid;
    tl_epoch = epoch;
    int prev = atomic_load_explicit(&g_max_tid, memory_order_relaxed);
    while (tid > prev &&
           !atomic_compare_exchange_weak_explicit(&g_max_tid, &prev, tid, memory_order_release,
                                                  memory_order_relaxed)) {
    }
}

void counter_thread_unregister(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_acquire);
    if (tl_epoch != epoch || tl_tid != tid) {
        return;
    }
    uintptr_t self = os_current_thread_token();
    (void)atomic_compare_exchange_strong_explicit(&g_slot_owners[tid], &self, (uintptr_t)0,
                                                  memory_order_release, memory_order_relaxed);
    tl_tid = -1;
    tl_epoch = 0;
}

/*
 * 单写者快路径：仅当前线程写 g_slots[tid]，用非 RMW 的 relaxed 读-加-写即可，
 * 避免原子 RMW 指令开销，同时对并发 counter_read() 保持 C11 无数据竞态。
 */
bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    if (tid < 0 || tid >= MAX_THREADS ||
        tl_epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    uint64_t cur = atomic_load_explicit(&g_slots[tid].value, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].value, cur + delta, memory_order_relaxed);
    return true;
}

bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    if (tid < 0 || tid >= MAX_THREADS ||
        tl_epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    uint64_t cur = atomic_load_explicit(&g_slots[tid].value, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].value, cur - delta, memory_order_relaxed);
    return true;
}

/* 汇总 [0, max_tid] 槽位；并发写入下结果为近似快照，静止后精确。 */
uint64_t counter_read(void) {
    int max_tid = atomic_load_explicit(&g_max_tid, memory_order_acquire);
    if (max_tid >= MAX_THREADS) {
        max_tid = MAX_THREADS - 1;
    }
    uint64_t sum = 0;
    for (int i = 0; i <= max_tid; i++) {
        sum += atomic_load_explicit(&g_slots[i].value, memory_order_relaxed);
    }
    return sum;
}
