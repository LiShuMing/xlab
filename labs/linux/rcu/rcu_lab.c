/*
 * rcu_lab.c — a userspace mirror of how the Linux RCU grace-period kthread
 * learns that "every CPU has passed a quiescent state", and of who notices a
 * CPU that never does.
 *
 * Kernel counterparts (linux 7.0.0, 1d51b370a0f8):
 *   1. self-report      rcu_qs() -> rcu_report_qs_rdp() -> rcu_report_qs_rnp()
 *                       kernel/rcu/tree_plugin.h:298, tree.c:2443, tree.c:2339
 *   2. forced QS        rcu_gp_fqs_loop() -> force_qs_rnp() ->
 *                       rcu_watching_snap_recheck() -> resched_cpu()
 *                       tree.c:2064, :2732, :855, :2783, sched/core.c:1243
 *   3. stall detection  check_cpu_stall() on the scheduler tick
 *                       tree_stall.h:772, called from rcu_pending()
 *                       tree.c:3679; prints at tree_stall.h:656
 *
 * Here a "CPU" is a pthread, a quiescent state is "this thread is not in a
 * read-side critical section and recorded that", and the forced-QS IPI is a
 * signal delivered to that thread (a signal only reaches a thread that is not
 * blocking it -- which is exactly the condition under which the kernel's
 * resched IPI also fails).
 *
 * The important structural point: the grace-period kthread never "asks" the
 * CPUs anything.  It reads a bitmap of still-outstanding CPUs; a CPU clears
 * its own bit when it passes a quiescent state.  Nobody can clear a bit for a
 * CPU that refuses to run any code -- that case is caught by a *peer CPU's*
 * timer tick, not by the kthread.
 *
 * Build:  make -C labs/linux rcu        # output: labs/linux/bin/rcu_lab
 * Run:    ./labs/linux/bin/rcu_lab      # all three scenarios
 */
#define _GNU_SOURCE
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <signal.h>
#include <stdarg.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MAX_TASKS 8
#define SIGVAL_IDX_BITS 8
#define SIGVAL_IDX_MASK ((uintptr_t)((1U << SIGVAL_IDX_BITS) - 1U))

/* C11 §7.14.1.1p5: only always-lock-free atomics are async-signal-safe. */
_Static_assert(ATOMIC_INT_LOCK_FREE == 2 && ATOMIC_LONG_LOCK_FREE == 2,
               "sigrcu_handler requires always lock-free atomic_int and atomic_long");
_Static_assert(MAX_TASKS <= (1 << SIGVAL_IDX_BITS), "SIGVAL_IDX_BITS must cover MAX_TASKS");

/* ---- what the kernel keeps per CPU (struct rcu_data) -------------------- */
typedef enum { NORMAL, BUSY_UNMASKED, BUSY_BLOCKED } cpu_mode_t;

typedef struct {
    pthread_t tid;
    const char* name;
    atomic_long qs_seq;   /* rcu_data.gp_seq: last GP this CPU reported for */
    atomic_int in_read;   /* rcu_read_lock nesting (preemptible RCU blocker) */
    atomic_int self_qs;   /* reported on its own vs. forced */
    atomic_int forced_qs; /* reported from the signal handler */
    int mode;             /* how this "CPU" behaves */
    int started;          /* non-zero once pthread_create succeeded (main thread) */
} rcu_cpu_t;

typedef struct {
    int idx;
    cpu_mode_t mode;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int ready;
    int init_err;
} reader_arg_t;

static rcu_cpu_t cpus[MAX_TASKS];
static atomic_int nr_cpus;

/* ---- what the kernel keeps globally (struct rcu_state) ------------------ */
static atomic_long gp_seq;       /* current grace-period sequence */
static atomic_long force_target; /* active GP the kthread is trying to close (0 if idle) */

static atomic_int g_stop;
static atomic_long g_gp_start;
static atomic_long g_stall_deadline; /* rcu_state.jiffies_stall */
static atomic_int g_gp_nr_cpus;      /* CPU count snapshot for the active GP */

/*
 * Sequence-tagged stall lifecycle word replacing separate untagged g_in_gp and
 * g_stall_claimed booleans so cross-GP TOCTOU, phantom stalls, and torn
 * metadata reads cannot happen:
 *   0                         -> STALL_PHASE_IDLE (no active GP)
 *   (target << 2) | ACTIVE    -> GP `target` active, stall unclaimed
 *   (target << 2) | REPORTING -> winning ticker is reading metadata & logging
 *   (target << 2) | REPORTED  -> winning ticker finished; gp_round() may exit
 */
enum {
    STALL_PHASE_IDLE = 0,
    STALL_PHASE_ACTIVE = 1,
    STALL_PHASE_REPORTING = 2,
    STALL_PHASE_REPORTED = 3,
};
static atomic_long g_stall_state;

static long stall_ms = 500;    /* scaled-down rcu_cpu_stall_timeout */
static long first_fqs_ms = 50; /* jiffies_till_first_fqs */

/* Monotonic GP sequence last recorded by sigrcu_handler() for each CPU. */
static atomic_long handler_reported[MAX_TASKS];

/* Per-thread CPU slot index so sigrcu_handler() verifies target-thread delivery. */
static _Thread_local int tls_cpu_idx = -1;

static long t_start;

static inline long stall_state_make(long target, int phase) {
    return (long)(((unsigned long)target << 2) | ((unsigned long)phase & 3UL));
}

static inline long stall_state_target(long st) {
    return (long)((unsigned long)st >> 2);
}

static inline int stall_state_phase(long st) {
    return (int)((unsigned long)st & 3UL);
}

static inline void* encode_sigval(long target, int idx) {
    uintptr_t raw = ((uintptr_t)target << SIGVAL_IDX_BITS) | ((uintptr_t)idx & SIGVAL_IDX_MASK);
    return (void*)raw;
}

/* Advance *dst monotonically to at least val; async-signal-safe when lock-free. */
static void atomic_advance_max(atomic_long* dst, long val) {
    long cur = atomic_load_explicit(dst, memory_order_acquire);
    while (val > cur) {
        if (atomic_compare_exchange_weak_explicit(dst, &cur, val, memory_order_acq_rel,
                                                  memory_order_acquire)) {
            break;
        }
    }
}

static const char* err_str(int errnum, char* buf, size_t buflen) {
    /* _GNU_SOURCE selects the GNU strerror_r() variant returning char*. */
    return strerror_r(errnum, buf, buflen);
}

static long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

static void logmsg(const char* fmt, ...) {
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    printf("[rcu_lab %6ldms] %s\n", now_ms() - t_start, buf);
}

/* ---- the "resched_cpu() hammer": an async signal ------------------------ */
static void sigrcu_handler(int sig, siginfo_t* info, void* uc) {
    (void)sig;
    (void)uc;
    int saved_errno = errno;

    /* Reject external, non-queued, or malformed signals before indexing cpus[]. */
    if (!info || info->si_code != SI_QUEUE || info->si_pid != getpid()) {
        errno = saved_errno;
        return;
    }

    uintptr_t raw = (uintptr_t)info->si_value.sival_ptr;
    uintptr_t raw_idx = raw & SIGVAL_IDX_MASK;
    uintptr_t raw_target = raw >> SIGVAL_IDX_BITS;
    if (raw_idx >= MAX_TASKS || raw_target == 0 || raw_target > (uintptr_t)LONG_MAX) {
        errno = saved_errno;
        return;
    }

    int idx = (int)raw_idx;
    if (idx >= atomic_load_explicit(&nr_cpus, memory_order_acquire) || tls_cpu_idx != idx) {
        errno = saved_errno;
        return;
    }

    long sig_target = (long)raw_target;
    if (sig_target != atomic_load_explicit(&force_target, memory_order_acquire)) {
        errno = saved_errno;
        return;
    }

    rcu_cpu_t* c = &cpus[idx];

    /*
     * A CPU inside a read-side critical section cannot pass a QS (kernel:
     * rcu_preempt_blocked_readers_cgp()).  A loop that blocks signals never
     * receives us at all -- that is the stall case.
     */
    if (atomic_load_explicit(&c->in_read, memory_order_acquire) == 0) {
        long cur = atomic_load_explicit(&c->qs_seq, memory_order_acquire);
        while (sig_target > cur &&
               atomic_load_explicit(&force_target, memory_order_acquire) == sig_target) {
            if (atomic_compare_exchange_weak_explicit(&c->qs_seq, &cur, sig_target,
                                                      memory_order_acq_rel,
                                                      memory_order_acquire)) {
                atomic_fetch_add_explicit(&c->forced_qs, 1, memory_order_relaxed);
                atomic_advance_max(&handler_reported[idx], sig_target);
                break;
            }
        }
    }

    errno = saved_errno;
}

/*
 * check_cpu_stall(), run from the scheduler tick of a CPU that is healthy.
 *
 * Note what this is NOT: it is not the grace-period kthread.  Every CPU's
 * tick calls rcu_pending() -> check_cpu_stall(); the first one to find
 * jiffies >= rcu_state.jiffies_stall wins a cmpxchg() and prints the report.
 * If its own bitmap bit is still set it dumps its own stack ("self-detected"),
 * otherwise it prints the *other* CPUs whose bits are still set and NMI-dumps
 * them.
 */
static void maybe_check_stall(int ticker_idx) {
    long st = atomic_load_explicit(&g_stall_state, memory_order_acquire);
    if (stall_state_phase(st) != STALL_PHASE_ACTIVE) return;

    long target = stall_state_target(st);
    long deadline = atomic_load_explicit(&g_stall_deadline, memory_order_relaxed);
    if (now_ms() < deadline) return;

    /* Avoid claiming a phantom stall if every CPU in this GP already reported QS. */
    int pre_ncpus = atomic_load_explicit(&g_gp_nr_cpus, memory_order_relaxed);
    if (pre_ncpus > MAX_TASKS) pre_ncpus = MAX_TASKS;
    int any_pending = 0;
    for (int i = 0; i < pre_ncpus; i++) {
        if (atomic_load_explicit(&cpus[i].qs_seq, memory_order_acquire) < target) {
            any_pending = 1;
            break;
        }
    }
    if (!any_pending) return;

    long expected = st;
    if (!atomic_compare_exchange_strong_explicit(
            &g_stall_state, &expected, stall_state_make(target, STALL_PHASE_REPORTING),
            memory_order_acq_rel, memory_order_acquire)) {
        return; /* another CPU's tick got here first, or this GP already closed */
    }

    /*
     * While g_stall_state is (target, STALL_PHASE_REPORTING), gp_round() waits
     * before returning or starting the next GP, so GP metadata and cpus[0..ncpus-1]
     * remain frozen and tear-free for the entire report.
     */
    long gps = atomic_load_explicit(&g_gp_start, memory_order_relaxed);
    int ncpus = atomic_load_explicit(&g_gp_nr_cpus, memory_order_relaxed);
    int self = atomic_load_explicit(&cpus[ticker_idx].qs_seq, memory_order_acquire) < target;

    logmsg("  tick on %s: jiffies >= jiffies_stall -> check_cpu_stall() "
           "claims the report (self_detected=%d)",
           cpus[ticker_idx].name, self);
    for (int i = 0; i < ncpus; i++) {
        if (atomic_load_explicit(&cpus[i].qs_seq, memory_order_acquire) >= target) continue;
        logmsg("INFO: rcu_lab detected stall on %s (g=%ld, %ld ms into GP, "
               "in_read=%d, irqs_masked=%d)",
               cpus[i].name, target, now_ms() - gps,
               atomic_load_explicit(&cpus[i].in_read, memory_order_relaxed),
               cpus[i].mode == BUSY_BLOCKED);
    }

    atomic_store_explicit(&g_stall_state, stall_state_make(target, STALL_PHASE_REPORTED),
                          memory_order_release);
}

/* ---- readers ------------------------------------------------------------ */
static void rcu_read_lock(int idx) {
    atomic_fetch_add_explicit(&cpus[idx].in_read, 1, memory_order_acq_rel);
}

static void rcu_read_unlock(int idx) {
    /* Only exiting the outermost read-side critical section reaches a QS. */
    if (atomic_fetch_sub_explicit(&cpus[idx].in_read, 1, memory_order_acq_rel) != 1) return;

    /* Passing through a quiescent state: advance qs_seq monotonically via CAS. */
    long g = atomic_load_explicit(&gp_seq, memory_order_acquire);
    long cur = atomic_load_explicit(&cpus[idx].qs_seq, memory_order_acquire);
    while (g > cur) {
        if (atomic_compare_exchange_weak_explicit(&cpus[idx].qs_seq, &cur, g, memory_order_acq_rel,
                                                  memory_order_acquire)) {
            atomic_fetch_add_explicit(&cpus[idx].self_qs, 1, memory_order_relaxed);
            logmsg("  %s: self-reported QS at g=%ld", cpus[idx].name, g);
            break;
        }
    }
}

static void* reader_thread(void* arg_ptr) {
    reader_arg_t* a = arg_ptr;
    int idx = a->idx;
    cpu_mode_t mode = a->mode;
    tls_cpu_idx = idx;

    /*
     * start_cpu() creates every reader with SIGRTMIN already blocked so a
     * BUSY_BLOCKED ("IRQs masked") thread can never observe SIGRTMIN before
     * masking completes.  Non-blocked readers explicitly unblock SIGRTMIN
     * before signaling readiness to start_cpu().
     */
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGRTMIN);
    int sig_how = (mode == BUSY_BLOCKED) ? SIG_BLOCK : SIG_UNBLOCK;
    int err = pthread_sigmask(sig_how, &set, NULL);

    int lock_rc = pthread_mutex_lock(&a->mu);
    if (lock_rc == 0) {
        a->init_err = err;
        a->ready = 1;
        (void)pthread_cond_signal(&a->cv);
        (void)pthread_mutex_unlock(&a->mu);
    }

    if (err != 0 || lock_rc != 0) return NULL;

    if (mode == NORMAL) {
        while (!atomic_load_explicit(&g_stop, memory_order_acquire)) {
            rcu_read_lock(idx);
            usleep(2000 + idx * 1000); /* critical section */
            rcu_read_unlock(idx);
            if (atomic_load_explicit(&g_stop, memory_order_acquire)) break;
            usleep(5000);
            maybe_check_stall(idx); /* this CPU's tick */
        }
    } else {
        /* a long in-kernel loop with no quiescent state and no cond_resched() */
        while (!atomic_load_explicit(&g_stop, memory_order_acquire)) {
        }
    }
    return NULL;
}

/* ---- the grace-period kthread ------------------------------------------ */
static int gp_round(long* out_forced, long* out_stalled) {
    int gp_cpus = atomic_load_explicit(&nr_cpus, memory_order_acquire);
    long target = atomic_fetch_add_explicit(&gp_seq, 1, memory_order_acq_rel) + 1;
    if (target <= 0 || target > (LONG_MAX >> 2) ||
        (unsigned long)target > (UINTPTR_MAX >> SIGVAL_IDX_BITS)) {
        logmsg("gp_round: grace-period sequence overflow (%ld)", target);
        return -1;
    }

    long t0 = now_ms();
    long last_force_log = 0; /* kernel: last_fqs_resched + jtsq throttle */
    int forced_this_gp = 0, fqs_round = 0;
    int stalled = 0;

    atomic_store_explicit(&g_gp_start, t0, memory_order_relaxed);
    atomic_store_explicit(&g_stall_deadline, t0 + stall_ms, memory_order_relaxed);
    atomic_store_explicit(&g_gp_nr_cpus, gp_cpus, memory_order_relaxed);
    atomic_store_explicit(&force_target, target, memory_order_release);
    atomic_store_explicit(&g_stall_state, stall_state_make(target, STALL_PHASE_ACTIVE),
                          memory_order_release);
    logmsg("g=%ld GP start (bits set for all %d CPUs, stall deadline %ld ms)", target, gp_cpus,
           stall_ms);

    for (;;) {
        /* qsmask: any CPU that has not yet reported for this GP? */
        int pending = 0;
        for (int i = 0; i < gp_cpus; i++) {
            if (atomic_load_explicit(&cpus[i].qs_seq, memory_order_acquire) < target) {
                pending++;
            }
        }
        if (!pending) {
            long expected = stall_state_make(target, STALL_PHASE_ACTIVE);
            if (!atomic_compare_exchange_strong_explicit(&g_stall_state, &expected,
                                                         STALL_PHASE_IDLE, memory_order_acq_rel,
                                                         memory_order_acquire)) {
                /*
                 * A ticker claimed the report just as the last CPU checked in;
                 * wait for it to finish before closing GP metadata.
                 */
                while (atomic_load_explicit(&g_stall_state, memory_order_acquire) !=
                       stall_state_make(target, STALL_PHASE_REPORTED)) {
                    usleep(1000);
                }
                atomic_store_explicit(&g_stall_state, STALL_PHASE_IDLE, memory_order_release);
            }
            stalled = 0;
            break;
        }

        long st = atomic_load_explicit(&g_stall_state, memory_order_acquire);
        if (st == stall_state_make(target, STALL_PHASE_REPORTED)) {
            atomic_store_explicit(&g_stall_state, STALL_PHASE_IDLE, memory_order_release);
            stalled = 1;
            break;
        }
        if (st == stall_state_make(target, STALL_PHASE_REPORTING)) {
            /* Winning ticker is still logging; wait before tearing down or advancing GP. */
            usleep(1000);
            continue;
        }

        /*
         * rcu_gp_fqs_loop(): sleep on a timeout (jiffies_till_first_fqs),
         * wake up, look at the bitmap, force those CPUs that are still set.
         * The kthread never blocks forever waiting for "everyone to report".
         */
        usleep((useconds_t)(fqs_round == 0 ? first_fqs_ms : 20) * 1000);
        fqs_round++;

        for (int i = 0; i < gp_cpus; i++) {
            if (stall_state_phase(atomic_load_explicit(&g_stall_state, memory_order_acquire)) !=
                STALL_PHASE_ACTIVE) {
                break;
            }
            if (atomic_load_explicit(&cpus[i].qs_seq, memory_order_acquire) >= target) continue;
            if (atomic_load_explicit(&handler_reported[i], memory_order_acquire) >= target) {
                continue;
            }
            /*
             * rcu_watching_snap_recheck(): set rcu_urgent_qs, then (once
             * past jiffies_resched) return -1 so force_qs_rnp() runs
             * resched_cpu().  The kernel rate-limits this to once per
             * jiffies_to_sched_qs; we log at most every 200 ms so a stuck
             * CPU does not flood the console.
             */
            if (now_ms() - last_force_log >= 200) {
                logmsg("  %s: still in qsmask -> force QS (resched IPI analogue)", cpus[i].name);
                last_force_log = now_ms();
            }
            union sigval sv;
            sv.sival_ptr = encode_sigval(target, i);
            int rc = pthread_sigqueue(cpus[i].tid, SIGRTMIN, sv);
            if (rc == 0) {
                forced_this_gp++;
            } else {
                char errbuf[128];
                logmsg("  %s: cannot signal (%s) -- CPU will not be interrupted", cpus[i].name,
                       err_str(rc, errbuf, sizeof(errbuf)));
            }
        }
    }

    atomic_store_explicit(&force_target, 0, memory_order_release);
    long dt = now_ms() - t0;
    if (!stalled) {
        logmsg("g=%ld GP end (%ld ms, forced=%d)", target, dt, forced_this_gp);
    } else {
        logmsg("g=%ld still waiting after %ld ms (forced=%d): the real GP "
               "kthread does NOT stop on a stall -- it keeps forcing until the "
               "CPU checks in or someone fixes it",
               target, dt, forced_this_gp);
    }

    if (out_forced) *out_forced += forced_this_gp;
    if (out_stalled) *out_stalled += stalled;
    return stalled;
}

static int start_cpu(int idx, const char* name, cpu_mode_t mode) {
    char errbuf[128];
    if (idx < 0 || idx >= MAX_TASKS || !name) {
        logmsg("start_cpu: invalid argument (idx=%d, valid 0..%d)", idx, MAX_TASKS - 1);
        return EINVAL;
    }

    rcu_cpu_t* c = &cpus[idx];
    if (c->started) {
        logmsg("start_cpu(%s): slot %d already started", name, idx);
        return EBUSY;
    }

    c->name = name;
    c->mode = (int)mode;
    atomic_store_explicit(&c->qs_seq, 0, memory_order_relaxed);
    atomic_store_explicit(&c->in_read, 0, memory_order_relaxed);
    atomic_store_explicit(&c->self_qs, 0, memory_order_relaxed);
    atomic_store_explicit(&c->forced_qs, 0, memory_order_relaxed);
    atomic_store_explicit(&handler_reported[idx], 0, memory_order_relaxed);

    reader_arg_t arg;
    memset(&arg, 0, sizeof(arg));
    arg.idx = idx;
    arg.mode = mode;

    int rc = pthread_mutex_init(&arg.mu, NULL);
    if (rc != 0) {
        logmsg("start_cpu(%s): pthread_mutex_init failed (%s)", name,
               err_str(rc, errbuf, sizeof(errbuf)));
        return rc;
    }
    rc = pthread_cond_init(&arg.cv, NULL);
    if (rc != 0) {
        logmsg("start_cpu(%s): pthread_cond_init failed (%s)", name,
               err_str(rc, errbuf, sizeof(errbuf)));
        (void)pthread_mutex_destroy(&arg.mu);
        return rc;
    }

    /* Block SIGRTMIN around pthread_create so the child inherits it blocked. */
    sigset_t set, oldset;
    sigemptyset(&set);
    sigaddset(&set, SIGRTMIN);
    rc = pthread_sigmask(SIG_BLOCK, &set, &oldset);
    if (rc != 0) {
        logmsg("start_cpu(%s): pthread_sigmask failed (%s)", name,
               err_str(rc, errbuf, sizeof(errbuf)));
        (void)pthread_cond_destroy(&arg.cv);
        (void)pthread_mutex_destroy(&arg.mu);
        return rc;
    }

    rc = pthread_create(&c->tid, NULL, reader_thread, &arg);
    int mask_rc = pthread_sigmask(SIG_SETMASK, &oldset, NULL);
    if (mask_rc != 0) {
        logmsg("start_cpu(%s): pthread_sigmask restore failed (%s)", name,
               err_str(mask_rc, errbuf, sizeof(errbuf)));
    }
    if (rc != 0) {
        logmsg("start_cpu(%s): pthread_create failed (%s)", name,
               err_str(rc, errbuf, sizeof(errbuf)));
        (void)pthread_cond_destroy(&arg.cv);
        (void)pthread_mutex_destroy(&arg.mu);
        return rc;
    }

    int wait_rc = pthread_mutex_lock(&arg.mu);
    if (wait_rc == 0) {
        while (!arg.ready && wait_rc == 0) {
            wait_rc = pthread_cond_wait(&arg.cv, &arg.mu);
        }
        int unlock_rc = pthread_mutex_unlock(&arg.mu);
        if (unlock_rc != 0 && wait_rc == 0) wait_rc = unlock_rc;
    }
    int init_err = arg.init_err;
    (void)pthread_cond_destroy(&arg.cv);
    (void)pthread_mutex_destroy(&arg.mu);

    if (init_err != 0) {
        logmsg("start_cpu(%s): reader pthread_sigmask failed (%s)", name,
               err_str(init_err, errbuf, sizeof(errbuf)));
        (void)pthread_join(c->tid, NULL);
        return init_err;
    }

    c->started = 1;
    int cur_nr = atomic_load_explicit(&nr_cpus, memory_order_relaxed);
    if (idx + 1 > cur_nr) {
        atomic_store_explicit(&nr_cpus, idx + 1, memory_order_release);
    }

    if (wait_rc != 0) {
        logmsg("start_cpu(%s): startup handshake failed (%s)", name,
               err_str(wait_rc, errbuf, sizeof(errbuf)));
        return wait_rc;
    }
    return mask_rc;
}

static int stop_all_cpus(void) {
    atomic_store_explicit(&g_stop, 1, memory_order_release);
    int n = atomic_load_explicit(&nr_cpus, memory_order_acquire);
    int status = 0;
    char errbuf[128];

    for (int i = 0; i < n; i++) {
        if (!cpus[i].started) continue;
        int rc = pthread_join(cpus[i].tid, NULL);
        cpus[i].started = 0;
        if (rc != 0) {
            logmsg("stop_all_cpus: pthread_join(%s) failed (%s)", cpus[i].name,
                   err_str(rc, errbuf, sizeof(errbuf)));
            if (status == 0) status = rc;
        }
    }
    return status;
}

#ifndef RCU_LAB_NO_MAIN
int main(void) {
    struct sigaction sa;
    char errbuf[128];
    int exit_code = 0;

    t_start = now_ms();
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = sigrcu_handler;
    if (sigemptyset(&sa.sa_mask) != 0) {
        logmsg("sigemptyset failed (%s)", err_str(errno, errbuf, sizeof(errbuf)));
        return 1;
    }
    sa.sa_flags = SA_SIGINFO | SA_RESTART;
    if (sigaction(SIGRTMIN, &sa, NULL) != 0) {
        logmsg("sigaction(SIGRTMIN) failed (%s)", err_str(errno, errbuf, sizeof(errbuf)));
        return 1;
    }

    /* Block SIGRTMIN on the GP thread so only unmasked readers receive it. */
    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGRTMIN);
    int rc = pthread_sigmask(SIG_BLOCK, &set, NULL);
    if (rc != 0) {
        logmsg("pthread_sigmask(SIG_BLOCK) failed (%s)", err_str(rc, errbuf, sizeof(errbuf)));
        return 1;
    }

    logmsg("scenario A: two ordinary CPUs that report on their own");
    if (start_cpu(0, "cpu0", NORMAL) != 0 || start_cpu(1, "cpu1", NORMAL) != 0) {
        exit_code = 1;
        goto cleanup;
    }
    long forced = 0, stalled = 0;
    for (int i = 0; i < 2; i++) {
        usleep(20000);
        gp_round(&forced, &stalled);
    }
    logmsg("A done: forced=%ld stalled=%ld", forced, stalled);

    logmsg("scenario B: cpu2 spins in a QS-less loop, but signals reach it");
    if (start_cpu(2, "cpu2", BUSY_UNMASKED) != 0) {
        exit_code = 1;
        goto cleanup;
    }
    forced = stalled = 0;
    gp_round(&forced, &stalled);
    logmsg("B done: forced=%ld stalled=%ld", forced, stalled);

    logmsg("scenario C: cpu3 spins with IRQs masked -> nobody can force it");
    if (start_cpu(3, "cpu3", BUSY_BLOCKED) != 0) {
        exit_code = 1;
        goto cleanup;
    }
    forced = stalled = 0;
    gp_round(&forced, &stalled);
    logmsg("C done: forced=%ld stalled=%ld (this is what 'INFO: rcu detected "
           "stalls' means)",
           forced, stalled);

cleanup:
    if (stop_all_cpus() != 0) exit_code = 1;
    return exit_code;
}
#endif
