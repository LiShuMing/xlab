#pragma once

/*
 * Cross-platform OS & Architecture abstraction macros for labs/counting.
 *
 * Supported / structured targets:
 *   - OS_MACOS   (Darwin / Apple Silicon & Intel)
 *   - OS_LINUX   (Linux / ARM64 & x86_64)
 *   - OS_WINDOWS (Windows / MSVC, Clang-CL, MinGW-w64)
 *
 * All platform-specific headers, feature-test macros, threading, mutexes,
 * high-resolution timers, cache-line alignment, and affinity helpers live here
 * so implementation files stay clean and portable.
 */

/* =========================================================================
 * 1. OS Detection Macros (always defined to 0 or 1 for safe #if usage)
 * ========================================================================= */
#if defined(_WIN32) || defined(_WIN64)
#define OS_WINDOWS 1
#define OS_POSIX 0
#define OS_MACOS 0
#define OS_LINUX 0
#define OS_NAME "windows"
#elif defined(__APPLE__) && defined(__MACH__)
#define OS_WINDOWS 0
#define OS_POSIX 1
#define OS_MACOS 1
#define OS_LINUX 0
#define OS_NAME "macos"
#elif defined(__linux__)
#define OS_WINDOWS 0
#define OS_POSIX 1
#define OS_MACOS 0
#define OS_LINUX 1
#define OS_NAME "linux"
#else
#error "Unsupported operating system: add an OS_* branch in common/os_platform.h"
#endif

/* =========================================================================
 * 2. Architecture Detection Macros
 * ========================================================================= */
#if defined(__aarch64__) || defined(_M_ARM64)
#define ARCH_ARM64 1
#define ARCH_X86_64 0
#define ARCH_NAME "arm64"
#elif defined(__x86_64__) || defined(_M_X64)
#define ARCH_ARM64 0
#define ARCH_X86_64 1
#define ARCH_NAME "x86_64"
#else
#define ARCH_ARM64 0
#define ARCH_X86_64 0
#define ARCH_NAME "unknown"
#endif

/* =========================================================================
 * 3. Feature Capability Macros
 * ========================================================================= */
#define OS_HAS_POSIX_SIGNALS OS_POSIX
#define OS_HAS_THREAD_AFFINITY (OS_LINUX || OS_WINDOWS)
#define OS_HAS_MACOS_QOS OS_MACOS

/* =========================================================================
 * 4. Feature-Test Macros & Platform Headers
 * ========================================================================= */
#if OS_LINUX
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#elif OS_MACOS
#ifndef _DARWIN_C_SOURCE
#define _DARWIN_C_SOURCE
#endif
#elif OS_POSIX
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#endif

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>

#if OS_WINDOWS
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <intrin.h>
#include <process.h>
#include <windows.h>
#else
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <unistd.h>
#if OS_MACOS
#include <pthread/qos.h>
#include <sys/sysctl.h>
#endif
#endif

/* =========================================================================
 * 5. Compiler, TLS, and Cache-Line Alignment Macros
 * ========================================================================= */
#if defined(_MSC_VER) && !defined(__clang__)
#define OS_TLS __declspec(thread)
#define OS_ALIGNAS(n) __declspec(align(n))
#define OS_NOINLINE __declspec(noinline)
#else
#define OS_TLS _Thread_local
#define OS_ALIGNAS(n) _Alignas(n)
#define OS_NOINLINE __attribute__((noinline))
#endif

/*
 * Apple Silicon uses 128-byte cache lines; most ARM64 Linux servers and
 * x86_64 CPUs use 64-byte L1 lines. Overridable via -DCACHE_LINE_SIZE=8|64|128.
 */
#ifndef CACHE_LINE_SIZE
#if OS_MACOS && ARCH_ARM64
#define CACHE_LINE_SIZE 128
#else
#define CACHE_LINE_SIZE 64
#endif
#endif

#define ALIGN_CACHE OS_ALIGNAS(CACHE_LINE_SIZE)

/* =========================================================================
 * 6. CPU Relax & Monotonic High-Resolution Timer
 * ========================================================================= */

/* 自旋等待提示：降低流水线空转能耗并减少对同核超线程/内存子系统的竞争。 */
static inline void os_cpu_relax(void) {
#if ARCH_ARM64
#if defined(_MSC_VER) && !defined(__clang__)
    __yield();
#else
    __asm__ __volatile__("yield" ::: "memory");
#endif
#elif ARCH_X86_64
#if defined(_MSC_VER) && !defined(__clang__)
    _mm_pause();
#else
    __asm__ __volatile__("pause" ::: "memory");
#endif
#else
    /* No-op fallback */
#endif
}

/* 返回单调递增纳秒时间戳（不受系统校时/NTP 跳变影响），用于微基准计时。 */
static inline uint64_t os_monotonic_ns(void) {
#if OS_MACOS
    return clock_gettime_nsec_np(CLOCK_UPTIME_RAW);
#elif OS_LINUX
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC_RAW, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
#elif OS_WINDOWS
    static LARGE_INTEGER freq = {0};
    if (freq.QuadPart == 0) {
        QueryPerformanceFrequency(&freq);
    }
    LARGE_INTEGER now;
    QueryPerformanceCounter(&now);
    return (uint64_t)((double)now.QuadPart * 1e9 / (double)freq.QuadPart);
#endif
}

/* 阻塞当前线程约 ms 毫秒，用于压测预热与采样窗口控制；POSIX 下自动续睡被信号打断的剩余时长。 */
static inline void os_sleep_ms(uint32_t ms) {
#if OS_WINDOWS
    Sleep(ms);
#else
    struct timespec req;
    struct timespec rem;
    req.tv_sec = (time_t)(ms / 1000U);
    req.tv_nsec = (long)((ms % 1000U) * 1000000UL);
    int saved_errno = errno;
    while (nanosleep(&req, &rem) == -1 && errno == EINTR) {
        req = rem;
    }
    errno = saved_errno;
#endif
}

/* 主动让出当前时间片，用于慢路径长时间自旋后的退避。 */
static inline void os_thread_yield(void) {
#if OS_WINDOWS
    SwitchToThread();
#else
    sched_yield();
#endif
}

/* =========================================================================
 * 7. CPU Topology & Worker Affinity / QoS
 * ========================================================================= */

/* 返回当前系统在线逻辑 CPU 总数（失败时安全回退为 1）。 */
static inline int os_cpu_count(void) {
#if OS_WINDOWS
    DWORD n = GetActiveProcessorCount(ALL_PROCESSOR_GROUPS);
    return (n > 0) ? (int)n : 1;
#else
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return (n > 0) ? (int)n : 1;
#endif
}

/* 返回性能核（P-core）数量；非异构平台或查询失败时退化为 os_cpu_count()。 */
static inline int os_perf_core_count(void) {
#if OS_MACOS
    int pcores = 0;
    size_t sz = sizeof(pcores);
    if (sysctlbyname("hw.perflevel0.physicalcpu", &pcores, &sz, NULL, 0) == 0 && pcores > 0) {
        return pcores;
    }
    return os_cpu_count();
#else
    return os_cpu_count();
#endif
}

/*
 * Tune worker thread placement for benchmarks:
 *   - macOS: prefer P-cores ONLY when total_threads <= P-core count; when
 *     total_threads exceeds P-cores, leave default QoS so macOS uses both
 *     P-cores and E-cores instead of oversubscribing P-cores.
 *   - Linux: pin thread `tid` to CPU `tid % ncpu` via pthread_setaffinity_np.
 *   - Windows: pin thread `tid` via SetThreadAffinityMask (up to 64 CPUs).
 */
static inline void os_thread_tune_worker(int tid, int total_threads) {
#if OS_MACOS
    (void)tid;
    if (total_threads <= os_perf_core_count()) {
        pthread_set_qos_class_self_np(QOS_CLASS_USER_INTERACTIVE, 0);
    }
#elif OS_LINUX
    (void)total_threads;
    int ncpu = os_cpu_count();
    cpu_set_t set;
    CPU_ZERO(&set);
    CPU_SET(tid % ncpu, &set);
    pthread_setaffinity_np(pthread_self(), sizeof(set), &set);
#elif OS_WINDOWS
    (void)total_threads;
    int ncpu = os_cpu_count();
    int cpu = tid % ncpu;
    if (cpu < (int)(sizeof(DWORD_PTR) * 8)) {
        SetThreadAffinityMask(GetCurrentThread(), ((DWORD_PTR)1) << cpu);
    }
#else
    (void)tid;
    (void)total_threads;
#endif
}

/* =========================================================================
 * 8. Cross-OS Mutex (static-initializable on POSIX and Windows)
 * 约束：非可重入互斥锁；同一线程重复加锁将导致死锁。
 * ========================================================================= */
#if OS_WINDOWS
typedef SRWLOCK os_mutex_t;
#define OS_MUTEX_INITIALIZER SRWLOCK_INIT

/* 获取互斥锁（Windows SRWLOCK 独占模式，支持静态初始化）。 */
static inline void os_mutex_lock(os_mutex_t* m) {
    AcquireSRWLockExclusive(m);
}

/* 释放互斥锁。 */
static inline void os_mutex_unlock(os_mutex_t* m) {
    ReleaseSRWLockExclusive(m);
}
#else
typedef pthread_mutex_t os_mutex_t;
#define OS_MUTEX_INITIALIZER PTHREAD_MUTEX_INITIALIZER

/* 获取互斥锁。 */
static inline void os_mutex_lock(os_mutex_t* m) {
    pthread_mutex_lock(m);
}

/* 释放互斥锁。 */
static inline void os_mutex_unlock(os_mutex_t* m) {
    pthread_mutex_unlock(m);
}
#endif

/* =========================================================================
 * 9. Cross-OS Thread Wrapper
 * 约定：os_thread_create 返回 0 表示成功、非 0 表示失败；成功创建的线程须由
 * os_thread_join 回收句柄，避免资源泄漏。
 * ========================================================================= */
typedef void* (*os_thread_fn_t)(void*);

#if OS_WINDOWS
typedef struct {
    HANDLE handle;
} os_thread_t;

typedef struct {
    os_thread_fn_t fn;
    void* arg;
} os_win_thread_start_t;

static unsigned __stdcall os_win_thread_trampoline(void* raw) {
    os_win_thread_start_t* s = (os_win_thread_start_t*)raw;
    os_thread_fn_t fn = s->fn;
    void* arg = s->arg;
    free(s);
    (void)fn(arg);
    return 0;
}

static inline int os_thread_create(os_thread_t* t, os_thread_fn_t fn, void* arg) {
    os_win_thread_start_t* s = (os_win_thread_start_t*)malloc(sizeof(*s));
    if (!s) {
        return -1;
    }
    s->fn = fn;
    s->arg = arg;
    uintptr_t h = _beginthreadex(NULL, 0, os_win_thread_trampoline, s, 0, NULL);
    if (h == 0) {
        free(s);
        return -1;
    }
    t->handle = (HANDLE)h;
    return 0;
}

static inline int os_thread_join(os_thread_t t) {
    WaitForSingleObject(t.handle, INFINITE);
    CloseHandle(t.handle);
    return 0;
}
#else
typedef pthread_t os_thread_t;

static inline int os_thread_create(os_thread_t* t, os_thread_fn_t fn, void* arg) {
    return pthread_create(t, NULL, fn, arg);
}

static inline int os_thread_join(os_thread_t t) {
    return pthread_join(t, NULL);
}
#endif

/* 返回当前线程的非零不透明标识，用于槽位归属校验（不访问 TLS，POSIX 下可用于信号上下文）。 */
static inline uintptr_t os_current_thread_token(void) {
#if OS_WINDOWS
    uintptr_t id = (uintptr_t)GetCurrentThreadId();
#else
    uintptr_t id = (uintptr_t)pthread_self();
#endif
    return (id == 0) ? (uintptr_t)1 : id;
}
