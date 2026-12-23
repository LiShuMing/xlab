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

/* Must be first: defines feature-test macros (_GNU_SOURCE). */
/* clang-format off */
#include "os_platform.h"
/* clang-format on */

#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>

#include "counter.h"

#if OS_HAS_POSIX_SIGNALS
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>

_Static_assert(ATOMIC_INT_LOCK_FREE == 2,
               "06_lim_sig requires lock-free _Atomic int for signal safety");
_Static_assert(ATOMIC_POINTER_LOCK_FREE == 2,
               "06_lim_sig requires lock-free pointer-sized atomics for signal safety");
_Static_assert(sizeof(pthread_t) <= sizeof(uintptr_t),
               "06_lim_sig requires pthread_t to fit in uintptr_t");

/*
 * 若已注册线程在注册后又自行屏蔽 SIGUSR1，超过该阈值仍停留在 THEFT_REQ 时撤销本次窃取，
 * 防止持有 g_gblcnt_mutex 永久死锁；正常未屏蔽线程通常在数微秒内响应。
 */
#define THEFT_REQ_TIMEOUT_NS 250000000ULL /* 250 ms */

/*
 * 4 状态信号窃取状态机（仅在慢路径回收其他线程预留时触发）：
 *   THEFT_IDLE  -> THEFT_REQ   (flusher 写 release 并发送 SIGUSR1)
 *   THEFT_REQ   -> THEFT_ACK   (目标线程信号处理函数 CAS 确认收到)
 *   THEFT_ACK   -> THEFT_READY (若未在快路径则由信号处理函数直接推进；否则由快路径退出时推进)
 *   THEFT_READY -> THEFT_IDLE  (flusher 回收并清零 counter/countermax 后写 release 恢复)
 *   THEFT_REQ   -> THEFT_IDLE  (目标线程屏蔽 SIGUSR1 超时，flusher CAS 撤销请求以防死锁)
 */
enum {
    THEFT_IDLE = 0,
    THEFT_REQ = 1,
    THEFT_ACK = 2,
    THEFT_READY = 3,
};

typedef struct {
    ALIGN_CACHE _Atomic int theft; /* 跨核同步状态字：协调 flusher、信号处理函数与快路径 */
    _Atomic int counting; /* 同线程标记：1 表示当前处于快路径读写窗口内 */
    _Atomic uint64_t counter;
    _Atomic uint64_t countermax;
    _Atomic uintptr_t owner_id; /* 原子归属标识：供信号处理器无 TLS 识别所属槽位 */
    pthread_t pthread_id;
    bool active;
} lim_sig_slot_t;

static lim_sig_slot_t g_slots[MAX_THREADS];
static os_mutex_t g_gblcnt_mutex = OS_MUTEX_INITIALIZER;
static uint64_t g_globalcountmax = (1ULL << 60);
static uint64_t g_globalcount = 0;
static uint64_t g_globalreserve = 0;
static uint64_t g_batch_max = 1024;
static struct sigaction g_prev_sigusr1;
static bool g_sigusr1_installed = false;
static pthread_key_t g_slot_key;
static pthread_once_t g_slot_key_once = PTHREAD_ONCE_INIT;
static OS_ALIGNAS(64) _Atomic uint64_t g_init_epoch = 1;
static OS_TLS int tl_tid = -1;
static OS_TLS uint64_t tl_epoch = 0;

/*
 * SIGUSR1 异步信号处理函数（仅使用 async-signal-safe 的无锁原子操作，不访问 _Thread_local）：
 * 通过 os_current_thread_token() 匹配处于 THEFT_REQ 状态的本线程槽位，
 * 若打断时不在快路径（counting == 0）直接推进至 THEFT_READY；否则停在 THEFT_ACK 交由 fastpath_exit()。
 */
static void flush_local_count_sig(int unused) {
    (void)unused;
    uintptr_t self = os_current_thread_token();
    for (int i = 0; i < MAX_THREADS; i++) {
        lim_sig_slot_t* s = &g_slots[i];
        if (atomic_load_explicit(&s->theft, memory_order_acquire) != THEFT_REQ) {
            continue;
        }
        if (atomic_load_explicit(&s->owner_id, memory_order_relaxed) != self) {
            continue;
        }
        int expected = THEFT_REQ;
        if (!atomic_compare_exchange_strong_explicit(&s->theft, &expected, THEFT_ACK,
                                                     memory_order_acq_rel, memory_order_acquire)) {
            return;
        }
        atomic_signal_fence(memory_order_seq_cst);
        if (!atomic_load_explicit(&s->counting, memory_order_relaxed)) {
            atomic_store_explicit(&s->theft, THEFT_READY, memory_order_release);
        }
        return;
    }
}

/* 解除当前线程对 SIGUSR1 的屏蔽，避免继承阻塞掩码导致信号窃取死锁。 */
static void unblock_sigusr1_self(void) {
    sigset_t unblock;
    sigemptyset(&unblock);
    sigaddset(&unblock, SIGUSR1);
    (void)pthread_sigmask(SIG_UNBLOCK, &unblock, NULL);
}

/* 将当前线程的局部计数与预留归还全局池；调用方须持有 g_gblcnt_mutex（此时本线程 theft 必为 IDLE）。 */
static void globalize_count_locked(int tid) {
    uint64_t c = atomic_load_explicit(&g_slots[tid].counter, memory_order_relaxed);
    uint64_t cmax = atomic_load_explicit(&g_slots[tid].countermax, memory_order_relaxed);
    g_globalcount += c;
    g_globalreserve -= cmax;
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
}

/* 归并槽位计数与预留并停用槽位（供正常注销与静默退出回收复用）；调用方须持有 g_gblcnt_mutex。 */
static void deactivate_slot_locked(int tid) {
    globalize_count_locked(tid);
    atomic_store_explicit(&g_slots[tid].counting, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].theft, THEFT_IDLE, memory_order_release);
    g_slots[tid].active = false;
    atomic_store_explicit(&g_slots[tid].owner_id, 0, memory_order_relaxed);
}

/* 线程未显式注销便退出时由 POSIX TSD 析构器自动回收槽位，防止残留失效 pthread_t。 */
static void slot_exit_destructor(void* val) {
    uintptr_t raw = (uintptr_t)val;
    if (raw == 0) {
        return;
    }
    int tid = (int)(raw - 1);
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    uintptr_t self = os_current_thread_token();
    unblock_sigusr1_self();
    os_mutex_lock(&g_gblcnt_mutex);
    if (g_slots[tid].active &&
        atomic_load_explicit(&g_slots[tid].owner_id, memory_order_relaxed) == self) {
        deactivate_slot_locked(tid);
    }
    os_mutex_unlock(&g_gblcnt_mutex);
}

static void init_slot_key_once(void) {
    if (pthread_key_create(&g_slot_key, slot_exit_destructor) != 0) {
        perror("pthread_key_create");
        abort();
    }
}

/*
 * 慢路径精确回收：向所有持有预留（countermax > 0）的其他活跃线程发 SIGUSR1，
 * 等待其状态机进入 THEFT_READY（acquire 同步边保证观测到最新 counter）后再清零并重置为 IDLE。
 * 若目标线程已静默退出（ESRCH）则立即回收其槽位；若目标线程在注册后主动屏蔽 SIGUSR1
 * 且超时未响应，则通过 CAS 撤销 THEFT_REQ（保留其本地预留以避免数据竞态），防止死锁全局锁。
 * 调用方须持有 g_gblcnt_mutex。
 */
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
        int rc = pthread_kill(g_slots[i].pthread_id, SIGUSR1);
        if (rc == ESRCH) {
            deactivate_slot_locked(i);
            continue;
        }
        if (rc != 0) {
            int expected = THEFT_REQ;
            if (atomic_compare_exchange_strong_explicit(&g_slots[i].theft, &expected, THEFT_IDLE,
                                                        memory_order_acq_rel,
                                                        memory_order_acquire)) {
                continue;
            }
        }
        signaled[i] = true;
        pending++;
    }

    if (pending == 0) {
        return;
    }

    uint64_t wait_start_ns = 0;
    uint64_t rounds = 0;
    while (pending > 0) {
        rounds++;
        bool check_timeout = false;
        if (rounds == 256ULL) {
            wait_start_ns = os_monotonic_ns();
        } else if (rounds > 256ULL && (rounds & 2047ULL) == 0) {
            if (os_monotonic_ns() - wait_start_ns >= THEFT_REQ_TIMEOUT_NS) {
                check_timeout = true;
            }
        }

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
            } else if (st == THEFT_REQ && ((rounds & 2047ULL) == 0)) {
                int rc = pthread_kill(g_slots[i].pthread_id, SIGUSR1);
                if (rc == ESRCH) {
                    deactivate_slot_locked(i);
                    signaled[i] = false;
                    pending--;
                } else if (check_timeout) {
                    int expected = THEFT_REQ;
                    if (atomic_compare_exchange_strong_explicit(
                                &g_slots[i].theft, &expected, THEFT_IDLE, memory_order_acq_rel,
                                memory_order_acquire)) {
                        signaled[i] = false;
                        pending--;
                    }
                }
            } else if (st == THEFT_ACK && ((rounds & 2047ULL) == 0)) {
                if (pthread_kill(g_slots[i].pthread_id, 0) == ESRCH) {
                    deactivate_slot_locked(i);
                    signaled[i] = false;
                    pending--;
                }
            }
        }
        if (pending > 0) {
            if (rounds < 256ULL) {
                os_cpu_relax();
            } else {
                os_thread_yield();
            }
        }
    }
}

/* 分配本线程局部预算并居中初始化 counter，调用方须持有 g_gblcnt_mutex。 */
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
    return (counter_info_t) {
            .name = "06_lim_sig",
            .perfbook_ref = "count_lim_sig.c",
            .category = "limit-exact-signal",
            .supports_limit = true,
            .exact_limit = true,
            .exact_read = false,
    };
}

void counter_global_init(uint64_t limit, uint64_t batch_size) {
    pthread_once(&g_slot_key_once, init_slot_key_once);
    os_mutex_lock(&g_gblcnt_mutex);
    if (!g_sigusr1_installed) {
        struct sigaction sa;
        memset(&sa, 0, sizeof(sa));
        sa.sa_handler = flush_local_count_sig;
        sigemptyset(&sa.sa_mask);
        sa.sa_flags = SA_RESTART;
        if (sigaction(SIGUSR1, &sa, &g_prev_sigusr1) != 0) {
            perror("sigaction(SIGUSR1)");
            os_mutex_unlock(&g_gblcnt_mutex);
            abort();
        }
        g_sigusr1_installed = true;
    }
    g_globalcountmax = (limit == 0) ? (1ULL << 60) : limit;
    g_batch_max = (batch_size == 0) ? 1024 : batch_size;
    g_globalcount = 0;
    g_globalreserve = 0;
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].theft, THEFT_IDLE, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].counting, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].counter, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].countermax, 0, memory_order_relaxed);
        atomic_store_explicit(&g_slots[i].owner_id, 0, memory_order_relaxed);
        g_slots[i].active = false;
    }
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    os_mutex_unlock(&g_gblcnt_mutex);
    (void)pthread_setspecific(g_slot_key, NULL);
    tl_tid = -1;
    tl_epoch = 0;
}

void counter_global_destroy(void) {
    pthread_once(&g_slot_key_once, init_slot_key_once);
    os_mutex_lock(&g_gblcnt_mutex);
    atomic_fetch_add_explicit(&g_init_epoch, 1, memory_order_release);
    for (int i = 0; i < MAX_THREADS; i++) {
        atomic_store_explicit(&g_slots[i].theft, THEFT_IDLE, memory_order_release);
        atomic_store_explicit(&g_slots[i].owner_id, 0, memory_order_relaxed);
        g_slots[i].active = false;
    }
    if (g_sigusr1_installed) {
        (void)sigaction(SIGUSR1, &g_prev_sigusr1, NULL);
        g_sigusr1_installed = false;
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    (void)pthread_setspecific(g_slot_key, NULL);
    tl_tid = -1;
    tl_epoch = 0;
}

/*
 * 注册当前线程槽位：校验边界与归属，解除 SIGUSR1 阻塞并绑定退出析构器，
 * 确保信号处理器可在无 TLS 访问前提下安全识别并响应本线程的窃取请求。
 */
void counter_thread_register(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    pthread_once(&g_slot_key_once, init_slot_key_once);
    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_relaxed);
    if (tl_epoch == epoch && tl_tid == tid && g_slots[tid].active &&
        atomic_load_explicit(&g_slots[tid].owner_id, memory_order_relaxed) == self) {
        unblock_sigusr1_self();
        os_mutex_unlock(&g_gblcnt_mutex);
        return;
    }
    if ((tl_epoch == epoch && tl_tid >= 0 && tl_tid < MAX_THREADS && tl_tid != tid) ||
        g_slots[tid].active) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return;
    }
    unblock_sigusr1_self();
    (void)pthread_setspecific(g_slot_key, (void*)(uintptr_t)(tid + 1));
    atomic_store_explicit(&g_slots[tid].theft, THEFT_IDLE, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].counting, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].counter, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].countermax, 0, memory_order_relaxed);
    atomic_store_explicit(&g_slots[tid].owner_id, self, memory_order_relaxed);
    g_slots[tid].pthread_id = pthread_self();
    g_slots[tid].active = true;
    os_mutex_unlock(&g_gblcnt_mutex);
    tl_tid = tid;
    tl_epoch = epoch;
}

void counter_thread_unregister(int tid) {
    if (tid < 0 || tid >= MAX_THREADS) {
        return;
    }
    pthread_once(&g_slot_key_once, init_slot_key_once);
    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    uint64_t epoch = atomic_load_explicit(&g_init_epoch, memory_order_relaxed);
    if (tl_epoch != epoch || tl_tid != tid) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return;
    }
    if (g_slots[tid].active &&
        atomic_load_explicit(&g_slots[tid].owner_id, memory_order_relaxed) == self) {
        deactivate_slot_locked(tid);
    }
    os_mutex_unlock(&g_gblcnt_mutex);
    (void)pthread_setspecific(g_slot_key, NULL);
    tl_tid = -1;
    tl_epoch = 0;
}

/*
 * 快路径统一出口：先以编译器屏障固定 counter 更新在 counting=0 之前，
 * 再以第二次屏障保证先清 counting 再检查 THEFT_ACK，防止与本线程 SIGUSR1 处理函数错位导致 flusher 死等。
 */
static inline void fastpath_exit(lim_sig_slot_t* s) {
    atomic_signal_fence(memory_order_seq_cst);
    atomic_store_explicit(&s->counting, 0, memory_order_relaxed);
    atomic_signal_fence(memory_order_seq_cst);
    if (atomic_load_explicit(&s->theft, memory_order_acquire) == THEFT_ACK) {
        atomic_store_explicit(&s->theft, THEFT_READY, memory_order_release);
    }
}

/*
 * 零原子 RMW 快路径：
 * 1. 先置 counting=1 + signal_fence 封锁信号处理函数直接进入 THEFT_READY；
 * 2. 以 acquire 读取 theft（ARM64 编译为 ldapr），确保在看到 flusher 的 THEFT_IDLE(release)
 *    之后再读 counter/countermax，防止乱序推测读拿到清零前的旧上限。
 */
bool counter_add(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    lim_sig_slot_t* s = &g_slots[tid];

    atomic_store_explicit(&s->counting, 1, memory_order_relaxed);
    atomic_signal_fence(memory_order_seq_cst);

    /* Acquire theft BEFORE reading counter/countermax (ARM64 ordering). */
    int st = atomic_load_explicit(&s->theft, memory_order_acquire);
    if (st <= THEFT_REQ) {
        uint64_t c = atomic_load_explicit(&s->counter, memory_order_relaxed);
        uint64_t cmax = atomic_load_explicit(&s->countermax, memory_order_relaxed);
        if (cmax >= c && cmax - c >= delta) {
            atomic_store_explicit(&s->counter, c + delta, memory_order_relaxed);
            fastpath_exit(s);
            return true;
        }
    }
    fastpath_exit(s);

    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    if (epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed) ||
        !g_slots[tid].active ||
        atomic_load_explicit(&g_slots[tid].owner_id, memory_order_relaxed) != self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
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

/* 与 counter_add 相同的非对称快/慢路径协议，保障下界 0 精确。 */
bool counter_sub(uint64_t delta) {
    int tid = tl_tid;
    uint64_t epoch = tl_epoch;
    if (tid < 0 || tid >= MAX_THREADS ||
        epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed)) {
        return false;
    }
    lim_sig_slot_t* s = &g_slots[tid];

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

    uintptr_t self = os_current_thread_token();
    os_mutex_lock(&g_gblcnt_mutex);
    if (epoch != atomic_load_explicit(&g_init_epoch, memory_order_relaxed) ||
        !g_slots[tid].active ||
        atomic_load_explicit(&g_slots[tid].owner_id, memory_order_relaxed) != self) {
        os_mutex_unlock(&g_gblcnt_mutex);
        return false;
    }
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
