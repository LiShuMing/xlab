/*
 * T0: Global Atomic Counter (perfbook: CodeSamples/count/count_atomic.c)
 *
 * All threads contend on a single shared cache line via atomic RMW.
 * On ARM64, compiling with -mcpu=generic -march=armv8-a+nolse vs
 * -march=armv8.1-a directly exposes LL/SC (ldxr/stxr) vs LSE (ldadd).
 */

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>

#include "counter.h"

/* 独占单条缓存行，避免与邻近静态全局变量发生无关伪共享。 */
typedef struct {
    ALIGN_CACHE _Atomic uint64_t value;
} aligned_atomic_t;

static aligned_atomic_t g_counter;

counter_info_t counter_info(void) {
    return (counter_info_t) {
            .name = "01_atomic",
            .perfbook_ref = "count_atomic.c",
            .category = "global-atomic",
            .supports_limit = false,
            .exact_limit = false,
            .exact_read = true,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    (void)limit;
    (void)batch_size;
    atomic_store_explicit(&g_counter.value, 0, memory_order_relaxed);
}

void counter_global_destroy(void) {}
void counter_thread_register(int tid) {
    (void)tid;
}
void counter_thread_unregister(int tid) {
    (void)tid;
}

/* 仅需保证计数原子性，无需跨地址可见序，使用 relaxed 避免额外屏障。 */
bool counter_add(uint64_t delta) {
    atomic_fetch_add_explicit(&g_counter.value, delta, memory_order_relaxed);
    return true;
}

bool counter_sub(uint64_t delta) {
    atomic_fetch_sub_explicit(&g_counter.value, delta, memory_order_relaxed);
    return true;
}

/* 单点原子读取，无上限实现下直接返回瞬时精确值。 */
uint64_t counter_read(void) {
    return atomic_load_explicit(&g_counter.value, memory_order_relaxed);
}
