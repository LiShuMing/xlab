/*
 * test_rcu_fixes.c — standalone C11 regression suite for labs/linux/rcu/rcu_lab.c.
 *
 * Verifies fixes for all 14 confirmed bugs (MC-3..MC-11, CR-D-4/10/12/13/14)
 * and the 3 masked findings (MC-1, MC-2, MC-12).
 *
 * Build & run (from repo root):
 *   make -C labs/linux rcu
 *   gcc -std=c11 -O2 -Wall -Wextra -Werror -pthread \
 *       labs/linux/rcu/test_rcu_fixes.c -o labs/linux/bin/test_rcu_fixes
 *   ./labs/linux/bin/test_rcu_fixes ./labs/linux/bin/rcu_lab
 */
#define RCU_LAB_NO_MAIN
#include "rcu_lab.c"

#include <fcntl.h>
#include <stdlib.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>

static int g_tests_run = 0;
static int g_tests_failed = 0;

#define CHECK(cond, msg)                                                                        \
    do {                                                                                        \
        if (!(cond)) {                                                                          \
            fprintf(stderr, "FAIL [%s:%d]: %s (%s)\n", __func__, __LINE__, (msg), #cond);       \
            return 1;                                                                           \
        }                                                                                       \
    } while (0)

static void reset_lab_state(void) {
    memset(cpus, 0, sizeof(cpus));
    atomic_store(&nr_cpus, 0);
    atomic_store(&gp_seq, 0);
    atomic_store(&force_target, 0);
    atomic_store(&g_stop, 0);
    atomic_store(&g_gp_start, 0);
    atomic_store(&g_stall_deadline, 0);
    atomic_store(&g_gp_nr_cpus, 0);
    atomic_store(&g_stall_state, STALL_PHASE_IDLE);
    for (int i = 0; i < MAX_TASKS; i++) {
        atomic_store(&handler_reported[i], 0);
    }
    stall_ms = 500;
    first_fqs_ms = 50;
    tls_cpu_idx = -1;
    t_start = now_ms();
}

static int install_signal_handler(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_sigaction = sigrcu_handler;
    if (sigemptyset(&sa.sa_mask) != 0) return -1;
    sa.sa_flags = SA_SIGINFO | SA_RESTART;
    if (sigaction(SIGRTMIN, &sa, NULL) != 0) return -1;

    sigset_t set;
    sigemptyset(&set);
    sigaddset(&set, SIGRTMIN);
    if (pthread_sigmask(SIG_BLOCK, &set, NULL) != 0) return -1;
    return 0;
}

/* ---- Test 1: MC-1 nested rcu_read_lock / rcu_read_unlock ---------------- */
static int test_mc1_nested_rcu_read_lock(void) {
    reset_lab_state();
    cpus[0].name = "cpu0";
    cpus[0].mode = NORMAL;
    atomic_store(&nr_cpus, 1);
    atomic_store(&gp_seq, 1);
    atomic_store(&force_target, 1);
    tls_cpu_idx = 0;

    rcu_read_lock(0);
    rcu_read_lock(0);
    CHECK(atomic_load(&cpus[0].in_read) == 2, "nesting depth should reach 2");

    /* Inner unlock must NOT report a QS while outer read-side CS is active. */
    rcu_read_unlock(0);
    CHECK(atomic_load(&cpus[0].in_read) == 1, "outer critical section still active");
    CHECK(atomic_load(&cpus[0].qs_seq) == 0, "inner unlock must not advance qs_seq");
    CHECK(atomic_load(&cpus[0].self_qs) == 0, "inner unlock must not increment self_qs");

    /* Forced-QS signal handler must also refuse while in_read == 1. */
    siginfo_t si;
    memset(&si, 0, sizeof(si));
    si.si_code = SI_QUEUE;
    si.si_pid = getpid();
    si.si_value.sival_ptr = encode_sigval(1, 0);
    sigrcu_handler(SIGRTMIN, &si, NULL);
    CHECK(atomic_load(&cpus[0].qs_seq) == 0, "handler must not force QS while in_read > 0");
    CHECK(atomic_load(&cpus[0].forced_qs) == 0, "forced_qs must remain 0 while in_read > 0");

    /* Outer unlock exits CS and reports QS. */
    rcu_read_unlock(0);
    CHECK(atomic_load(&cpus[0].in_read) == 0, "in_read should return to 0");
    CHECK(atomic_load(&cpus[0].qs_seq) == 1, "outer unlock should advance qs_seq to 1");
    CHECK(atomic_load(&cpus[0].self_qs) == 1, "outer unlock should record 1 self_qs");
    return 0;
}

/* ---- Test 2: Bug 1 (MC-3) & MC-2 qs_seq monotonicity + no double count -- */
static int test_bug1_and_mc2_qs_seq_monotonic_no_double_count(void) {
    reset_lab_state();
    cpus[0].name = "cpu0";
    cpus[0].mode = NORMAL;
    atomic_store(&nr_cpus, 1);
    tls_cpu_idx = 0;

    /* Same-GP preemption (MC-2): handler advances qs_seq=1, unlock must not double-count. */
    atomic_store(&gp_seq, 1);
    atomic_store(&force_target, 1);
    siginfo_t si;
    memset(&si, 0, sizeof(si));
    si.si_code = SI_QUEUE;
    si.si_pid = getpid();
    si.si_value.sival_ptr = encode_sigval(1, 0);
    sigrcu_handler(SIGRTMIN, &si, NULL);
    CHECK(atomic_load(&cpus[0].qs_seq) == 1, "handler should advance qs_seq to 1");
    CHECK(atomic_load(&cpus[0].forced_qs) == 1, "handler should record forced_qs=1");

    rcu_read_lock(0);
    rcu_read_unlock(0);
    CHECK(atomic_load(&cpus[0].qs_seq) == 1, "qs_seq should stay at 1");
    CHECK(atomic_load(&cpus[0].self_qs) == 0, "unlock must not double-count GP 1");

    /* Cross-GP regression guard (Bug 1 / MC-3): stale g=1 must not regress qs_seq=2. */
    atomic_store(&cpus[0].qs_seq, 2);
    atomic_store(&gp_seq, 1);
    rcu_read_lock(0);
    rcu_read_unlock(0);
    CHECK(atomic_load(&cpus[0].qs_seq) == 2, "stale unlock must never regress qs_seq");
    CHECK(atomic_load(&cpus[0].self_qs) == 0, "stale unlock must not increment self_qs");

    /* Multi-thread stress: rapid GPs with 1 ms first_fqs_ms racing a NORMAL reader. */
    reset_lab_state();
    first_fqs_ms = 1;
    stall_ms = 500;
    CHECK(start_cpu(0, "cpu0", NORMAL) == 0, "start_cpu(0) should succeed");
    long prev_qs = 0;
    long forced = 0, stalled = 0;
    for (int r = 0; r < 15; r++) {
        int s = gp_round(&forced, &stalled);
        long cur_qs = atomic_load(&cpus[0].qs_seq);
        CHECK(s == 0, "NORMAL reader should never stall under rapid FQS");
        CHECK(cur_qs >= prev_qs, "qs_seq must be monotonically non-decreasing");
        prev_qs = cur_qs;
    }
    CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    long total_qs = atomic_load(&cpus[0].self_qs) + atomic_load(&cpus[0].forced_qs);
    CHECK(total_qs <= atomic_load(&cpus[0].qs_seq), "self_qs + forced_qs must never exceed qs_seq");
    return 0;
}

/* ---- Test 3: Bugs 2, 3, 10 (MC-4, MC-5, CR-D-4) handler_reported tagging - */
static int test_bug2_bug3_bug10_handler_reported_no_livelock(void) {
    reset_lab_state();

    /* Monotonicity & GP-sequence tagging of handler_reported[]. */
    atomic_advance_max(&handler_reported[0], 1);
    CHECK(atomic_load(&handler_reported[0]) == 1, "handler_reported[0] should be 1");
    CHECK(!(atomic_load(&handler_reported[0]) >= 2), "GP 1 tag must not suppress GP 2 FQS");
    atomic_advance_max(&handler_reported[0], 2);
    atomic_advance_max(&handler_reported[0], 1);
    CHECK(atomic_load(&handler_reported[0]) == 2, "stale GP 1 write must not regress tag");

    /*
     * Exact Bug 3 livelock topology: a lone BUSY_UNMASKED CPU (no NORMAL peer).
     * Inject a delayed GP k handler_reported write right before GP k+1 starts
     * and verify every GP finishes cleanly with zero livelock.
     */
    reset_lab_state();
    first_fqs_ms = 5;
    stall_ms = 400;
    CHECK(start_cpu(0, "cpu0", BUSY_UNMASKED) == 0, "start_cpu(BUSY_UNMASKED) should succeed");
    for (int round = 1; round <= 5; round++) {
        if (round > 1) {
            /* Simulate a delayed handler_reported store from the previous GP. */
            atomic_advance_max(&handler_reported[0], round - 1);
        }
        long forced = 0, stalled = 0;
        int s = gp_round(&forced, &stalled);
        CHECK(s == 0, "BUSY_UNMASKED GP must complete without livelock or stall");
        CHECK(forced >= 1, "BUSY_UNMASKED GP must send at least one forced QS");
        CHECK(atomic_load(&cpus[0].qs_seq) == round, "cpu0 qs_seq should match round");
    }
    CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    return 0;
}

/* ---- Test 4: Bug 4 (MC-6) stale queued SIGRTMIN rejected across GPs ----- */
static int test_bug4_stale_sigrtmin_rejected_cross_gp(void) {
    reset_lab_state();
    cpus[0].name = "cpu0";
    cpus[0].mode = NORMAL;
    atomic_store(&nr_cpus, 1);
    atomic_store(&cpus[0].qs_seq, 1);
    atomic_store(&gp_seq, 2);
    atomic_store(&force_target, 2);
    tls_cpu_idx = 0;

    /* Stale GP 1 signal arriving during GP 2 must be ignored. */
    siginfo_t si;
    memset(&si, 0, sizeof(si));
    si.si_code = SI_QUEUE;
    si.si_pid = getpid();
    si.si_value.sival_ptr = encode_sigval(1, 0);
    sigrcu_handler(SIGRTMIN, &si, NULL);
    CHECK(atomic_load(&cpus[0].qs_seq) == 1, "stale GP 1 signal must not advance GP 2 qs_seq");
    CHECK(atomic_load(&cpus[0].forced_qs) == 0, "stale GP 1 signal must not increment forced_qs");
    CHECK(atomic_load(&handler_reported[0]) == 0, "stale signal must not touch handler_reported");

    /* Signal arriving during idle gap (force_target == 0) must also be ignored. */
    atomic_store(&force_target, 0);
    si.si_value.sival_ptr = encode_sigval(2, 0);
    sigrcu_handler(SIGRTMIN, &si, NULL);
    CHECK(atomic_load(&cpus[0].qs_seq) == 1, "idle-gap signal must not advance qs_seq");
    CHECK(atomic_load(&cpus[0].forced_qs) == 0, "idle-gap signal must not increment forced_qs");

    /* Live pthread_sigqueue delivery to a running BUSY_UNMASKED reader. */
    reset_lab_state();
    CHECK(start_cpu(0, "cpu0", BUSY_UNMASKED) == 0, "start_cpu(0) should succeed");
    atomic_store(&gp_seq, 2);
    atomic_store(&force_target, 2);
    union sigval sv;
    sv.sival_ptr = encode_sigval(1, 0);
    CHECK(pthread_sigqueue(cpus[0].tid, SIGRTMIN, sv) == 0, "stale pthread_sigqueue send");
    usleep(20000);
    CHECK(atomic_load(&cpus[0].qs_seq) == 0, "live stale GP 1 signal must be ignored in GP 2");
    CHECK(atomic_load(&cpus[0].forced_qs) == 0, "live stale GP 1 signal must not count forced_qs");

    sv.sival_ptr = encode_sigval(2, 0);
    CHECK(pthread_sigqueue(cpus[0].tid, SIGRTMIN, sv) == 0, "valid GP 2 pthread_sigqueue send");
    for (int i = 0; i < 50 && atomic_load(&cpus[0].qs_seq) < 2; i++) usleep(2000);
    CHECK(atomic_load(&cpus[0].qs_seq) == 2, "valid GP 2 signal should advance qs_seq to 2");
    CHECK(atomic_load(&cpus[0].forced_qs) == 1, "valid GP 2 signal should record forced_qs=1");
    CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    return 0;
}

/* ---- Test 5: Bugs 5 & 6 (MC-7, MC-8) stall TOCTOU & misclassification --- */
static int test_bug5_bug6_stall_toctou_and_misclassification(void) {
    reset_lab_state();
    cpus[0].name = "cpu0";
    cpus[0].mode = NORMAL;
    cpus[1].name = "cpu1";
    cpus[1].mode = NORMAL;
    atomic_store(&nr_cpus, 2);
    atomic_store(&g_gp_nr_cpus, 2);

    /* Case A/B: expired deadline while g_stall_state == IDLE must not claim a stall. */
    atomic_store(&g_gp_start, now_ms() - 1000);
    atomic_store(&g_stall_deadline, now_ms() - 500);
    atomic_store(&g_stall_state, STALL_PHASE_IDLE);
    maybe_check_stall(0);
    CHECK(atomic_load(&g_stall_state) == STALL_PHASE_IDLE,
          "idle GP must never accept a phantom stall claim");

    /* Case C: stale GP 1 active token must fail CAS once GP 2 is active. */
    long st1 = stall_state_make(1, STALL_PHASE_ACTIVE);
    long st2 = stall_state_make(2, STALL_PHASE_ACTIVE);
    atomic_store(&g_stall_state, st2);
    long expected = st1;
    CHECK(!atomic_compare_exchange_strong(&g_stall_state, &expected,
                                          stall_state_make(1, STALL_PHASE_REPORTING)),
          "stale GP 1 CAS must fail against fresh GP 2");
    CHECK(atomic_load(&g_stall_state) == st2, "GP 2 active state must stay intact");

    /* Bug 6: expired deadline with all CPUs already at qs_seq >= target must not claim. */
    atomic_store(&cpus[0].qs_seq, 1);
    atomic_store(&cpus[1].qs_seq, 1);
    atomic_store(&g_gp_start, now_ms() - 1000);
    atomic_store(&g_stall_deadline, now_ms() - 500);
    atomic_store(&g_stall_state, st1);
    maybe_check_stall(0);
    CHECK(atomic_load(&g_stall_state) == st1,
          "maybe_check_stall must not claim a stall when zero CPUs are pending");

    /* Cleanly completed gp_round() must return 0 and leave g_stall_state == IDLE. */
    reset_lab_state();
    first_fqs_ms = 5;
    stall_ms = 500;
    CHECK(start_cpu(0, "cpu0", NORMAL) == 0, "start_cpu(0) should succeed");
    CHECK(start_cpu(1, "cpu1", NORMAL) == 0, "start_cpu(1) should succeed");
    long forced = 0, stalled = 0;
    CHECK(gp_round(&forced, &stalled) == 0, "healthy GP must return 0");
    CHECK(stalled == 0, "healthy GP must not increment stalled");
    CHECK(atomic_load(&g_stall_state) == STALL_PHASE_IDLE, "state must be IDLE after GP");
    CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    return 0;
}

/* ---- Test 6: Bugs 7, 8, 11 (MC-9, MC-10, CR-D-10) reporting handshake --- */
typedef struct {
    atomic_int gp_done;
    int gp_ret;
} gp_wait_ctx_t;

static void* gp_runner_thread(void* arg) {
    gp_wait_ctx_t* ctx = arg;
    long forced = 0, stalled = 0;
    ctx->gp_ret = gp_round(&forced, &stalled);
    atomic_store_explicit(&ctx->gp_done, 1, memory_order_release);
    return NULL;
}

static int test_bug7_bug8_bug11_stall_handshake_and_nr_cpus(void) {
    reset_lab_state();
    first_fqs_ms = 10;
    stall_ms = 30;
    CHECK(start_cpu(0, "cpu0", BUSY_BLOCKED) == 0, "start_cpu(BUSY_BLOCKED) should succeed");

    gp_wait_ctx_t ctx;
    atomic_store(&ctx.gp_done, 0);
    ctx.gp_ret = -1;

    pthread_t gp_tid;
    CHECK(pthread_create(&gp_tid, NULL, gp_runner_thread, &ctx) == 0, "spawn gp_runner_thread");

    /* Wait until GP 1 is ACTIVE and past its deadline, then hold REPORTING for 60 ms. */
    long target_active = stall_state_make(1, STALL_PHASE_ACTIVE);
    long target_reporting = stall_state_make(1, STALL_PHASE_REPORTING);
    long target_reported = stall_state_make(1, STALL_PHASE_REPORTED);
    for (int i = 0; i < 200; i++) {
        if (atomic_load(&g_stall_state) == target_active &&
            now_ms() >= atomic_load(&g_stall_deadline)) {
            break;
        }
        usleep(2000);
    }
    long expected = target_active;
    CHECK(atomic_compare_exchange_strong(&g_stall_state, &expected, target_reporting),
          "claim GP 1 REPORTING phase");

    /* While REPORTING is held, gp_round() must NOT exit, overwrite metadata, or return. */
    usleep(60000);
    CHECK(atomic_load_explicit(&ctx.gp_done, memory_order_acquire) == 0,
          "gp_round must wait while stall report is in STALL_PHASE_REPORTING");
    CHECK(atomic_load(&force_target) == 1, "force_target must stay frozen during report");
    CHECK(atomic_load(&g_gp_nr_cpus) == 1, "g_gp_nr_cpus must stay frozen during report");

    /* Release REPORTING -> REPORTED; gp_round() must now finish cleanly as stalled=1. */
    atomic_store_explicit(&g_stall_state, target_reported, memory_order_release);
    CHECK(pthread_join(gp_tid, NULL) == 0, "join gp_runner_thread");
    CHECK(ctx.gp_ret == 1, "stalled GP must return 1");
    CHECK(atomic_load(&g_stall_state) == STALL_PHASE_IDLE, "state must reset to IDLE");
    CHECK(atomic_load(&force_target) == 0, "force_target must reset to 0 after GP");

    /* Adding a new CPU after a stalled GP must publish nr_cpus cleanly (Bug 11). */
    CHECK(start_cpu(1, "cpu1", NORMAL) == 0, "start_cpu(1) after stalled GP should succeed");
    CHECK(atomic_load(&nr_cpus) == 2, "nr_cpus should now be 2");
    long forced = 0, stalled = 0;
    CHECK(gp_round(&forced, &stalled) == 1, "GP 2 should stall on cpu0 and report cleanly");
    CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    return 0;
}

/* ---- Test 7: Bug 8 & MC-12 cooperative teardown leaves in_read == 0 ----- */
static int test_bug8_and_mc12_cooperative_teardown(void) {
    for (int trial = 0; trial < 12; trial++) {
        reset_lab_state();
        CHECK(start_cpu(0, "cpu0", NORMAL) == 0, "start cpu0");
        CHECK(start_cpu(1, "cpu1", NORMAL) == 0, "start cpu1");
        CHECK(start_cpu(2, "cpu2", BUSY_UNMASKED) == 0, "start cpu2");
        CHECK(start_cpu(3, "cpu3", BUSY_BLOCKED) == 0, "start cpu3");
        /* Sleep 1..4 ms so NORMAL readers are frequently inside rcu_read_lock(). */
        usleep((useconds_t)((trial % 4 + 1) * 1000));
        CHECK(stop_all_cpus() == 0, "cooperative stop_all_cpus should succeed");
        for (int i = 0; i < 4; i++) {
            CHECK(atomic_load(&cpus[i].in_read) == 0,
                  "cooperative teardown must never leak in_read > 0");
        }
    }
    return 0;
}

/* ---- Test 8: Bug 9 (MC-11) BUSY_BLOCKED never receives SIGRTMIN --------- */
static int test_bug9_busy_blocked_sigmask_synchronized(void) {
    for (int trial = 0; trial < 8; trial++) {
        reset_lab_state();
        first_fqs_ms = 1;
        stall_ms = 60;
        CHECK(start_cpu(0, "cpu0", NORMAL) == 0, "start cpu0");
        CHECK(start_cpu(1, "cpu1", BUSY_BLOCKED) == 0, "start BUSY_BLOCKED cpu1");

        long forced = 0, stalled = 0;
        int s = gp_round(&forced, &stalled);
        CHECK(s == 1 && stalled == 1, "BUSY_BLOCKED CPU must always trigger stall");
        CHECK(atomic_load(&cpus[1].qs_seq) == 0, "BUSY_BLOCKED qs_seq must remain 0");
        CHECK(atomic_load(&cpus[1].forced_qs) == 0, "BUSY_BLOCKED must never receive SIGRTMIN");
        CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    }
    return 0;
}

/* ---- Test 9: Bug 13 (CR-D-13) start_cpu bounds & duplicate slot checks -- */
static int test_bug13_start_cpu_bounds(void) {
    reset_lab_state();
    CHECK(start_cpu(-1, "neg", NORMAL) == EINVAL, "negative index must fail with EINVAL");
    CHECK(start_cpu(MAX_TASKS, "oob", NORMAL) == EINVAL, "idx == MAX_TASKS must fail");
    CHECK(start_cpu(99, "oob2", NORMAL) == EINVAL, "idx > MAX_TASKS must fail");
    CHECK(start_cpu(0, NULL, NORMAL) == EINVAL, "NULL name must fail with EINVAL");
    CHECK(atomic_load(&nr_cpus) == 0, "nr_cpus must remain 0 after invalid start_cpu calls");

    CHECK(start_cpu(0, "cpu0", NORMAL) == 0, "valid start_cpu(0) should succeed");
    CHECK(start_cpu(0, "dup", NORMAL) == EBUSY, "duplicate active slot must fail with EBUSY");
    CHECK(stop_all_cpus() == 0, "stop_all_cpus should succeed");
    return 0;
}

/* ---- Test 10: Bug 14 (CR-D-14) sigrcu_handler strict validation --------- */
static int test_bug14_sigrcu_handler_validation(void) {
    reset_lab_state();
    cpus[0].name = "cpu0";
    cpus[0].mode = NORMAL;
    atomic_store(&nr_cpus, 1);
    atomic_store(&gp_seq, 1);
    atomic_store(&force_target, 1);
    tls_cpu_idx = 0;

    /* NULL siginfo_t */
    sigrcu_handler(SIGRTMIN, NULL, NULL);

    /* Non-SI_QUEUE (e.g. kill() -> SI_USER) */
    siginfo_t si;
    memset(&si, 0, sizeof(si));
    si.si_code = SI_USER;
    si.si_pid = getpid();
    si.si_value.sival_ptr = encode_sigval(1, 0);
    sigrcu_handler(SIGRTMIN, &si, NULL);

    /* External sender PID */
    si.si_code = SI_QUEUE;
    si.si_pid = getpid() + 1;
    sigrcu_handler(SIGRTMIN, &si, NULL);

    /* Out-of-bounds / malformed sival_ptr payloads */
    si.si_pid = getpid();
    const uintptr_t bad_vals[] = {
        0,
        (uintptr_t)(intptr_t)-1,
        (uintptr_t)MAX_TASKS,
        15,
        0x100000,
        (uintptr_t)encode_sigval(1, 1),         /* idx == nr_cpus (1) */
        (uintptr_t)encode_sigval(1, MAX_TASKS), /* idx == MAX_TASKS */
        (uintptr_t)encode_sigval(99, 0),        /* wrong target GP */
    };
    for (size_t i = 0; i < sizeof(bad_vals) / sizeof(bad_vals[0]); i++) {
        si.si_value.sival_ptr = (void*)bad_vals[i];
        sigrcu_handler(SIGRTMIN, &si, NULL);
    }

    /* Wrong recipient thread (tls_cpu_idx != idx) */
    tls_cpu_idx = 1;
    si.si_value.sival_ptr = encode_sigval(1, 0);
    sigrcu_handler(SIGRTMIN, &si, NULL);

    CHECK(atomic_load(&cpus[0].qs_seq) == 0, "invalid signals must never mutate qs_seq");
    CHECK(atomic_load(&cpus[0].forced_qs) == 0, "invalid signals must never increment forced_qs");
    CHECK(atomic_load(&handler_reported[0]) == 0, "invalid signals must not touch handler_reported");
    CHECK(atomic_load(&g_stop) == 0, "invalid signals must never corrupt globals");

    /* Valid signal on the matching thread must succeed. */
    tls_cpu_idx = 0;
    sigrcu_handler(SIGRTMIN, &si, NULL);
    CHECK(atomic_load(&cpus[0].qs_seq) == 1, "valid signal should advance qs_seq");
    CHECK(atomic_load(&cpus[0].forced_qs) == 1, "valid signal should record forced_qs");
    CHECK(atomic_load(&handler_reported[0]) == 1, "valid signal should tag handler_reported");
    return 0;
}

/* ---- Part 2: Black-box subprocess tests against compiled rcu_lab -------- */
typedef struct {
    int status;
    int timed_out;
    char out[32768];
    size_t out_len;
} proc_res_t;

static void drain_fd(int fd, char* buf, size_t cap, size_t* len) {
    ssize_t n;
    while (*len + 1 < cap && (n = read(fd, buf + *len, cap - 1 - *len)) > 0) {
        *len += (size_t)n;
    }
    buf[*len] = '\0';
}

static void wait_proc(pid_t pid, int pipe_fd, int timeout_ms, proc_res_t* res) {
    memset(res, 0, sizeof(*res));
    int flags = fcntl(pipe_fd, F_GETFL, 0);
    if (flags >= 0) (void)fcntl(pipe_fd, F_SETFL, flags | O_NONBLOCK);

    long deadline = now_ms() + timeout_ms;
    for (;;) {
        drain_fd(pipe_fd, res->out, sizeof(res->out), &res->out_len);
        pid_t w = waitpid(pid, &res->status, WNOHANG);
        if (w == pid) {
            drain_fd(pipe_fd, res->out, sizeof(res->out), &res->out_len);
            close(pipe_fd);
            return;
        }
        if (now_ms() >= deadline) {
            res->timed_out = 1;
            kill(pid, SIGKILL);
            waitpid(pid, &res->status, 0);
            drain_fd(pipe_fd, res->out, sizeof(res->out), &res->out_len);
            close(pipe_fd);
            return;
        }
        usleep(5000);
    }
}

static pid_t spawn_bin(const char* bin, int* out_fd, int rlimit_resource, rlim_t rlimit_val) {
    int pipefd[2];
    if (pipe(pipefd) != 0) return -1;
    pid_t pid = fork();
    if (pid < 0) {
        close(pipefd[0]);
        close(pipefd[1]);
        return -1;
    }
    if (pid == 0) {
        close(pipefd[0]);
        dup2(pipefd[1], STDOUT_FILENO);
        dup2(pipefd[1], STDERR_FILENO);
        close(pipefd[1]);
        if (rlimit_resource >= 0) {
            struct rlimit rl;
            rl.rlim_cur = rlimit_val;
            rl.rlim_max = rlimit_val;
            (void)setrlimit(rlimit_resource, &rl);
        }
        char* const argv[] = {(char*)bin, NULL};
        execv(bin, argv);
        _exit(127);
    }
    close(pipefd[1]);
    *out_fd = pipefd[0];
    return pid;
}

static int wait_for_sigrtmin_caught(pid_t pid, int timeout_ms) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/status", (int)pid);
    unsigned long long bit = 1ULL << (SIGRTMIN - 1);
    long deadline = now_ms() + timeout_ms;
    while (now_ms() < deadline) {
        FILE* f = fopen(path, "r");
        if (!f) return -1;
        char line[256];
        int caught = 0;
        while (fgets(line, sizeof(line), f)) {
            if (strncmp(line, "SigCgt:", 7) == 0) {
                unsigned long long mask = strtoull(line + 7, NULL, 16);
                if (mask & bit) caught = 1;
                break;
            }
        }
        fclose(f);
        if (caught) return 0;
        usleep(500);
    }
    return -1;
}

static unsigned long read_sigq_cur(void) {
    FILE* f = fopen("/proc/self/status", "r");
    if (!f) return 0;
    char line[256];
    unsigned long cur = 0;
    while (fgets(line, sizeof(line), f)) {
        if (strncmp(line, "SigQ:", 5) == 0) {
            cur = strtoul(line + 5, NULL, 10);
            break;
        }
    }
    fclose(f);
    return cur;
}

static int test_subprocess_normal_scenarios(const char* bin) {
    int fd = -1;
    pid_t pid = spawn_bin(bin, &fd, -1, 0);
    CHECK(pid > 0, "spawn rcu_lab");
    proc_res_t res;
    wait_proc(pid, fd, 5000, &res);

    CHECK(!res.timed_out, "rcu_lab must finish within timeout");
    CHECK(WIFEXITED(res.status) && WEXITSTATUS(res.status) == 0, "rcu_lab must exit 0");
    CHECK(strstr(res.out, "A done: forced=0 stalled=0") != NULL, "Scenario A output");
    CHECK(strstr(res.out, "B done: forced=") != NULL && strstr(res.out, "stalled=0") != NULL,
          "Scenario B output");
    const char* p_claim = strstr(res.out, "claims the report (self_detected=0)");
    const char* p_info = strstr(res.out, "INFO: rcu_lab detected stall on cpu3 (g=4,");
    const char* p_wait = strstr(res.out, "g=4 still waiting after");
    const char* p_cdone = strstr(res.out, "C done: forced=");
    CHECK(p_claim != NULL && p_info != NULL && p_wait != NULL && p_cdone != NULL,
          "Scenario C stall report and summary must be present");
    CHECK(p_claim < p_info && p_info < p_wait && p_wait < p_cdone,
          "Scenario C stall report must complete before gp_round() exits");
    return 0;
}

static int test_subprocess_bug12_sigpending_eagain(const char* bin) {
    unsigned long cur = read_sigq_cur();
    int fd = -1;
    pid_t pid = spawn_bin(bin, &fd, RLIMIT_SIGPENDING, (rlim_t)(cur + 5));
    CHECK(pid > 0, "spawn rcu_lab with RLIMIT_SIGPENDING");
    proc_res_t res;
    wait_proc(pid, fd, 5000, &res);

    CHECK(!res.timed_out, "rcu_lab under RLIMIT_SIGPENDING must not hang");
    CHECK(WIFEXITED(res.status) && WEXITSTATUS(res.status) == 0, "must exit 0 cleanly");
    CHECK(strstr(res.out, "cannot signal (Success)") == NULL,
          "must never format unmodified errno as (Success)");
    CHECK(strstr(res.out, "cannot signal (Resource temporarily unavailable)") != NULL,
          "must format EAGAIN returned by pthread_sigqueue");
    return 0;
}

static int test_subprocess_bug13_rlimit_as_clean_exit(const char* bin) {
    int fd = -1;
    /* 24 MiB virtual address space allows main + cpu0 + cpu1 but fails cpu2 pthread_create. */
    pid_t pid = spawn_bin(bin, &fd, RLIMIT_AS, (rlim_t)(24UL * 1024UL * 1024UL));
    CHECK(pid > 0, "spawn rcu_lab with tight RLIMIT_AS");
    proc_res_t res;
    wait_proc(pid, fd, 5000, &res);

    CHECK(!res.timed_out, "rcu_lab under tight RLIMIT_AS must not hang");
    CHECK(WIFEXITED(res.status) && WEXITSTATUS(res.status) != 0,
          "failed pthread_create must exit non-zero cleanly without SIGSEGV");
    CHECK(!WIFSIGNALED(res.status), "must not terminate by SIGSEGV");
    CHECK(strstr(res.out, "pthread_create failed") != NULL, "must log pthread_create failure");
    return 0;
}

static int test_subprocess_bug14_external_signals(const char* bin) {
    /* 1. Out-of-bounds sigqueue payloads must never crash or corrupt .bss. */
    const intptr_t oob_vals[] = {0x100000, 15, 8, -1};
    for (size_t i = 0; i < sizeof(oob_vals) / sizeof(oob_vals[0]); i++) {
        int fd = -1;
        pid_t pid = spawn_bin(bin, &fd, -1, 0);
        CHECK(pid > 0, "spawn rcu_lab for external sigqueue test");
        if (wait_for_sigrtmin_caught(pid, 1000) == 0) {
            if (oob_vals[i] == 15) usleep(35000);
            union sigval sv;
            sv.sival_ptr = (void*)oob_vals[i];
            (void)sigqueue(pid, SIGRTMIN, sv);
        }
        proc_res_t res;
        wait_proc(pid, fd, 5000, &res);
        CHECK(!res.timed_out, "external OOB sigqueue must not hang rcu_lab");
        CHECK(WIFEXITED(res.status) && WEXITSTATUS(res.status) == 0,
              "external OOB sigqueue must be ignored with clean exit 0");
    }

    /* 2. External kill(pid, SIGRTMIN) (SI_USER) must not silently advance cpus[0].qs_seq. */
    int fd = -1;
    pid_t pid = spawn_bin(bin, &fd, -1, 0);
    CHECK(pid > 0, "spawn rcu_lab for external SI_USER kill test");
    if (wait_for_sigrtmin_caught(pid, 1000) == 0) {
        usleep(21000);
        for (int k = 0; k < 15; k++) {
            if (kill(pid, SIGRTMIN) != 0) break;
            usleep(1000);
        }
    }
    proc_res_t res;
    wait_proc(pid, fd, 5000, &res);
    CHECK(!res.timed_out, "external SI_USER kill must not hang rcu_lab");
    CHECK(WIFEXITED(res.status) && WEXITSTATUS(res.status) == 0, "must exit 0");
    CHECK(strstr(res.out, "cpu0: self-reported QS at g=1") != NULL,
          "external SI_USER signal must not hijack cpu0 QS for g=1");
    CHECK(strstr(res.out, "A done: forced=0 stalled=0") != NULL,
          "Scenario A accounting must remain intact under external kill");
    return 0;
}

static void run_unit(const char* name, int (*fn)(void)) {
    g_tests_run++;
    int rc = fn();
    if (rc == 0) {
        fprintf(stderr, "PASS: %s\n", name);
    } else {
        g_tests_failed++;
        fprintf(stderr, "FAIL: %s\n", name);
    }
}

static void run_subproc(const char* name, int (*fn)(const char*), const char* bin) {
    g_tests_run++;
    int rc = fn(bin);
    if (rc == 0) {
        fprintf(stderr, "PASS: %s\n", name);
    } else {
        g_tests_failed++;
        fprintf(stderr, "FAIL: %s\n", name);
    }
}

int main(int argc, char** argv) {
    if (install_signal_handler() != 0) {
        perror("install_signal_handler");
        return 2;
    }

    /* Silence noisy lab stdout during unit tests while keeping test summaries on stderr. */
    run_unit("mc1_nested_rcu_read_lock", test_mc1_nested_rcu_read_lock);
    run_unit("bug1_and_mc2_qs_seq_monotonic_no_double_count",
             test_bug1_and_mc2_qs_seq_monotonic_no_double_count);
    run_unit("bug2_bug3_bug10_handler_reported_no_livelock",
             test_bug2_bug3_bug10_handler_reported_no_livelock);
    run_unit("bug4_stale_sigrtmin_rejected_cross_gp", test_bug4_stale_sigrtmin_rejected_cross_gp);
    run_unit("bug5_bug6_stall_toctou_and_misclassification",
             test_bug5_bug6_stall_toctou_and_misclassification);
    run_unit("bug7_bug8_bug11_stall_handshake_and_nr_cpus",
             test_bug7_bug8_bug11_stall_handshake_and_nr_cpus);
    run_unit("bug8_and_mc12_cooperative_teardown", test_bug8_and_mc12_cooperative_teardown);
    run_unit("bug9_busy_blocked_sigmask_synchronized", test_bug9_busy_blocked_sigmask_synchronized);
    run_unit("bug13_start_cpu_bounds", test_bug13_start_cpu_bounds);
    run_unit("bug14_sigrcu_handler_validation", test_bug14_sigrcu_handler_validation);

    if (argc >= 2 && argv[1][0] != '\0') {
        const char* bin = argv[1];
        run_subproc("subprocess_normal_scenarios", test_subprocess_normal_scenarios, bin);
        run_subproc("subprocess_bug12_sigpending_eagain", test_subprocess_bug12_sigpending_eagain,
                    bin);
        run_subproc("subprocess_bug13_rlimit_as_clean_exit",
                    test_subprocess_bug13_rlimit_as_clean_exit, bin);
        run_subproc("subprocess_bug14_external_signals", test_subprocess_bug14_external_signals,
                    bin);
    }

    fprintf(stderr, "\nSummary: %d/%d passed (%d failed)\n", g_tests_run - g_tests_failed,
            g_tests_run, g_tests_failed);
    return g_tests_failed == 0 ? 0 : 1;
}
