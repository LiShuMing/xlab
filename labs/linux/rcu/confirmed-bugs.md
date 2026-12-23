# Confirmed bugs — labs/linux/rcu

Specular confirmed 14 bugs (2 Critical, 7 High, 4 Medium, 1 Low) in this revision.

| Bug | What happens | Reproduction | Severity | Why it matters |
|---|---|---|---|---|
| [Bug 1](#bug-1-backward-qs_seq-regression-when-unmasked-rcu_read_unlock-resumes-after-cross-gp-sigrcu_handler-preemption) | Stale unlock write regresses quiescent-state progress, causing false stalls | Controlled timing (`repro/test_bugMC-3_qs_seq_regression.sh`) | High | During normal `main()` runs, `SIGRTMIN` preempting `rcu_read_unlock()` across consecutive grace periods lets a stale store regress `qs_seq` while `handler_reported` stays set, suppressing forced quiescent states for that round, failing grace-period completion, and reporting false stalls on a healthy CPU. |
| [Bug 2](#bug-2-cross-gp-handler_reported-poisoning-causes-stale-fqs-suppression) | Delayed signal handler suppresses forced quiescent states in the next round | Controlled timing (`repro/test_bugMC-4_stale_handler_reported.sh`) | High | Across consecutive grace periods in `main()`, a delayed `sigrcu_handler()` writes untagged `handler_reported\[\]` into the next round, permanently suppressing forced quiescent states for healthy unmasked `cpu2` and causing a false stall; normal peers bound impact to one round, though omitting them risks livelock. |
| [Bug 3](#bug-3-permanent-grace-period-livelock-on-busy_unmasked-cpu-due-to-cross-gp-handler_reported-poisoning) | Delayed signal handler livelocks grace periods when no normal peers run | Controlled timing (`repro/test_bugMC-5_handler_reported_livelock.sh`) | Critical | Across consecutive `gp_round()` calls, stale untagged `handler_reported\[\]` writes permanently suppress forced quiescent states on an unmasked spinning CPU, causing an unrecoverable grace-period livelock requiring termination when no normal peer CPUs run (bounded to a false stall and round failure in default `main()`). |
| [Bug 4](#bug-4-untagged-queued-sigrtmin-from-a-prior-gp-executes-forced-qs-for-a-subsequent-gp) | Stale queued signals force quiescent states for the next grace period | Source timing hook (`repro/test_bugMC-6_stale_sigrtmin_cross_gp.sh`) | Medium | Across consecutive `gp_round()` calls in `main()`, untagged queued `SIGRTMIN` signals execute forced quiescent states for the next round, permanently corrupting forced-QS attribution and skipping new signaling without violating read-side safety, while uncoalesced real-time signals risk `RLIMIT_SIGPENDING` exhaustion. |
| [Bug 5](#bug-5-phantom--premature-stall-claim-via-untagged-maybe_check_stall-toctou-across-gp-boundaries) | Delayed stall check emits phantom stalls or aborts fresh grace periods | Controlled timing (`repro/test_bugMC-7_stall_toctou.sh`) | High | In normal `main()` runs, a delayed `maybe_check_stall()` across a grace-period boundary claims untagged `g_stall_claimed` after round end or during the next round, misclassifying a completed round as stalled or prematurely aborting a fresh grace period at ~4 ms with false CPU stall alerts. |
| [Bug 6](#bug-6-cleanly-completed-grace-period-misclassified-as-stalled-on-post-loop-g_stall_claimed-re-read) | Completed grace period is misclassified as stalled on late tick | Controlled timing (`repro/test_bugMC-8_completed_gp_misclassified_stalled.sh`) | High | During normal `main()` runs, a concurrent `maybe_check_stall()` claim between loop exit and the post-loop `g_stall_claimed` re-read makes `gp_round()` permanently misclassify a cleanly completed grace period as stalled, returning 1 and recording a false stall count for that run. |
| [Bug 7](#bug-7-cross-gp-torn-metadata-in-maybe_check_stall-after-gp_round-exits-on-g_stall_claimed) | Unfinished stall report mixes consecutive grace periods and blames healthy readers | Controlled timing (`repro/test_bugMC-9_stall_report_torn.sh`) | Medium | When an earlier grace period stalls in `main()`, `gp_round()` can exit and start the next round before `maybe_check_stall()` finishes, emitting permanently torn stall diagnostics that mix sequence numbers and timestamps and falsely accuse healthy CPUs while leaving grace-period execution intact. |
| [Bug 8](#bug-8-in-flight-stall-report-truncated-by-pthread_cancel-at-logmsgprintf-during-teardown) | Thread cancellation during teardown truncates or drops stall reports on interactive output | Controlled timing (`repro/test_bugMC-10_stall_report_cancel_truncation.sh`) | Medium | During Scenario C teardown in `main()` on line-buffered or unbuffered `stdout`, `pthread_cancel()` can abort the reporting reader inside `printf()`, permanently truncating or dropping the `INFO` stall diagnostic without deadlock while leaving `stalled=1` and exit status 0 intact. |
| [Bug 9](#bug-9-busy_blocked-cpu-receives-sigrtmin-before-pthread_sigmask-completes-defeating-stall-detection) | Early signal to a blocked reader skips expected stall detection | Controlled timing (`repro/test_bugMC-11_busy_blocked_sigmask_race.sh`) | High | During Scenario C startup in `main()`, `gp_round()` can deliver `SIGRTMIN` to `BUSY_BLOCKED` `cpu3` before `pthread_sigmask()` runs, falsely advancing its quiescent state, completing the grace period early with `stalled=0`, and permanently missing the expected RCU stall for that run. |
| [Bug 10](#bug-10-c11-cross-thread-data-race-ub-on-non-atomic-volatile-sig_atomic_t-handler_reported) | Unsynchronized signal-report flag triggers data-race aborts under ThreadSanitizer | Public API (`repro/test_bugCR-D-4_handler_reported_race.sh`) | Medium | Default `main()` execution accesses non-atomic `volatile sig_atomic_t` `handler_reported\[\]` across `gp_round()` and `sigrcu_handler()`, causing C11 data-race undefined behavior that deterministically fails ThreadSanitizer builds with exit code 66 and risks optimization or portability issues, though plain x86-64 builds avoid word tearing. |
| [Bug 11](#bug-11-c11-cross-thread-data-race-ub-on-plain-non-atomic-nr_cpus-cpusiname-and-cpusimode) | Concurrent reader registration races with stall checks and blames newly added readers | Controlled timing (`repro/test_bugCR-D-10_nr_cpus_race.sh`) | High | When an earlier grace period stalls in `main()`, `maybe_check_stall()` races on non-atomic `nr_cpus` with `start_cpu()`, causing C11 data-race UB and permanently blaming newly added CPUs for prior stalls on x86-64, with a conditional `NULL` `name` dereference crash risk on weak-memory architectures. |
| [Bug 12](#bug-12-pthread_sigqueue-error-logging-formats-errno-instead-of-the-returned-error-code) | Failed forced-signal logging prints misleading success text under pending-signal limits | Public API (`repro/test_bugCR-D-12_pthread_sigqueue_errno.sh`) | Low | When `pthread_sigqueue()` fails in `gp_round()` under bounded `RLIMIT_SIGPENDING` or thread exit, formatting unmodified `errno` via `strerror()` prints misleading `(Success)` or stale error text on `stdout`, obscuring the failure reason while leaving grace-period execution and stall detection unchanged. |
| [Bug 13](#bug-13-unchecked-pthreadsigaction-return-values-and-missing-start_cpu-index-bounds-check) | Failed thread creation under tight memory limits crashes the process | Public API (`repro/test_bugCR-D-13_unchecked_pthread_create.sh`) | High | Running `rcu_lab` under tight `RLIMIT_AS` or thread limits lets unchecked `pthread_create()` failure leave `tid == 0`, causing an unrecoverable `SIGSEGV` in `pthread_sigqueue()` with lost buffered output instead of a clean error exit; other unchecked pthread/signal calls and `start_cpu()` bounds carry secondary risks. |
| [Bug 14](#bug-14-unvalidated-si_codesival_ptr-index-and-missing-lock-free-atomic-assertions-in-sigrcu_handler) | External real-time signals crash, corrupt global memory, or advance grace periods | Public API (`repro/test_bugCR-D-14_sigrcu_validation.c`) | Critical | Any same-UID process sending `SIGRTMIN` via `sigqueue()` or `kill()` triggers unvalidated `si_code` and `sival_ptr` indexing in `sigrcu_handler()`, causing immediate `SIGSEGV`, out-of-bounds `.bss` corruption (overwriting `g_stop` and hanging `gp_round()`), or silent premature grace-period completion—a severe memory-integrity and core correctness failure. |

## Bug 1: Backward qs_seq regression when unmasked rcu_read_unlock resumes after cross-GP sigrcu_handler preemption

**Conditions** · Required external thread-scheduling control to hold a normal reader across two grace periods

**Location**: `rcu_lab.c:162-165`, `rcu_lab.c:111-116`

### Impact
A healthy, signal-unmasked `NORMAL` reader thread can overwrite its own per-CPU quiescent-state sequence counter `cpus[idx].qs_seq` backward from grace period `k+1` to stale grace period `k` while leaving `handler_reported[idx] == 1`. This produces permanent, unmasked failures in real downstream callers:

- **Forced-QS suppression and Scenario A stall (`gp_round`, `rcu_lab.c:217, 230-231`)**: After `cpus[0].qs_seq` regresses from `2` back to `1` during GP 2 while `handler_reported[0]` remains `1`, `gp_round()` sees `cpus[0].qs_seq < 2` (`pending == 1`) and cannot complete GP 2, yet `if (handler_reported[i]) continue;` permanently skips sending `SIGRTMIN` to `cpu0` for the entire rest of GP 2 (`forced=0` across 511 ms). If `cpu0` does not reach a subsequent `rcu_read_unlock()` before `stall_ms`, GP 2 stalls with zero forced-QS attempts and Scenario A fails with `stalled=1` and `INFO: rcu_lab detected stall on cpu0 (g=2, ..., in_read=0, irqs_masked=0)`.
- **False RCU stall diagnosis on a healthy CPU (`maybe_check_stall`, `rcu_lab.c:141, 147-151`)**: Even when `cpu0` runs completely unimpeded after `rcu_read_unlock()` (`rcu_lab.c:164`), its own normal `usleep(5000)` precedes its next `rcu_read_unlock()`. During Scenario C (GP 4, where `cpu3` forces the 500 ms stall deadline to expire), a peer CPU's tick (or `cpu0`'s own tick at `rcu_lab.c:187`) observes `cpus[0].qs_seq == 3 < 4`, claims `g_stall_claimed` via CAS, and permanently emits `INFO: rcu_lab detected stall on cpu0 (g=4, 503 ms into GP, in_read=0, irqs_masked=0)` even though `cpu0` had already reported QS for GP 4.
- **Stale out-of-order logs and permanent QS over-counting (`rcu_read_unlock`, `rcu_lab.c:165-166`)**: `cpu0` logs `cpu0: self-reported QS at g=1` after `g=1 GP end` and `g=2 GP start`, then self-reports `g=2` again on its next unlock despite `sigrcu_handler()` having already counted forced QS for both GP 1 and GP 2 (`self_qs=4, forced_qs=2` across 4 grace periods).

### Trigger scenario
Configuration: unmodified `rcu_lab.c` (`HEAD` `e34f7f4`), compiled with `-std=c11 -O2 -Wall -Wextra -pthread`, running standard Scenarios A/B/C in `main()` (`NORMAL` reader `cpu0` with `SIGRTMIN` unmasked, `first_fqs_ms = 50`, `stall_ms = 500`).

1. `cpu0` (`NORMAL`) completes `rcu_read_lock(0)` and enters `rcu_read_unlock(0)`, decrementing `cpus[0].in_read` to `0` (`rcu_lab.c:160`).
2. `gp_round()` starts GP `k` (e.g., `k = 1` in Scenario A or `k = 3` in Scenario B), advancing `gp_seq` to `k`.
3. `cpu0` loads `g = atomic_load(&gp_seq)` (`g = k`, `rcu_lab.c:162`), passes `g > atomic_load(&cpus[0].qs_seq)` (`rcu_lab.c:163`), and is preempted right before `atomic_store(&cpus[0].qs_seq, g)` (`rcu_lab.c:164`).
4. `gp_round()` finishes its first FQS wait (50 ms) and subsequent 20 ms waits, queueing two or more real-time `SIGRTMIN` signals to `cpu0` via `pthread_sigqueue()` (`rcu_lab.c:245`).
5. `SIGRTMIN` #1 preempts `cpu0` before line 164; `sigrcu_handler()` observes `in_read == 0`, reads `force_target == k`, stores `cpus[0].qs_seq = k`, increments `forced_qs`, sets `handler_reported[0] = 1` (`rcu_lab.c:110-116`), and returns.
6. Upon signal return (still before line 164 executes), Linux immediately delivers queued `SIGRTMIN` #2 to `sigrcu_handler()`. Meanwhile, `gp_round()` sees `cpus[0].qs_seq == k`, finishes GP `k`, and starts GP `k+1` (`gp_seq = k+1`, `force_target = k+1`, clearing `handler_reported[0] = 0` at `rcu_lab.c:200`).
7. `sigrcu_handler()` #2 reads `t = atomic_load(&force_target) = k+1` (`rcu_lab.c:111`), sees `k+1 > k`, stores `cpus[0].qs_seq = k+1` (`rcu_lab.c:114`), increments `forced_qs`, sets `handler_reported[0] = 1` (`rcu_lab.c:116`), and returns.
8. `cpu0` finally resumes `rcu_read_unlock()` at `rcu_lab.c:164` and executes `atomic_store(&cpus[0].qs_seq, g)` with stale `g = k`, overwriting `cpus[0].qs_seq` backward from `k+1` to `k` while `handler_reported[0]` remains `1`.

### Root cause
Both `rcu_read_unlock()` (`rcu_lab.c:162-165`) and `sigrcu_handler()` (`rcu_lab.c:111-116`) update `cpus[idx].qs_seq` using a non-atomic load-compare-store sequence (`if (g > atomic_load(&cpus[idx].qs_seq)) atomic_store(&cpus[idx].qs_seq, g);`) rather than a compare-and-swap (CAS) loop, and `rcu_read_unlock()` leaves `SIGRTMIN` unmasked across lines 162–164.

Because `SIGRTMIN` is a queued POSIX real-time signal (`pthread_sigqueue`, `rcu_lab.c:245`), signal delivery can preempt `rcu_read_unlock()` between the monotonicity check at line 163 and the blind store at line 164, advancing `cpus[idx].qs_seq` across grace periods and setting `handler_reported[idx] = 1`. When the interrupted thread resumes at line 164, the blind `atomic_store` violates `qs_seq` monotonicity by clobbering the newer value with the stale local `g`. Because `handler_reported[idx]` is a separate sticky flag checked by `gp_round()` (`if (handler_reported[i]) continue;`, `rcu_lab.c:231`), `gp_round()` simultaneously treats `cpu0` as still pending (`qs_seq < target`) and permanently suppresses forced-QS signaling to `cpu0` for the remainder of the grace period, while `maybe_check_stall()` (`rcu_lab.c:141, 147-151`) interprets `cpus[0].qs_seq < target` as a stall on `cpu0`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | 15/15 |

- **Test path**: `repro/test_bugMC-3_qs_seq_regression.sh`
- **Source modification**: None. All affected-code runs compile exact unmodified `HEAD:rcu_lab.c` (`e34f7f4`) with `cc -std=c11 -O2 -g -Wall -Wextra -pthread`. Controlled timing uses an external `ptrace` scheduler with per-thread x86-64 hardware execution breakpoints (`DR0`/`DR1`) on `cpu0` only and read-only `process_vm_readv` observation — zero edits to source, memory, or general-purpose registers.
- **Exact command**:
```bash
timeout -k 10s 180s repro/test_bugMC-3_qs_seq_regression.sh
```
- **Observed vs. expected behavior**:
  - **Batch 1 (`gp12_fqs`, 5/5)**: `cpus[0].qs_seq` regresses `2 -> 1` while `handler_reported[0]` remains `1`; `gp_round()` suppresses all forced-QS signals for GP 2 (`forced=0` across 511 ms), `maybe_check_stall()` flags healthy `cpu0` as stalled in GP 2, and Scenario A ends with `stalled=1`. Expected: `qs_seq` remains `2`, GP 2 finishes in ~50 ms with `stalled=0`, and no stall is reported on `cpu0`.
  - **Batch 2 (`gp34_stall`, 5/5, zero pause on `cpu0` after line 164)**: `cpus[0].qs_seq` regresses `4 -> 3` while `handler_reported[0] == 1`; `cpu0` runs freely into its normal `usleep(5000)`, and `maybe_check_stall()` permanently reports a false stall on `cpu0` alongside `cpu3`. Expected: `qs_seq` remains `4`, and Scenario C reports a stall only on `cpu3`.
  - **Batch 3 (`gp12_free`, 5/5, zero pause on `cpu0` after line 164)**: `cpus[0].qs_seq` regresses `2 -> 1` (`handler_reported[0] == 1`), `cpu0` prints stale `cpu0: self-reported QS at g=1` during GP 2, then self-reports `g=2` again (`self_qs=4, forced_qs=2` across 4 GPs). Expected: no backward regression, no stale `g=1` log after GP 1 ended, and no double-counting.

- **Decisive verbatim output lines** (from `confirmation/MC-3/repro.log`):
```text
Level 0 result: 0/20 triggered

--- Sample output: Level 1 Batch 1 (gp12_fqs: GP 1->2 backward regression + FQS suppression forced=0 + false stall on cpu0) ---
[timing] phase 5->6: sigrcu_handler #2 finished (rip=0x4014b0); BEFORE unlock store resumes: qs_seq=2, handler_reported[0]=1, self_qs=0, forced_qs=2
[timing] phase 6->7: AFTER unlock resumes (rip=0x401876): qs_seq=2 -> 1 (BACKWARD REGRESSION=YES), handler_reported[0]=1
[rcu_lab    153ms] g=1 GP end (110 ms, forced=3)
[rcu_lab    174ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab    180ms]   cpu1: self-reported QS at g=2
[rcu_lab    674ms]   tick on cpu1: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
[rcu_lab    674ms] INFO: rcu_lab detected stall on cpu0 (g=2, 500 ms into GP, in_read=0, irqs_masked=0)
[rcu_lab    685ms] g=2 still waiting after 511 ms (forced=0): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
[rcu_lab    685ms] A done: forced=3 stalled=1
Level 1 Batch 1 (gp12_fqs) result: 5/5 triggered

--- Sample output: Level 1 Batch 2 (gp34_stall: GP 3->4 backward regression, cpu0 free after L164 -> false stall on cpu0) ---
[timing] phase 5->6: sigrcu_handler #2 finished (rip=0x4014b0); BEFORE unlock store resumes: qs_seq=4, handler_reported[0]=1, self_qs=2, forced_qs=2
[timing] phase 6->7: AFTER unlock resumes (rip=0x401876): qs_seq=4 -> 3 (BACKWARD REGRESSION=YES), handler_reported[0]=1
[rcu_lab    750ms]   cpu0: self-reported QS at g=3
[rcu_lab    754ms]   tick on cpu1: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
[rcu_lab    754ms] INFO: rcu_lab detected stall on cpu0 (g=4, 503 ms into GP, in_read=0, irqs_masked=0)
[rcu_lab    754ms] INFO: rcu_lab detected stall on cpu3 (g=4, 503 ms into GP, in_read=0, irqs_masked=1)
[rcu_lab    757ms]   cpu0: self-reported QS at g=4
[timing] final cpu0 stats before exit: qs_seq=4 self_qs=4 forced_qs=2 handler_reported[0]=1
Level 1 Batch 2 (gp34_stall) result: 5/5 triggered

Level 1 Batch 3 (gp12_free) result: 5/5 triggered
```

- **Negative control (CAS fix applied to a temporary copy, same Level-1 race window at `lock cmpxchg`)**:
  - `gp12_fqs`: **0/5** regressions or false stalls (`qs_seq=2 -> 2 (BACKWARD REGRESSION=NO)`, `g=2 GP end (50 ms, forced=0)`, `A done: forced=3 stalled=0`, final `self_qs=2 forced_qs=2`).
  - `gp34_stall`: **0/5** regressions or false stalls (`qs_seq=4 -> 4 (BACKWARD REGRESSION=NO)`, Scenario C reports stall only on `cpu3`, final `self_qs=2 forced_qs=2`).

### Suggested fix
Replace the non-atomic load-compare-store on `cpus[idx].qs_seq` in both `rcu_read_unlock()` (`rcu_lab.c:162-167`) and `sigrcu_handler()` (`rcu_lab.c:111-117`) with an `atomic_compare_exchange_weak` monotonicity loop so neither path can move `qs_seq` backward, and only increment `self_qs` / `forced_qs` or set `handler_reported[idx] = 1` when the CAS succeeds:

```c
/* In rcu_read_unlock(): */
long g = atomic_load(&gp_seq);
long cur = atomic_load(&cpus[idx].qs_seq);
while (g > cur) {
    if (atomic_compare_exchange_weak(&cpus[idx].qs_seq, &cur, g)) {
        atomic_fetch_add(&cpus[idx].self_qs, 1);
        logmsg("  %s: self-reported QS at g=%ld", cpus[idx].name, g);
        break;
    }
}

/* In sigrcu_handler(): */
if (atomic_load(&c->in_read) == 0) {
    long t = atomic_load(&force_target);
    long cur = atomic_load(&c->qs_seq);
    while (t > cur) {
        if (atomic_compare_exchange_weak(&c->qs_seq, &cur, t)) {
            atomic_fetch_add(&c->forced_qs, 1);
            handler_reported[idx] = 1;
            break;
        }
    }
}
```

**Tested**: Yes — verified in the negative control section of `repro/test_bugMC-3_qs_seq_regression.sh` against the exact same Level-1 timing interleaving (0/5 regressions/false stalls in both `gp12_fqs` and `gp34_stall`).

## Bug 2: Cross-GP handler_reported\[\] poisoning causes stale FQS suppression

**Conditions** · Required debugger thread pausing across consecutive grace periods; causes false stalls on unmasked spinning readers

**Location**: `rcu_lab.c:79`, `rcu_lab.c:114-116`, `rcu_lab.c:200`, `rcu_lab.c:230-231`

### Impact

When a forced-QS signal handler from grace period `g` is delayed between updating `cpus[idx].qs_seq` and setting `handler_reported[idx] = 1`, the delayed write lands inside grace period `g + 1` after `gp_round()` has reset `handler_reported[]`. For the remainder of `g + 1`, `gp_round()` skips sending forced-QS `SIGRTMIN` signals to CPU `idx` even though `cpus[idx].qs_seq < target`.

- **Observed harm**: In the unmodified `main()` run (transition from Scenario B `g=3` to Scenario C `g=4`), `cpu2` (`BUSY_UNMASKED`, `irqs_masked=0`) receives zero forced-QS signals during `g=4` (`cpus[2].qs_seq` remains `3`, `cpus[2].forced_qs` remains `1`, `forced=24` instead of `25`). When `stall_ms` expires, `maybe_check_stall()` on a healthy `NORMAL` CPU (`rcu_lab.c:146-152`) observes `cpus[2].qs_seq < 4` and emits a false stall report on healthy unmasked `cpu2` (`INFO: rcu_lab detected stall on cpu2 (g=4, 503 ms into GP, in_read=0, irqs_masked=0)`). The poisoned state does not self-recover during `g + 1`.
- **Conditional consequences**: In any two consecutive grace periods containing a `BUSY_UNMASKED` CPU and no `BUSY_BLOCKED` CPU, `g + 1` stalls unnecessarily for `stall_ms` instead of finishing via forced QS; if no `NORMAL` CPU is present to run `maybe_check_stall()`, `gp_round()` livelocks permanently because `pending` stays non-zero while `handler_reported[idx]` suppresses all forced-QS signals.

### Trigger scenario

Configuration: unmodified `rcu_lab.c` (`HEAD` commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`), compiled with `cc -std=c11 -O2 -g -Wall -Wextra -pthread`, running its built-in `main()` sequence (Scenario B `g=3` immediately followed by Scenario C `g=4`, where `cpu2` runs in `BUSY_UNMASKED` mode).

| Step | Thread | Event |
|---|---|---|
| 1 | `main` (`gp_round`, `g=3`) | After `first_fqs_ms`, sends `SIGRTMIN` to `cpu2` via `pthread_sigqueue()` (`rcu_lab.c:245`). |
| 2 | `cpu2` (`sigrcu_handler`) | Checks `in_read == 0`, reads `t = 3`, stores `cpus[2].qs_seq = 3` (`rcu_lab.c:114`) and increments `cpus[2].forced_qs` (`rcu_lab.c:115`). |
| 3 | `cpu2` (`sigrcu_handler`) | Preempted before executing `handler_reported[2] = 1` (`rcu_lab.c:116`). |
| 4 | `main` (`gp_round`, `g=3`) | Loops back to `rcu_lab.c:216-218`, observes `cpus[2].qs_seq == 3 >= 3` (`pending == 0`), finishes `g=3`, starts `cpu3`, and enters `gp_round()` for `g=4`. |
| 5 | `main` (`gp_round`, `g=4`) | Sets `gp_seq = 4`, `force_target = 4`, and clears `handler_reported[0..3] = 0` (`rcu_lab.c:198-200`). |
| 6 | `cpu2` (`sigrcu_handler`) | Resumes from `g=3` and writes `handler_reported[2] = 1` (`rcu_lab.c:116`) while `gp_seq == 4` and `cpus[2].qs_seq == 3`. |
| 7 | `main` (`gp_round`, `g=4`) | Every FQS iteration checks `if (handler_reported[2]) continue;` (`rcu_lab.c:231`) and skips forcing `cpu2` for the entire duration of `g=4`. |
| 8 | `cpu0`/`cpu1` (`maybe_check_stall`) | After `stall_ms` (500 ms), observes `cpus[2].qs_seq < 4` and reports a false stall on `cpu2` (`irqs_masked=0`) (`rcu_lab.c:146-152`). |

### Root cause

`handler_reported[MAX_TASKS]` (`rcu_lab.c:79`) is declared as an untagged boolean `static volatile sig_atomic_t` array (which also carries no cross-thread synchronization). In `sigrcu_handler()` (`rcu_lab.c:114-116`):

```c
atomic_store(&c->qs_seq, t);        /* L114 */
atomic_fetch_add(&c->forced_qs, 1); /* L115 */
handler_reported[idx] = 1;          /* L116 */
```

Publishing `cpus[idx].qs_seq = t` at line 114 immediately satisfies `gp_round()`'s completion condition (`atomic_load(&cpus[i].qs_seq) < target` at `rcu_lab.c:217-218`), allowing `gp_round()` to complete GP `t`, start GP `t + 1`, and run its one-time reset `handler_reported[i] = 0` (`rcu_lab.c:200`) before `sigrcu_handler()` executes line 116. Because `handler_reported[idx]` stores a boolean `1` rather than the GP sequence number `t`, the delayed write from GP `t` is indistinguishable from a report for GP `t + 1`. In `gp_round()` (`rcu_lab.c:230-231`), `if (handler_reported[i]) continue;` then permanently blocks forced-QS signaling for CPU `i` throughout GP `t + 1`, even though line 230 (`if (atomic_load(&cpus[i].qs_seq) >= target) continue;`) already prevents redundant same-GP forcing.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/10 |
| Controlled timing | 5/5 |

- **Test path**: `repro/test_bugMC-4_stale_handler_reported.sh`
- **Method**: Level 1 (`Controlled timing`) via `gdb` `scheduler-locking` on unmodified `HEAD:rcu_lab.c` compiled with `cc -std=c11 -O2 -g -Wall -Wextra -pthread`. Zero source modifications and zero state injection.
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-4_stale_handler_reported.sh < /dev/null 2>&1 | tee confirmation/MC-4/repro.log
  ```
- **Decisive verbatim output (Level 1, Trial 1 of 5)**:
  ```text
  === Level 1: Controlled timing (5 trials on unmodified HEAD:rcu_lab.c) ===
    Trial 1: TRIGGERED (false stall on healthy cpu2 in g=4, FQS suppressed, qs_seq=3, forced_qs=1, handler_reported[2]=1)
    Trial 2: TRIGGERED (false stall on healthy cpu2 in g=4, FQS suppressed, qs_seq=3, forced_qs=1, handler_reported[2]=1)
    Trial 3: TRIGGERED (false stall on healthy cpu2 in g=4, FQS suppressed, qs_seq=3, forced_qs=1, handler_reported[2]=1)
    Trial 4: TRIGGERED (false stall on healthy cpu2 in g=4, FQS suppressed, qs_seq=3, forced_qs=1, handler_reported[2]=1)
    Trial 5: TRIGGERED (false stall on healthy cpu2 in g=4, FQS suppressed, qs_seq=3, forced_qs=1, handler_reported[2]=1)

  Level 1 decisive output (trial 1):
  [GDB-1] Pre-L116 pause: gp_seq=3 cpus[2].qs_seq=3 cpus[2].forced_qs=1 handler_reported[2]=0
  [GDB-2] Main past L200 in g=4: cpus[2].qs_seq=3 handler_reported[2]=0 -> releasing all threads
  [GDB-3] End of g=4: cpus[2].qs_seq=3 cpus[2].forced_qs=1 handler_reported[2]=1
  [rcu_lab    141ms] scenario B: cpu2 spins in a QS-less loop, but signals reach it
  [rcu_lab    151ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
  [rcu_lab    201ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    221ms] g=3 GP end (70 ms, forced=1)
  [rcu_lab    221ms] B done: forced=1 stalled=0
  [rcu_lab    221ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
  [rcu_lab    223ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
  [rcu_lab    273ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    474ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    678ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    725ms] INFO: rcu_lab detected stall on cpu2 (g=4, 503 ms into GP, in_read=0, irqs_masked=0)
  [rcu_lab    725ms] INFO: rcu_lab detected stall on cpu3 (g=4, 503 ms into GP, in_read=0, irqs_masked=1)
  [rcu_lab    739ms] g=4 still waiting after 517 ms (forced=24): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    739ms] C done: forced=24 stalled=1 (this is what 'INFO: rcu detected stalls' means)
  Level 1 (Controlled timing) reproduced: 5/5
  ```
- **Expected vs. observed**: In a healthy run (Level 0 baseline), `g=4` forces `cpu2` at +50 ms (`cpu2: still in qsmask -> force QS`), records `forced=25`, and reports a stall **only** on `cpu3` (`irqs_masked=1`). Under the reproduced interleaving, `g=4` never forces `cpu2` (`forced=24`, `cpus[2].qs_seq=3`, `cpus[2].forced_qs=1`, `handler_reported[2]=1`) and falsely reports `INFO: rcu_lab detected stall on cpu2 (g=4, 503 ms into GP, in_read=0, irqs_masked=0)`.
- **Control (suggested fix verified)**: Applying the fix below to a scratch copy and replaying the exact same post-L115 / pre-return `sigrcu_handler` pause into `g=4` produced `0/3` false stalls:
  ```text
  [CTRL-1] Pre-ret pause: gp_seq=3 cpus[2].qs_seq=3 cpus[2].forced_qs=1
  [CTRL-2] Main in g=4: cpus[2].qs_seq=3 -> releasing all threads
  [CTRL-3] End of g=4: cpus[2].qs_seq=4 cpus[2].forced_qs=2
  [rcu_lab    263ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    716ms] INFO: rcu_lab detected stall on cpu3 (g=4, 504 ms into GP, in_read=0, irqs_masked=1)
  [rcu_lab    727ms] g=4 still waiting after 515 ms (forced=25): ...
  Control (fixed) false-stall triggers: 0/3
  ```

### Suggested fix

Remove the redundant, untagged `handler_reported[]` array and all three of its uses (`rcu_lab.c:79`, `rcu_lab.c:116`, `rcu_lab.c:200`, `rcu_lab.c:231`), relying solely on the monotonic atomic check `if (atomic_load(&cpus[i].qs_seq) >= target) continue;` (`rcu_lab.c:230`). (Alternatively, if a separate handler-reported marker is kept for diagnostics, replace it with an `_Atomic long` GP sequence number checked via `>= target`.)

This fix was **tested** in the reproduction script's control run (`0/3` triggers under the identical thread interleaving, with `cpus[2].qs_seq == 4`, `cpus[2].forced_qs == 2`, and `forced=25` in `g=4`).

## Bug 3: Permanent grace-period livelock on BUSY_UNMASKED CPU due to cross-GP handler_reported\[\] poisoning

**Conditions** · Required debugger pausing; permanent livelock needs a dedicated spinning-only driver, while default runs falsely stall

**Location**: rcu_lab.c:79, rcu_lab.c:114-116, rcu_lab.c:190-192, rcu_lab.c:200, rcu_lab.c:216-218, rcu_lab.c:230-231

### Impact

When a grace period completes and the next grace period starts while a `BUSY_UNMASKED` reader thread is delayed inside `sigrcu_handler()`, the subsequent grace period permanently stops sending forced quiescent-state (`SIGRTMIN`) signals to that CPU. Because a `BUSY_UNMASKED` CPU spins without ever self-reporting a quiescent state (`rcu_lab.c:190-192`), it never advances `cpus[i].qs_seq` for the new grace period:

- **Permanent livelock (no `NORMAL` peer CPUs)**: `gp_round()` (`rcu_lab.c:197-268`) loops forever in its 20 ms forced-QS wait loop without completing the grace period, without sending another signal, and without ever returning (no thread calls `maybe_check_stall()`). Recovery never occurs without external termination.
- **Grace-period failure and false stall report (with `NORMAL` peer CPUs, including `main()` Scenario B → Scenario C)**: `gp_round()` never forces the unmasked CPU (`forced=0` for that CPU), fails to complete the grace period normally, and after `stall_ms` (500 ms) a peer CPU's `maybe_check_stall()` (`rcu_lab.c:146-152`) emits a false stall report on the unmasked CPU (`INFO: rcu_lab detected stall on cpu2 (..., in_read=0, irqs_masked=0)`) and aborts `gp_round()` with `stalled=1`.

### Trigger scenario

Preconditions: `rcu_lab.c` (commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`) running two consecutive `gp_round()` calls (`g = k` followed by `g = k + 1`, as in `main()`'s Scenario B `g=3` → Scenario C `g=4` or any two consecutive grace periods) with at least one `BUSY_UNMASKED` CPU (`idx`).

| Step | Thread | Event |
|---|---|---|
| 1 | `main` (`gp_round`) | Runs GP `k` (`target = k`, `force_target = k`, `handler_reported[idx] = 0`). After `first_fqs_ms` (50 ms), sends `SIGRTMIN` to `cpus[idx].tid` (`rcu_lab.c:245`). |
| 2 | `cpu[idx]` (`sigrcu_handler`) | Observes `in_read == 0`, loads `t = k > cur`, executes `atomic_store(&c->qs_seq, k)` (`rcu_lab.c:114`) and `atomic_fetch_add(&c->forced_qs, 1)` (`rcu_lab.c:115`), then is preempted before `handler_reported[idx] = 1` (`rcu_lab.c:116`). |
| 3 | `main` (`gp_round`) | Immediately re-checks `cpus[i].qs_seq < k` (`rcu_lab.c:216-218`), sees `pending == 0`, completes GP `k`, and starts GP `k + 1` (`target = k + 1`, `force_target = k + 1`). |
| 4 | `main` (`gp_round`) | Clears `handler_reported[0..nr_cpus-1] = 0` at GP `k + 1` entry (`rcu_lab.c:200`). |
| 5 | `cpu[idx]` (`sigrcu_handler`) | Resumes from preemption and executes the delayed store `handler_reported[idx] = 1` (`rcu_lab.c:116`) from GP `k`, poisoning GP `k + 1`. |
| 6 | `main` (`gp_round`) | Enters the GP `k + 1` wait loop. On every 20 ms FQS scan, `cpus[idx].qs_seq` (`k`) is `< k + 1` (`rcu_lab.c:230`), but `if (handler_reported[i]) continue;` (`rcu_lab.c:231`) permanently skips signaling `cpu[idx]`. |

### Root cause

`handler_reported[MAX_TASKS]` (`rcu_lab.c`, `HEAD` line 79) is an untagged boolean flag (`static volatile sig_atomic_t`) rather than a grace-period-tagged atomic sequence number, and `sigrcu_handler()` writes it *after* publishing `c->qs_seq = t`:

1. At `rcu_lab.c:114`, `atomic_store(&c->qs_seq, t)` immediately makes the CPU's quiescent state visible to `gp_round()` (`rcu_lab.c:216-218`), allowing GP `k` to terminate and GP `k + 1` to execute its one-time reset `handler_reported[i] = 0` (`rcu_lab.c:200`) before `sigrcu_handler()` executes `handler_reported[idx] = 1` at `rcu_lab.c:116`.
2. Because `handler_reported[idx]` stores `1` instead of the grace-period sequence `t`, the stale write from GP `k` is indistinguishable from a report belonging to GP `k + 1`.
3. `gp_round()` never resets `handler_reported[i]` inside the wait loop (`rcu_lab.c:213-251`) and unconditionally skips `pthread_sigqueue()` whenever `handler_reported[i]` is non-zero (`rcu_lab.c:231`).
4. In addition, `handler_reported[idx]` is accessed concurrently from `sigrcu_handler()` on a reader thread and from `gp_round()` on the main thread without C11 atomics (`volatile sig_atomic_t` is only async-signal-safe within a single thread).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | 5/5 |
| Controlled timing | 5/5 |
| Controlled timing | 5/5 |

(The three `Controlled timing` rows correspond respectively to unmodified `main()` `g=3 -> g=4`, the 1-CPU `BUSY_UNMASKED` permanent-livelock driver, and the 2-GP Scenario B driver with `NORMAL` peer CPUs.)

- **Test path**: `repro/test_bugMC-5_handler_reported_livelock.sh`
- **Source modification on affected code**: None. All affected-code batches compile unmodified `HEAD:rcu_lab.c` (commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`) and use only `gdb` thread-scheduling pause (`set scheduler-locking on`) at `rcu_lab.c:116` until GP `k + 1` passes `rcu_lab.c:200`, then release all threads freely.
- **Exact command**:
  ```bash
  timeout -k 10s 180s repro/test_bugMC-5_handler_reported_livelock.sh < /dev/null 2>&1 | tee confirmation/MC-5/repro.log
  ```

#### Key verbatim output

**1. Unmodified `main()` (`g=3 -> g=4`, 5/5 reproduced):**
```text
[gdb-timing] Paused cpu2 (thread 4) at rcu_lab_orig.c:116: qs_seq=3, handler_reported=0
[gdb-timing] Main (thread 1) at rcu_lab_orig.c:202 in g=4: handler_reported[2]=0
[gdb-timing] Resumed cpu2 across rcu_lab_orig.c:116: handler_reported[2]=1, qs_seq=3
[rcu_lab    213ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
[rcu_lab    213ms]   cpu0: self-reported QS at g=4
[rcu_lab    216ms]   cpu1: self-reported QS at g=4
[rcu_lab    263ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    464ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    665ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    716ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
[rcu_lab    716ms] INFO: rcu_lab detected stall on cpu2 (g=4, 503 ms into GP, in_read=0, irqs_masked=0)
[rcu_lab    716ms] INFO: rcu_lab detected stall on cpu3 (g=4, 503 ms into GP, in_read=0, irqs_masked=1)
Level 1 (Controlled timing, unmodified main g=3->g=4): 5/5
```

**2. 1-CPU `BUSY_UNMASKED` permanent livelock (5/5 reproduced; >3000 ms = 6× `stall_ms`, 60× `first_fqs_ms`, 150× 20 ms FQS poll):**
```text
[gdb-timing] Paused cpu0 (thread 3) at rcu_lab_orig.c:116: qs_seq=1, handler_reported=0
[rcu_lab     70ms] g=1 GP end (70 ms, forced=1)
[driver] GP 1 returned: forced=1 stalled=0
[gdb-timing] Main (thread 1) at rcu_lab_orig.c:202 in g=2: handler_reported[0]=0
[gdb-timing] Resumed cpu0 across rcu_lab_orig.c:116: handler_reported[0]=1, qs_seq=1
[rcu_lab     72ms] g=2 GP start (bits set for all 1 CPUs, stall deadline 500 ms)
[monitor + 500ms] gp_seq=2 g_in_gp=1 g_stall_claimed=0 cpu0(qs_seq=1 in_read=0 forced_qs=1 handler_reported=1 sigrtmin_blocked=0) main_vctx_delta=23 cpu0_utime_delta=49
[monitor +1001ms] gp_seq=2 g_in_gp=1 g_stall_claimed=0 cpu0(qs_seq=1 in_read=0 forced_qs=1 handler_reported=1 sigrtmin_blocked=0) main_vctx_delta=48 cpu0_utime_delta=99
[monitor +1501ms] gp_seq=2 g_in_gp=1 g_stall_claimed=0 cpu0(qs_seq=1 in_read=0 forced_qs=1 handler_reported=1 sigrtmin_blocked=0) main_vctx_delta=73 cpu0_utime_delta=150
[monitor +2001ms] gp_seq=2 g_in_gp=1 g_stall_claimed=0 cpu0(qs_seq=1 in_read=0 forced_qs=1 handler_reported=1 sigrtmin_blocked=0) main_vctx_delta=98 cpu0_utime_delta=200
[monitor +2501ms] gp_seq=2 g_in_gp=1 g_stall_claimed=0 cpu0(qs_seq=1 in_read=0 forced_qs=1 handler_reported=1 sigrtmin_blocked=0) main_vctx_delta=123 cpu0_utime_delta=250
[monitor +3001ms] gp_seq=2 g_in_gp=1 g_stall_claimed=0 cpu0(qs_seq=1 in_read=0 forced_qs=1 handler_reported=1 sigrtmin_blocked=0) main_vctx_delta=148 cpu0_utime_delta=300
LIVELOCK_CONFIRMED: GP 2 made zero progress for >3000ms (6x stall_ms=500ms, 60x first_fqs_ms=50ms, 150x 20ms FQS poll) while gp_round() and cpu0 remained actively running
Level 1 (Controlled timing, 1-CPU BUSY_UNMASKED livelock): 5/5
```
This satisfies all three liveness-reproduction criteria: (a) the progress precondition stays true (`gp_seq=2`, `g_in_gp=1`, `cpu0.in_read=0`, `sigrtmin_blocked=0`, `cpu0.qs_seq=1 < 2`); (b) both threads remain actively executing (`main_vctx_delta` increases by ~25 every 500 ms from the 20 ms FQS loop; `cpu0_utime_delta` increases by ~50 jiffies every 500 ms = 100% CPU spinning); and (c) after 3001 ms, zero progress has occurred (`forced_qs=1`, `qs_seq=1`).

**3. 2-GP Scenario B with `NORMAL` peer CPUs (`cpu0, cpu1` `NORMAL` + `cpu2` `BUSY_UNMASKED`, 5/5 reproduced):**
```text
[rcu_lab     85ms] g=2 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
[rcu_lab     85ms]   cpu0: self-reported QS at g=2
[rcu_lab     88ms]   cpu1: self-reported QS at g=2
[rcu_lab    587ms]   tick on cpu1: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
[rcu_lab    587ms] INFO: rcu_lab detected stall on cpu2 (g=2, 502 ms into GP, in_read=0, irqs_masked=0)
[rcu_lab    596ms] g=2 still waiting after 511 ms (forced=0): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
[driver] Scenario B GP 2 returned: forced=0 stalled=1
Level 1 (Controlled timing, Scenario B 2-GP spurious stall): 5/5
```

- **Observed vs. expected**: Expected behavior (`README.md:88-120`) is that any `BUSY_UNMASKED` CPU (`irqs_masked=0`) is forced via `SIGRTMIN` in every grace period and passes QS within ~70 ms (`forced=1, stalled=0`), and in `main()`'s `g=4` only `cpu3` (`irqs_masked=1`) stalls. Observed behavior under the cross-GP race is permanent livelock (1-CPU `BUSY_UNMASKED`) or zero forced signals and a false stall on `cpu2` (`irqs_masked=0`).
- **Controls**:
  - Negative controls without the L116 pause (Controls A & B in `confirmation/MC-5/repro.log#L161-L182`): GP 2 completes cleanly in 70 ms (`forced=1, stalled=0`).
  - Fixed controls under the exact same `gdb` pause at L116 (Controls C1 & C2 in `confirmation/MC-5/repro.log#L183-L275`): GP 2 completes in 70 ms (`GP 2 returned: forced=2 stalled=0`), and `main()`'s `g=4` forces `cpu2` normally and reports a stall only on `cpu3` (`irqs_masked=1`).

### Suggested fix

Either remove `handler_reported[]` completely (since `gp_round()` already checks `if (atomic_load(&cpus[i].qs_seq) >= target) continue;` at `rcu_lab.c:230` and `sigrcu_handler()` atomically stores `t` into `c->qs_seq` at `rcu_lab.c:114`), or replace the untagged boolean with a GP-sequence-tagged atomic array:

```c
static atomic_long handler_reported[MAX_TASKS];

/* in sigrcu_handler(): */
atomic_store(&handler_reported[idx], t);

/* in gp_round(): remove the handler_reported[i] = 0 reset loop at L200, and at L231: */
if (atomic_load(&handler_reported[i]) >= target) continue;
```

- **Tested**: Yes — verified in Controls C1 and C2 of `repro/test_bugMC-5_handler_reported_livelock.sh` under the identical `gdb` pause at `rcu_lab.c:116`; both the 1-CPU `BUSY_UNMASKED` livelock and `main()`'s `g=4` false stall on `cpu2` were eliminated (`GP 2 returned: forced=2 stalled=0` in 70 ms, and `cpu2` forced normally in `g=4`).

## Bug 4: Untagged queued SIGRTMIN from a prior GP executes forced QS for a subsequent GP

**Conditions** · Required handler-entry timing delays; corrupts forced-signal attribution without violating read-side safety

**Location**: `rcu_lab.c:111-116`, `rcu_lab.c:199`, `rcu_lab.c:226-250`

### Impact

When a real-time `SIGRTMIN` queued during grace period `N` is handled after grace period `N+1` updates global `force_target`, `sigrcu_handler()` executes a forced quiescent state (QS) on behalf of grace period `N+1` even though grace period `N+1` sent zero forced-QS signals to that CPU. This produces permanent, directly observable accounting and progress corruption for callers (`gp_round()` and `main()`):

- **On a `NORMAL` reader (`cpu0`)**: grace period `N+1` completes immediately (`0 ms`) with `forced=0` (`*out_forced = 0`) and suppresses `rcu_read_unlock()`'s self-report (`cpu0: self-reported QS at g=2` is never logged and `cpus[0].self_qs` is not incremented), while `cpus[0].forced_qs` increments (`0 -> 1`) and `handler_reported[0]` becomes `1`.
- **On a QS-less `BUSY_UNMASKED` reader (`cpu2`)**: when grace period `N` (`g=3`) queues two non-coalesced `SIGRTMIN` signals during a preemption window (`B done: forced=2`), the stale second signal silently satisfies `cpu2` in grace period `N+1` (`g=4`), causing `g=4` to skip forcing `cpu2` completely (`cpu2: still in qsmask -> force QS` disappears from `g=4` and `C done` drops from `forced=25` to `forced=24`).
- **Non-coalesced RT signal accumulation**: because `pthread_sigqueue(..., SIGRTMIN, ...)` queues real-time signals every 20 ms without coalescing, blocked CPUs accumulate pending signals in the kernel per-UID queue (24 queued signals in a single 500 ms stall in Scenario C, `forced=25`). Under constrained `RLIMIT_SIGPENDING`, exhausting the per-UID queue causes `pthread_sigqueue()` to fail with `EAGAIN` across the process/UID, blocking forced-QS delivery even to healthy unblocked CPUs.

**Boundary on read-side safety**: this defect does not by itself violate RCU read-side critical-section exclusion (`in_read > 0`), because `sigrcu_handler()` runs on the target reader thread's own stack, checks `atomic_load(&c->in_read) == 0` (`rcu_lab.c:110`) before loading `force_target`, and `gp_round()` increments `gp_seq` (`rcu_lab.c:198`) before publishing `force_target` (`rcu_lab.c:199`). The corruption is permanent for per-GP forced-QS attribution, `*out_forced`, per-CPU `forced_qs`/`self_qs`, and grace-period completion logs.

### Trigger scenario

Prerequisites: two consecutive `gp_round()` calls in the same process (present in stock `main()` in both Scenario A `g=1 -> g=2` and Scenario B -> Scenario C `g=3 -> g=4`).

**Path 1 (Normal reader self-report racing with queued `SIGRTMIN`):**
1. Grace period `g=1` starts (`gp_seq = 1`, `force_target = 1`, `handler_reported[0] = 0`).
2. `cpu0` exits `rcu_read_lock` (`in_read = 0`) and enters `rcu_read_unlock()` (`rcu_lab.c:160-164`), loading `g = 1` before storing `cpus[0].qs_seq = 1`.
3. `gp_round()` wakes from its FQS wait, observes `cpus[0].qs_seq < 1`, and queues `SIGRTMIN` to `cpus[0].tid` with `sival_ptr = 0` (`rcu_lab.c:244-245`, `forced_this_gp = 1`).
4. Concurrently, `cpu0` stores `cpus[0].qs_seq = 1` (`rcu_lab.c:164`); `gp_round()` sees `pending == 0` and completes `g=1` (`forced=1`).
5. The queued `g=1` `SIGRTMIN` is delivered to `cpu0`, enters `sigrcu_handler()`, passes `atomic_load(&c->in_read) == 0` (`rcu_lab.c:110`), and is preempted before line 111.
6. Grace period `g=2` starts and stores `gp_seq = 2`, `force_target = 2`, `handler_reported[0] = 0` (`rcu_lab.c:198-200`), sending zero FQS signals.
7. The stale `g=1` `sigrcu_handler()` resumes at `rcu_lab.c:111`, loads `t = atomic_load(&force_target) == 2`, sees `2 > 1`, stores `cpus[0].qs_seq = 2`, increments `cpus[0].forced_qs`, and sets `handler_reported[0] = 1` (`rcu_lab.c:114-116`).
8. `gp_round()` for `g=2` immediately observes `pending == 0` and exits with `g=2 GP end (0 ms, forced=0)` while `cpu0` never self-reports for `g=2`.

**Path 2 (Non-coalesced `SIGRTMIN` queue carryover on `BUSY_UNMASKED` `cpu2` in stock `main()`):**
1. In Scenario B (`g=3`), `gp_round()` queues a first `SIGRTMIN` to `cpu2`. If `cpu2` is preempted for >20 ms at handler entry before `handler_reported[2] = 1` is set, `gp_round()` queues a second non-coalesced `SIGRTMIN` during `g=3` (`forced=2`).
2. Signal #1 completes `g=3` (`cpus[2].qs_seq = 3`, `B done: forced=2`).
3. Scenario C (`g=4`) starts immediately with `force_target = 4`.
4. Signal #2 (queued during `g=3`) executes `sigrcu_handler()`, reads `force_target = 4`, and writes `cpus[2].qs_seq = 4` before `g=4` sends any FQS signal to `cpu2`.

### Root cause

In `gp_round()` (`rcu_lab.c:243-246`), forced-QS signaling uses `pthread_sigqueue(cpus[i].tid, SIGRTMIN, sv)` with only the CPU index `i` stored in `sv.sival_ptr`:

- **No GP sequence tag**: `sigrcu_handler()` (`rcu_lab.c:102, 111-116`) cannot identify which grace period originated a delivered `SIGRTMIN`. Instead, it reads the mutable global `force_target` (`rcu_lab.c:111`), which `gp_round()` overwrites on every new grace period (`rcu_lab.c:199`). Any delayed or queued signal from grace period `N` therefore adopts `force_target = N+1` and mutates `cpus[idx].qs_seq`, `cpus[idx].forced_qs`, and `handler_reported[idx]` for grace period `N+1`.
- **No coalescing of pending RT signals**: `SIGRTMIN` is a real-time signal, so each 20 ms iteration of `gp_round()` (`rcu_lab.c:226-246`) appends another uncoalesced entry to the kernel's per-UID RT signal queue whenever `qs_seq < target && !handler_reported[i]`. Extra queued signals survive past the grace period that sent them and can exhaust `RLIMIT_SIGPENDING` on blocked CPUs.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/10 |
| Controlled timing | 0/5 (CPU contention); 5/5 (`LD_PRELOAD` handler-entry delay on unmodified binary) |
| Source timing hook | 5/5 |

- **Test script**: `repro/test_bugMC-6_stale_sigrtmin_cross_gp.sh`
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-6_stale_sigrtmin_cross_gp.sh < /dev/null
  ```
- **Source modifications**:
  - Level 0 and Level 1 (`Controlled timing` via CPU contention and via `LD_PRELOAD` 35 ms handler-entry timing delay): **none** — executed directly against pristine `HEAD:rcu_lab.c` (`e34f7f4289ea500c3e1733e27dd148d75c38da3e`) compiled with `cc -std=c11 -O2 -Wall -Wextra -pthread`.
  - Level 3 (`Source timing hook`): minimal timing-only spin-waits added to a temporary copy of `HEAD:rcu_lab.c` (no logic or state changes) to widen the nanosecond window between `pthread_sigqueue()`, `atomic_store(&cpus[0].qs_seq, g)`, and `sigrcu_handler()` line 111.

#### Decisive verbatim output — Controlled timing on unmodified `rcu_lab` (5/5)

```text
[rcu_lab    140ms] scenario B: cpu2 spins in a QS-less loop, but signals reach it
[rcu_lab    141ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
[rcu_lab    141ms]   cpu1: self-reported QS at g=3
[rcu_lab    144ms]   cpu0: self-reported QS at g=3
[rcu_lab    191ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    231ms] g=3 GP end (90 ms, forced=2)
[rcu_lab    231ms] B done: forced=2 stalled=0
[rcu_lab    231ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
[rcu_lab    231ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
[rcu_lab    237ms]   cpu0: self-reported QS at g=4
[rcu_lab    238ms]   cpu1: self-reported QS at g=4
[rcu_lab    281ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    482ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    682ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    732ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
[rcu_lab    732ms] INFO: rcu_lab detected stall on cpu3 (g=4, 501 ms into GP, in_read=0, irqs_masked=1)
[rcu_lab    743ms] g=4 still waiting after 512 ms (forced=24): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
[rcu_lab    743ms] C done: forced=24 stalled=1 (this is what 'INFO: rcu detected stalls' means)
Level 1b (Controlled timing on unmodified rcu_lab) cross-GP triggers: 5/5
```

- **Observed vs. expected**: `g=3` queued 2 signals to `cpu2` (`B done: forced=2`), and the stale second signal satisfied `cpu2` in `g=4` with **0** `pthread_sigqueue()` calls sent to `cpu2` during `g=4` (`cpu2: still in qsmask -> force QS` is absent in `g=4`, `C done: forced=24`). Expected behavior: `g=4` rejects the stale `g=3` signal and forces `cpu2` itself (`cpu2: still in qsmask -> force QS` logged at ~281 ms, `C done: forced=25`).

#### Decisive verbatim output — Source timing hook on `NORMAL` `cpu0` (5/5)

```text
[rcu_lab      0ms] g=1 GP start (bits set for all 1 CPUs, stall deadline 500 ms)
[rcu_lab     50ms]   cpu0: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab     50ms] g=1 GP end (50 ms, forced=1)
[rcu_lab     51ms] g=2 GP start (bits set for all 1 CPUs, stall deadline 500 ms)
[rcu_lab     51ms] g=2 GP end (0 ms, forced=0)
[rcu_lab     51ms]   cpu0: self-reported QS at g=1
[rcu_lab     51ms] SUMMARY GP1: out_forced=1 cpu0.qs_seq=1 cpu0.self_qs=0 cpu0.forced_qs=0 handler_paused=1
[rcu_lab     51ms] SUMMARY GP2: out_forced=0 cpu0.qs_seq=2 cpu0.self_qs=1 cpu0.forced_qs=1 handler_reported[0]=1
RESULT: BUG_REPRODUCED (GP2 sent forced=0 signals, yet stale GP1 SIGRTMIN executed forced QS for GP2: cpu0.forced_qs 0->1, cpu0.self_qs=1, cpu0.qs_seq=2)
Level 3 (Source timing hook, exact MC-6 CE) triggers: 5/5
```

- **Observed vs. expected**: `g=2` ended in `0 ms` with `forced=0` and **no** `cpu0: self-reported QS at g=2`, yet `cpu0.qs_seq` advanced to `2`, `cpu0.forced_qs` incremented `0 -> 1`, and `handler_reported[0]` became `1` via `g=1`'s stale signal. Expected behavior: the stale `g=1` signal is ignored in `g=2`, `cpu0` self-reports `g=2` (`cpu0.self_qs=2`, `cpu0.forced_qs=0`, `handler_reported[0]=0`), and `g=2` ends at `50 ms, forced=0`.

#### Negative controls (tested with the suggested fix)

Running both the Level 1b `LD_PRELOAD` test and the Level 3 timing-hook test against the GP-tagged fix yielded **0/5** triggers in both:

```text
[rcu_lab    281ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    742ms] C done: forced=25 stalled=1 (this is what 'INFO: rcu detected stalls' means)
Level 1b Negative Control cross-GP triggers: 0/5 (expected 0/5: g=4 rejects stale g=3 signal and forces cpu2, pthread_sigqueue_total=3)
```

```text
[rcu_lab     52ms] g=2 GP start (bits set for all 1 CPUs, stall deadline 500 ms)
[rcu_lab     52ms]   cpu0: self-reported QS at g=1
[rcu_lab     59ms]   cpu0: self-reported QS at g=2
[rcu_lab    102ms] g=2 GP end (50 ms, forced=0)
[rcu_lab    102ms] SUMMARY GP2: out_forced=0 cpu0.qs_seq=2 cpu0.self_qs=2 cpu0.forced_qs=0 handler_reported[0]=0
RESULT: NO_BUG (GP2 out_forced=0, cpu0.forced_qs 0->0, cpu0.self_qs=2)
Level 3 Negative Control triggers: 0/5 (expected 0/5)
```

### Suggested fix

1. **Tag each forced-QS signal with the originating grace-period sequence** in `gp_round()` (`rcu_lab.c:244`) and validate it in `sigrcu_handler()` (`rcu_lab.c:111`) before updating `qs_seq`, `forced_qs`, or `handler_reported[idx]`:
   - Pack `(target, i)` into `sv.sival_ptr` (e.g., `((uintptr_t)target << 8) | (uintptr_t)i`, since `MAX_TASKS == 8`), or store the pending target per CPU in an atomic slot.
   - In `sigrcu_handler()`, extract `sig_target` and return immediately if `sig_target != atomic_load(&force_target)` (or use `sig_target` directly instead of the mutable global `force_target`, and reject `sig_target != atomic_load(&force_target)` before touching `handler_reported[idx]`).
2. **Prevent unbounded RT signal queue accumulation** (`rcu_lab.c:226-249`): switch from non-coalesced `pthread_sigqueue(..., SIGRTMIN, ...)` to a coalescing standard signal (e.g. `pthread_kill(cpus[i].tid, SIGUSR1)`) paired with a per-CPU atomic `force_req_seq[i]` storing the requested GP sequence (or track an in-flight flag per CPU cleared by the handler), so at most one signal is pending per CPU regardless of how long a CPU masks signals. Also note `pthread_sigqueue()` returns an error code directly rather than setting `errno` (`rcu_lab.c:245-249`).

**Tested**: Part 1 (GP-tagged `sival_ptr` validation) was tested in the reproduction script's negative controls and reduced triggers from `5/5` to `0/5` in both Level 1b and Level 3.

## Bug 5: Phantom / premature stall claim via untagged maybe_check_stall TOCTOU across GP boundaries

**Conditions** · Required external timing delays or debugger pausing across grace-period boundaries

**Location**: `rcu_lab.c:71-74`, `rcu_lab.c:131-137`, `rcu_lab.c:206-209`, `rcu_lab.c:219`, `rcu_lab.c:253-255`

### Impact

A healthy `NORMAL` reader thread delayed inside `maybe_check_stall()` across a grace-period (GP) boundary can claim `g_stall_claimed` after the GP it checked has already finished or been replaced by the next GP. This causes two distinct, unrecovered wrong outcomes for callers of `gp_round()` (`main()` at `rcu_lab.c:300`, `rcu_lab.c:308`, `rcu_lab.c:315`) and consumers of stall diagnostics:

1. **Phantom stall and misclassified GP completion**: After `gp_round()` observes `pending == 0` (`rcu_lab.c:218`) and clears `g_in_gp = 0` (`rcu_lab.c:253`), the delayed reader wins `g_stall_claimed` (`0 -> 1`) while no GP is active. `maybe_check_stall()` emits `"claims the report (self_detected=0)"` with zero offending CPUs (`INFO: rcu_lab detected stall` is never printed). If the CAS lands before `gp_round()` reads `g_stall_claimed` at `rcu_lab.c:255`, `gp_round()` misclassifies the cleanly completed GP as stalled (`"g=1 still waiting after ..."`, increments `*out_stalled`, and returns `1`, reporting `A done: forced=0 stalled=1` in Scenario A).
2. **Premature abort of the next grace period at ~0–4 ms**: If the delayed reader wins `g_stall_claimed` after `gp_round()` starts the next GP and resets `g_stall_claimed = 0` (`rcu_lab.c:208`), the new GP breaks out of its wait loop immediately at `rcu_lab.c:219` (~4 ms into a 500 ms deadline, `forced=0`, returning `stalled = 1`), and `maybe_check_stall()` reads the new GP's `force_target` and `g_gp_start`, printing false `"INFO: rcu_lab detected stall on cpu0/cpu1 (g=2, 4 ms into GP, in_read=0, irqs_masked=0)"` alerts against healthy CPUs.

Both consequences are permanent for the affected GP and summary counters (`*out_stalled`, return value of `gp_round()`, and emitted stall logs); no downstream guard or retry clears or corrects them.

### Trigger scenario

Configuration: unmodified `rcu_lab.c` (`HEAD` commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`, Scenario A with two `NORMAL` readers `cpu0` and `cpu1`, `stall_ms = 500`, `first_fqs_ms = 50`).

#### Case A — Phantom stall after GP completion and `g_in_gp = 0`

1. `main()` starts `g=1` (`gp_round()` at `rcu_lab.c:197-209`): sets `gp_seq = 1`, `force_target = 1`, `g_gp_start = t0`, `g_stall_deadline = t0 + 500`, `g_stall_claimed = 0`, `g_in_gp = 1`.
2. `cpu0` and `cpu1` self-report quiescent states (`qs_seq = 1`) at ~24–28 ms.
3. `cpu0` enters `maybe_check_stall(0)` (`rcu_lab.c:187`) and passes `L132` (`atomic_load(&g_in_gp) == 1`).
4. Wall-clock time passes `g_stall_deadline` (`t0 + 500 ms`) while `gp_round()` wakes from `L226`, observes `pending == 0` (`L216-218`), breaks out cleanly, and clears `g_in_gp = 0` (`L253`).
5. Before `gp_round()` reads `g_stall_claimed` at `L255` (during `L254` `now_ms()`), `cpu0` executes `L133` (`now_ms() >= g_stall_deadline`, still `g=1`'s deadline) and `L136` (`atomic_compare_exchange_strong(&g_stall_claimed, &expected, 1)`), winning the CAS while `g_in_gp == 0`.
6. `cpu0` logs a phantom stall claim with zero stalled CPUs; `gp_round()` reads `g_stall_claimed == 1` at `L255` and returns `stalled = 1` (`A done: forced=0 stalled=1`).

#### Case B — Phantom stall during idle gap (zero delay in `gp_round()`)

1. `g=1` starts (`g_stall_deadline = t0 + 500`, `g_in_gp = 1`); `cpu0` passes `L132` (`g_in_gp == 1`) and is preempted before `L133`.
2. `g=1` completes normally in 50 ms (`g=1 GP end (50 ms, forced=0)`) and sets `g_in_gp = 0` (`L253`), leaving `g_stall_deadline = t0 + 500` untouched.
3. After `t0 + 500 ms` passes while no GP is active (`g_in_gp == 0`), `cpu0` resumes at `L133`, compares against `g=1`'s stale `g_stall_deadline`, wins `L136` CAS, and emits a phantom stall claim between `g=1 GP end` and `g=2 GP start`.

#### Case C — Cross-GP premature abort of fresh `g=2`

1. During `g=1`, `cpu0` passes both `L132` (`g_in_gp == 1`) and `L133` (`now_ms() >= g_stall_deadline`), and is preempted immediately before `L136`.
2. `gp_round()` finishes `g=1` cleanly (`g=1 GP end`, `g_in_gp = 0`, `stalled = 0`) and starts `g=2` (`force_target = 2`, `g_gp_start = t0_2`, `g_stall_deadline = t0_2 + 500`, `g_stall_claimed = 0` at `L208`, `g_in_gp = 1` at `L209`).
3. `cpu0` resumes at `L136` and wins `g_stall_claimed` (`0 -> 1`) on fresh `g=2`.
4. `gp_round()` immediately hits `L219` (`if (atomic_load(&g_stall_claimed)) break;`), aborting `g=2` at ~4 ms (`forced=0`, `stalled=1`), while `cpu0` reads `force_target = 2` and `g_gp_start = t0_2` and prints false stall reports blaming `cpu0` and `cpu1`.

### Root cause

In `rcu_lab.c:71-74`, stall detection splits GP liveness (`g_in_gp`), deadline (`g_stall_deadline`), and claim ownership (`g_stall_claimed`) across separate untagged atomics, with `g_stall_claimed` represented as a bare `0/1` boolean rather than a GP-sequence-tagged value:

- `maybe_check_stall()` (`rcu_lab.c:131-137`) executes three uncoordinated atomic operations: load `g_in_gp` (`L132`), compare `now_ms()` against `g_stall_deadline` (`L133`), and CAS `g_stall_claimed` from `0` to `1` (`L136`). None of these steps verify that the GP active at `L132` is still active and identical at `L136`.
- `gp_round()` clears `g_in_gp = 0` at `rcu_lab.c:253` without invalidating `g_stall_deadline` or atomically closing `g_stall_claimed`, then reads `g_stall_claimed` at `rcu_lab.c:255` even when it exited the loop cleanly via `if (!pending) break;` (`rcu_lab.c:218`).
- At the start of the next GP, `gp_round()` resets `g_stall_claimed = 0` (`rcu_lab.c:208`) before publishing `g_in_gp = 1` (`rcu_lab.c:209`), allowing any ticker still paused between `L133` and `L136` from the prior GP to win the new GP's CAS and immediately abort `gp_round()` at `rcu_lab.c:219`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | 15/15 |

- **Test script**: `repro/test_bugMC-7_stall_toctou.sh`
- **Source modification to `rcu_lab.c`**: None (reproduced against unmodified `HEAD:rcu_lab.c` compiled with `cc -std=c11 -O2 -g -Wall -Wextra -pthread`).
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-7_stall_toctou.sh < /dev/null
  ```
- **Method**: Level 0 ran unmodified `rcu_lab` 20 times (0/20). Level 1 ran unmodified `rcu_lab` across three 5-trial controlled-timing batches (15/15 total) using only real wall-clock `nanosleep()` delays via `LD_PRELOAD` (never altering `clock_gettime` return values or program state) and a `gdb` thread scheduling pause at `rcu_lab.c:136`:
  - **Batch 1A (5/5 — phantom stall after `g_in_gp = 0`, `g=1` misclassified `stalled=1`)**:
    ```text
    [rcu_lab     21ms] g=1 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
    [rcu_lab     24ms]   cpu0: self-reported QS at g=1
    [rcu_lab     28ms]   cpu1: self-reported QS at g=1
    [rcu_lab    539ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
    [rcu_lab    540ms] g=1 still waiting after 519 ms (forced=0): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
    [rcu_lab    560ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
    [rcu_lab    563ms]   cpu0: self-reported QS at g=2
    [rcu_lab    574ms]   cpu1: self-reported QS at g=2
    [rcu_lab    610ms] g=2 GP end (50 ms, forced=0)
    [rcu_lab    610ms] A done: forced=0 stalled=1
    ```
  - **Batch 1B (5/5 — phantom stall during idle gap with zero delay inside `gp_round()`)**:
    ```text
    [rcu_lab     20ms] g=1 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
    [rcu_lab     23ms]   cpu0: self-reported QS at g=1
    [rcu_lab     27ms]   cpu1: self-reported QS at g=1
    [rcu_lab     70ms] g=1 GP end (50 ms, forced=0)
    [rcu_lab    538ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
    [rcu_lab    600ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
    ```
  - **Batch 1C (5/5 — cross-GP premature abort of fresh `g=2` at 4 ms and false blame on healthy CPUs)**:
    ```text
    [rcu_lab    543ms] g=1 GP end (520 ms, forced=0)
    [rcu_lab    563ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
    [rcu_lab    567ms] g=2 still waiting after 4 ms (forced=0): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
    [rcu_lab    567ms] A done: forced=0 stalled=1
    [rcu_lab    567ms] scenario B: cpu2 spins in a QS-less loop, but signals reach it
    [rcu_lab    567ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=1)
    [rcu_lab    567ms] INFO: rcu_lab detected stall on cpu0 (g=2, 4 ms into GP, in_read=0, irqs_masked=0)
    [rcu_lab    567ms] INFO: rcu_lab detected stall on cpu1 (g=2, 4 ms into GP, in_read=0, irqs_masked=0)
    ```
- **Expected behavior**: Scenario A finishes with `A done: forced=0 stalled=0`, zero stall reports when `g_in_gp == 0` or when all CPUs have already reported QS, and fresh `g=2` is never aborted before its 500 ms deadline.
- **Negative control**: Applying the sequence-tagged `g_stall_state` fix below to a temporary copy and running the exact same Batches 1A, 1B, and 1C produced `0/5`, `0/5`, and `0/5` spurious triggers while still detecting the legitimate Scenario C stall `5/5` times.

### Suggested fix

Replace the separate `g_in_gp` and untagged `g_stall_claimed` flags with a single GP-sequence-tagged atomic state `atomic_long g_stall_state` (`0` = no active GP, `+target` = GP `target` active and unclaimed, `-target` = GP `target` stall claimed):

1. In `gp_round()` (`rcu_lab.c:206-209`): store `g_gp_start` and `g_stall_deadline` before publishing `atomic_store_explicit(&g_stall_state, target, memory_order_release)`.
2. In `gp_round()`'s wait loop (`rcu_lab.c:219`): check `atomic_load_explicit(&g_stall_state, memory_order_acquire) == -target`.
3. On exiting the wait loop (`rcu_lab.c:253-255`): atomically close the GP with `long expected = target; int stalled = !atomic_compare_exchange_strong(&g_stall_state, &expected, 0); if (stalled) atomic_store_explicit(&g_stall_state, 0, memory_order_release);`.
4. In `maybe_check_stall()` (`rcu_lab.c:131-141`): load `long target = atomic_load_explicit(&g_stall_state, memory_order_acquire); if (target <= 0) return;`, capture `deadline` and `gps`, check `if (now_ms() < deadline) return;`, and claim only that exact active GP via `long expected = target; if (!atomic_compare_exchange_strong(&g_stall_state, &expected, -target)) return;`, then report using the captured `target` and `gps`.

**Tested**: Yes — validated in the negative-control section of `repro/test_bugMC-7_stall_toctou.sh` (`0/5` spurious triggers across all 3 timing modes; `5/5` legitimate Scenario C stall detection).

## Bug 6: Cleanly completed grace period misclassified as stalled on post-loop g_stall_claimed re-read

**Conditions** · Required external sleep delays to place a stall claim right after loop exit

**Location**: `rcu_lab.c:218-219`, `rcu_lab.c:253-256`

### Impact

When a grace period completes cleanly because every registered CPU has already reported its quiescent state (`!pending`), `gp_round()` can still misclassify that grace period as stalled:

- `gp_round()` (`rcu_lab.c:259-262`) logs `"g=%ld still waiting after %ld ms ..."` instead of `"g=%ld GP end (%ld ms, forced=%d)"`.
- `gp_round()` increments `*out_stalled` (`rcu_lab.c:266`) and returns `1` instead of `0` (`rcu_lab.c:267`).
- The caller `main()` (`rcu_lab.c:300-302`, `308-309`) permanently records and prints a false stall count (for example, `A done: forced=0 stalled=1` in Scenario A where all CPUs self-reported QS with `forced=0` and zero CPUs were actually stalled).

The wrong classification does not recover: no downstream mechanism inspects or corrects `*out_stalled`, `gp_round()`'s return value, or the emitted status log.

### Trigger scenario

Starting from the unmodified `rcu_lab` binary (Scenario A: two `NORMAL` readers `cpu0` and `cpu1`, `stall_ms = 500`):

| Step | Thread | Event |
|---|---|---|
| 1 | `main` (`gp_round`) | Starts GP `g=1` (`gp_seq = 1`, `force_target = 1`, `g_stall_deadline = t0 + 500`, `g_stall_claimed = 0`, `g_in_gp = 1`; `rcu_lab.c:198-209`). |
| 2 | `cpu0`, `cpu1` (`rcu_read_unlock`) | Both readers exit their read-side critical section and self-report quiescent states (`cpus[0].qs_seq = 1`, `cpus[1].qs_seq = 1`; `rcu_lab.c:162-167`). |
| 3 | `cpu0` (`maybe_check_stall`) | Enters `maybe_check_stall(0)` while `g_in_gp == 1` and passes `if (!atomic_load(&g_in_gp)) return;` (`rcu_lab.c:132`). |
| 4 | `main` (`gp_round`) | Enters the wait loop, observes `cpus[0].qs_seq >= 1` and `cpus[1].qs_seq >= 1` (`pending == 0`), and exits cleanly via `if (!pending) break;` (`rcu_lab.c:215-218`). |
| 5 | `main` (`gp_round`) | Executes `atomic_store(&g_in_gp, 0)` (`rcu_lab.c:253`) and enters `now_ms()` (`rcu_lab.c:254`) before reaching `atomic_load(&g_stall_claimed)` (`rcu_lab.c:255`). |
| 6 | `cpu0` (`maybe_check_stall`) | Monotonic time reaches `g_stall_deadline`; `cpu0` passes `now_ms() < atomic_load(&g_stall_deadline)` (`rcu_lab.c:133`) and wins `atomic_compare_exchange_strong(&g_stall_claimed, &expected, 1)` (`rcu_lab.c:136`), setting `g_stall_claimed = 1` (and printing zero stalled CPUs because all CPUs already have `qs_seq >= 1`). |
| 7 | `main` (`gp_round`) | Resumes at `rcu_lab.c:255`, re-reads `atomic_load(&g_stall_claimed)` (`1`), logs `"g=1 still waiting after ... (forced=0)"`, increments `*out_stalled`, and returns `1`. |

### Root cause

In `gp_round()` (`rcu_lab.c:213-220`), the wait loop has two distinct termination branches:

```c
int pending = 0;
for (int i = 0; i < nr_cpus; i++)
    if (atomic_load(&cpus[i].qs_seq) < target) pending++;
if (!pending) break;
if (atomic_load(&g_stall_claimed)) break;
```

Neither branch records which condition ended the loop. After exiting the loop, `gp_round()` clears `g_in_gp = 0` (`rcu_lab.c:253`), computes `dt = now_ms() - t0` (`rcu_lab.c:254`), and then re-reads `g_stall_claimed` (`rcu_lab.c:255`):

```c
atomic_store(&g_in_gp, 0);
long dt = now_ms() - t0;
int stalled = atomic_load(&g_stall_claimed) ? 1 : 0;
```

Because `maybe_check_stall()` (`rcu_lab.c:132-136`) only checks `g_in_gp` once at entry (`rcu_lab.c:132`) and has no synchronization with `gp_round()`, a peer reader that passed `rcu_lab.c:132` while `g_in_gp == 1` is not stopped by `atomic_store(&g_in_gp, 0)` at `rcu_lab.c:253`. Once `now_ms() >= g_stall_deadline`, that reader wins the CAS on `g_stall_claimed` at `rcu_lab.c:136` inside the `(rcu_lab.c:218, rcu_lab.c:255)` window, causing `gp_round()` to misclassify a `!pending`-completed grace period as stalled.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/10 |
| Controlled timing | 5/5 |

- **Test path**: `repro/test_bugMC-8_completed_gp_misclassified_stalled.sh`
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-8_completed_gp_misclassified_stalled.sh < /dev/null
  ```
- **Method & source modifications**: Zero modifications to `rcu_lab.c`. The harness extracts uninstrumented `HEAD:rcu_lab.c` (`e34f7f4289ea500c3e1733e27dd148d75c38da3e`), builds `rcu_lab` with `cc -std=c11 -O2 -Wall -Wextra -pthread`, runs 10 unmodified black-box trials (Level 0), and then runs 5 trials of the unmodified binary under an `LD_PRELOAD` timing-only interposer (`timing_hook.so`) that inserts only `nanosleep` scheduling delays around real `clock_gettime(CLOCK_MONOTONIC, ...)` calls (no fake timestamps, no state injection, no logic changes).

**Decisive verbatim output (Level 1, Trial 1 on unmodified `rcu_lab`)**:

```text
[rcu_lab      0ms] scenario A: two ordinary CPUs that report on their own
[rcu_lab     23ms]   cpu0: self-reported QS at g=1
[rcu_lab     27ms]   cpu1: self-reported QS at g=1
[rcu_lab     29ms] g=1 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab    541ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
[rcu_lab    567ms] g=1 still waiting after 547 ms (forced=0): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
[rcu_lab    587ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab    593ms]   cpu0: self-reported QS at g=2
[rcu_lab    595ms]   cpu1: self-reported QS at g=2
[rcu_lab    638ms] g=2 GP end (51 ms, forced=0)
[rcu_lab    638ms] A done: forced=0 stalled=1
```

**Observed vs. expected**:
- **Observed**: Both `cpu0` and `cpu1` self-reported QS at `g=1`, `forced=0`, and zero `INFO: rcu_lab detected stall on ...` lines were emitted for `g=1`, yet `gp_round()` logged `g=1 still waiting after 547 ms (forced=0)` and `main()` printed `A done: forced=0 stalled=1` (5/5 trials).
- **Expected**: Because `gp_round()` exited the wait loop on `!pending`, it must log `g=1 GP end (..., forced=0)` and return `0`, yielding `A done: forced=0 stalled=0` (`README.md:87, 104`).

**Negative control (tested fix)**: Running a locally patched copy of `HEAD:rcu_lab.c` with the suggested fix under the exact same Level 1 `LD_PRELOAD` timing hook produced `0/5` misclassifications (`g=1 GP end (546 ms, forced=0)` and `A done: forced=0 stalled=0` even though `cpu0`'s late tick still claimed `g_stall_claimed`), while preserving `5/5` true stall detections in Scenario C (`C done: forced=25 stalled=1`).

### Suggested fix

Record the loop-exit reason in a local `int stalled = 0;` variable inside `gp_round()` (`rcu_lab.c:213-220`) instead of re-reading `g_stall_claimed` after clearing `g_in_gp` (`rcu_lab.c:255`):

```c
    int stalled = 0;
    for (;;) {
        /* qsmask: any CPU that has not yet reported for this GP? */
        int pending = 0;
        for (int i = 0; i < nr_cpus; i++)
            if (atomic_load(&cpus[i].qs_seq) < target) pending++;
        if (!pending) break;
        if (atomic_load(&g_stall_claimed)) {
            stalled = 1;
            break;
        }
        ...
    }

    atomic_store(&g_in_gp, 0);
    long dt = now_ms() - t0;
```

- **Tested**: Yes — verified in the negative control within `repro/test_bugMC-8_completed_gp_misclassified_stalled.sh` (`0/5` false stall classifications on Scenario A, `5/5` true stalls preserved on Scenario C).

## Bug 7: Cross-GP torn metadata in maybe_check_stall after gp_round exits on g_stall_claimed

**Conditions** · Required debugger thread pausing so an earlier grace period stalls before the next starts

**Location**: rcu_lab.c:136-152, rcu_lab.c:199, rcu_lab.c:206, rcu_lab.c:219

### Impact

When a grace period stalls and a subsequent grace period starts before the winning stall-reporting thread finishes printing, `maybe_check_stall()` emits permanently corrupted stall diagnostics to `stdout`. The output pairs the next grace period's sequence number (e.g., `g=3`) with the prior grace period's start timestamp (`516 ms into GP`) before the next grace period has even started waiting, falsely sets `self_detected=1` on the healthy reporting CPU, and falsely accuses healthy CPUs—and even newly spawned CPUs that did not exist during the stalled grace period—of stalling in a grace period that completes normally (`stalled=0`). Once printed via `logmsg()`, nothing retracts or corrects the false stall report.

### Trigger scenario

Unmodified `rcu_lab` (commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`, built with `Makefile` flags `-std=c11 -O2 -Wall -Wextra -pthread`) running its default Scenarios A → B → C sequence in `main()`:

1. Scenario A starts `cpu0` and `cpu1` (`NORMAL`), completes GP 1 (`g=1`), and enters GP 2 (`g=2`, `g_gp_start = t0_2`, `g_stall_deadline = t0_2 + 500 ms`).
2. `cpu0` self-reports a quiescent state for GP 2 (`cpus[0].qs_seq = 2`), while `cpu1` is delayed inside `rcu_read_lock(1)` (`in_read == 1`, `rcu_lab.c:184`) for `>= 500 ms` so `SIGRTMIN` cannot force a quiescent state on `cpu1`.
3. At `>= t0_2 + 500 ms`, `cpu0`'s tick enters `maybe_check_stall(0)` and wins `atomic_compare_exchange_strong(&g_stall_claimed, 0 -> 1)` at `rcu_lab.c:136`, then is preempted before reading `force_target` at `rcu_lab.c:139`.
4. The main thread in `gp_round()` observes `atomic_load(&g_stall_claimed) == 1` at `rcu_lab.c:219`, immediately breaks out of the wait loop, clears `g_in_gp = 0`, logs `g=2 still waiting`, and returns `1` (`stalled`).
5. `main()` ignores `gp_round()`'s return value, logs `A done`, spawns `cpu2` (`BUSY_UNMASKED`), updates `nr_cpus = 3`, and immediately enters `gp_round()` for GP 3 (`g=3`).
6. GP 3 increments `gp_seq` to `3` (`rcu_lab.c:198`) and stores `force_target = 3` (`rcu_lab.c:199`), before overwriting `g_gp_start` (`rcu_lab.c:206`).
7. `cpu0` resumes in `maybe_check_stall(0)`: line `139` loads `target = 3` (GP 3), line `140` loads `gps = t0_2` (GP 2), line `141` computes `self = (cpus[0].qs_seq < 3) = (2 < 3) = 1`, and lines `143–152` print a torn report blaming `cpu0`, `cpu1`, and `cpu2` for stalling `> 500 ms` in `g=3`.
8. GP 3 then logs `g=3 GP start` and completes cleanly in `~70 ms` (`B done: forced=1 stalled=0`).

### Root cause

In `rcu_lab.c`, `maybe_check_stall()` publishes `g_stall_claimed = 1` via CAS at `rcu_lab.c:136` *before* loading `force_target` (`rcu_lab.c:139`), `g_gp_start` (`rcu_lab.c:140`), `cpus[ticker_idx].qs_seq` (`rcu_lab.c:141`), and scanning `cpus[0..nr_cpus-1].qs_seq` (`rcu_lab.c:146-152`). Meanwhile, `gp_round()` breaks out of its wait loop immediately upon seeing `atomic_load(&g_stall_claimed) != 0` (`rcu_lab.c:219`) and returns without any completion handshake waiting for the winning ticker to finish reading metadata and emitting the report. Because `main()` immediately advances into the next `gp_round()` (`rcu_lab.c:300,308,315`), the next round overwrites `force_target` (`rcu_lab.c:199`) and `g_gp_start` (`rcu_lab.c:206`) concurrently with the still-running reporter from the prior GP. The single-bit `g_stall_claimed` flag only arbitrates exclusivity among competing tickers; it provides no lifetime protection for GP metadata against `gp_round()` exit and reuse.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | 5/5 |

- **Test path**: `repro/test_bugMC-9_stall_report_torn.sh`
- **Source modification**: None (compiled directly from uninstrumented `HEAD:rcu_lab.c`, commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`; Level 0 uses exact `Makefile` flags `-std=c11 -O2 -Wall -Wextra -pthread`, Level 1 adds `-g` only for GDB non-stop thread pause/resume scheduling with zero writes to variables, registers, or memory).
- **Exact command**:
```bash
timeout -k 10s 120s repro/test_bugMC-9_stall_report_torn.sh < /dev/null
```
- **Decisive verbatim output (Level 1, Trial 1)**:
```text
[rcu_lab    115ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab    120ms]   cpu0: self-reported QS at g=2
[rcu_lab    165ms]   cpu1: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    368ms]   cpu1: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    569ms]   cpu1: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    629ms] g=2 still waiting after 514 ms (forced=24): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
[rcu_lab    629ms] A done: forced=24 stalled=1
[rcu_lab    629ms] scenario B: cpu2 spins in a QS-less loop, but signals reach it
[rcu_lab    631ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=1)
[rcu_lab    631ms] INFO: rcu_lab detected stall on cpu0 (g=3, 516 ms into GP, in_read=0, irqs_masked=0)
[rcu_lab    631ms] INFO: rcu_lab detected stall on cpu1 (g=3, 516 ms into GP, in_read=1, irqs_masked=0)
[rcu_lab    631ms] INFO: rcu_lab detected stall on cpu2 (g=3, 516 ms into GP, in_read=0, irqs_masked=0)
[rcu_lab    632ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
[rcu_lab    634ms]   cpu0: self-reported QS at g=3
[rcu_lab    636ms]   cpu1: self-reported QS at g=3
[rcu_lab    682ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    702ms] g=3 GP end (70 ms, forced=1)
[rcu_lab    702ms] B done: forced=1 stalled=0
```
- **Observed vs. expected**:
  - **Observed**: Although `cpu0` already reported QS for `g=2` at `120ms` and only `cpu1` stalled `g=2`, `cpu0` prints `self_detected=1` and three `INFO: rcu_lab detected stall` lines for `g=3` with `516 ms into GP` (`631 - 115`, GP 2's elapsed time) *before* `g=3 GP start` is logged, falsely accusing healthy `cpu0` and brand-new `cpu2`, while `g=3` completes cleanly in `70 ms` (`stalled=0`).
  - **Expected**: `cpu0` should report `self_detected=0` and blame only `cpu1` for `g=2` (`INFO: rcu_lab detected stall on cpu1 (g=2, ... ms into GP, in_read=1, irqs_masked=0)`), and `g=3` should not receive any stall report.
- **Control run**: Tested a temporary patched copy of `HEAD:rcu_lab.c` implementing the suggested fix below via `confirmation/MC-9/control_fix_test.sh` (holding `cpu1` in GP 2 CS and pausing `cpu0` for 100 ms right after `CAS(&g_stall_claimed, 0 -> 1)`): `torn=0/5`, `accurate_g2_report=5/5` (`CONTROL_GP3_ENTERED_EARLY=False`, `self_detected=0`, only `cpu1` blamed for `g=2` at `608 ms into GP`).

### Suggested fix

Turn `g_stall_claimed` into a 4-state handshake (`0` = open, `1` = report in progress, `2` = report complete, `3` = GP closed without stall) so `gp_round()` cannot return or advance GP metadata while a winning ticker is still reporting:

1. At the end of `maybe_check_stall()` (after the reporting loop at `rcu_lab.c:152`), publish completion with `atomic_store(&g_stall_claimed, 2);`.
2. In `gp_round()` immediately after `atomic_store(&g_in_gp, 0);` (`rcu_lab.c:253`), close the stall-claim gate and wait for any active reporter before returning:
```c
    atomic_store(&g_in_gp, 0);
    int expected_claim = 0;
    if (!atomic_compare_exchange_strong(&g_stall_claimed, &expected_claim, 3)) {
        while (atomic_load(&g_stall_claimed) == 1) usleep(1000);
    }
    long dt = now_ms() - t0;
    int stalled = atomic_load(&g_stall_claimed) == 2 ? 1 : 0;
```

**Tested**: Yes — validated via `confirmation/MC-9/control_fix_test.sh` (`torn=0/5`, `accurate_g2_report=5/5`; full log in `confirmation/MC-9/control_run.log`).

## Bug 8: In-flight stall report truncated by pthread_cancel at logmsg/printf during teardown

**Conditions** · Required timing delays before printing; pipe buffering normally avoids cancellation unless the buffer flushes

**Location**: `rcu_lab.c` (`HEAD`: `rcu_lab.c:95, 136, 143-152, 219, 315, 320-322`)

### Impact

During Scenario C (`cpu3` spinning with `SIGRTMIN` masked), a healthy reader thread (`cpu0` or `cpu1`) that wins stall reporting can be cancelled mid-report inside `logmsg()` -> `printf()` by `main()`'s teardown loop. The caller/user reading `rcu_lab`'s stdout observes `C done: forced=... stalled=1 (this is what 'INFO: rcu detected stalls' means)` and exit code `0`, while the diagnostic stall line `INFO: rcu_lab detected stall on cpu3 (...)` is permanently missing (on a default line-buffered TTY/PTY, only the claim header flushes out of order at process exit; on unbuffered stdout, both the claim header and the `INFO:` line are lost). On glibc 2.17, `vfprintf` unlocks `stdout` via its cancellation cleanup handler so teardown does not deadlock, but the truncated diagnostic output is never retried or recovered.

### Trigger scenario

Preconditions: standard unmodified `rcu_lab` running on a TTY/PTY (line-buffered `stdout`, the documented interactive invocation `./rcu_lab`) or unbuffered `stdout`, with default POSIX deferred cancellation enabled (`PTHREAD_CANCEL_ENABLE` / `PTHREAD_CANCEL_DEFERRED`).

1. `main()` runs Scenario C (`rcu_lab.c:311-315`) with `cpu0`, `cpu1` (`NORMAL`), `cpu2` (`BUSY_UNMASKED`), and `cpu3` (`BUSY_BLOCKED`), starting GP `g=4` with `stall_ms = 500`.
2. After `now_ms() >= g_stall_deadline` (`rcu_lab.c:133`), `cpu0` (or `cpu1`) executes `atomic_compare_exchange_strong(&g_stall_claimed, &expected, 1)` (`rcu_lab.c:136`) and wins report ownership.
3. Before `cpu0` completes its `logmsg()` calls (`rcu_lab.c:143-152`), `cpu0` is preempted/delayed (e.g., before calling `printf()` on the first `logmsg()`).
4. `gp_round()` wakes from `usleep(20000)` (`rcu_lab.c:226`), observes `atomic_load(&g_stall_claimed) != 0` (`rcu_lab.c:219`), breaks immediately without waiting for `maybe_check_stall()` to finish, sets `g_in_gp = 0` (`rcu_lab.c:253`), logs `"g=4 still waiting..."` (`rcu_lab.c:259`), and returns `stalled = 1` to `main()` (`rcu_lab.c:315`).
5. `main()` logs `"C done: ... stalled=1"` (`rcu_lab.c:316-318`), sets `g_stop = 1` (`rcu_lab.c:320`), and calls `pthread_cancel(cpus[i].tid)` on all reader threads (`rcu_lab.c:321`) followed by `pthread_join()` (`rcu_lab.c:322`).
6. `cpu0` resumes and enters `printf()` inside `logmsg()` (`rcu_lab.c:95`), hitting the POSIX deferred cancellation point (`write()` on line-buffered/unbuffered `stdout`), and is terminated (`PTHREAD_CANCELED`) before reaching the stalled-CPU loop (`rcu_lab.c:146-152`).

### Root cause

`g_stall_claimed` is overloaded as both the mutual-exclusion claim flag and the completion signal, and teardown uses asynchronous-to-progress thread cancellation:

- In `maybe_check_stall()` (`rcu_lab.c:136`), the winning reader publishes `g_stall_claimed = 1` *before* loading `force_target`/`g_gp_start` (`rcu_lab.c:139-140`) and *before* emitting the claim header (`rcu_lab.c:143-145`) and the per-CPU `INFO: rcu_lab detected stall` loop (`rcu_lab.c:146-152`).
- In `gp_round()` (`rcu_lab.c:219`), `if (atomic_load(&g_stall_claimed)) break;` exits the GP loop immediately upon seeing the claim, with no completion handshake confirming that `maybe_check_stall()` has finished printing.
- In `main()` (`rcu_lab.c:320-322`), teardown immediately issues `pthread_cancel(cpus[i].tid)` against all reader threads, including `NORMAL` threads that already poll `g_stop`.
- `maybe_check_stall()` never disables cancellation (`pthread_setcancelstate`), and `logmsg()` (`rcu_lab.c:95`) calls `printf()`, which is a POSIX deferred cancellation point. On a line-buffered PTY in glibc 2.17, `vfprintf` copies the first line into `stdout`'s user-space buffer and then invokes `_IO_new_file_write` -> `write()` on `\n`, cancelling the reporting thread before `printf()` returns; `exit(0)` later flushes only that buffered claim header (after `C done:`), while the `for` loop at `rcu_lab.c:146-152` never executes and `INFO: rcu_lab detected stall on cpu3` is permanently lost. On unbuffered `stdout`, `write()` cancels before any bytes are buffered, losing both lines.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/20 |
| Controlled timing | 10/10 |

- **Test script**: `repro/test_bugMC-10_stall_report_cancel_truncation.sh`
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-10_stall_report_cancel_truncation.sh < /dev/null
  ```
- **Method & source modifications**: None to `rcu_lab.c` (builds unmodified `HEAD:rcu_lab.c` into a temporary directory). Level 1 uses an `LD_PRELOAD` `vsnprintf` wrapper that inserts a 40 ms `clock_gettime(CLOCK_MONOTONIC)` busy-wait (not a POSIX cancellation point) when formatting the `"claims the report"` line, widening the scheduling window right before `logmsg()` calls real `printf()` at `rcu_lab.c:95` on a standard line-buffered PTY. An additional 3-trial unbuffered variant (`stdbuf -o0`) reproduced complete two-line loss in `3/3` trials.
- **Decisive verbatim output (Level 1, PTY default line-buffered)**:
  ```text
  [Level 0 - Public API, PTY] truncated=0/20
  [Level 1 - Controlled timing, PTY (default line-buffered)] truncated=10/10
  [Level 1 - Controlled timing, PTY + stdbuf -o0 (unbuffered)] total_loss=3/3
  [Control - 0ms delay, PTY] truncated=0/5

  === Verbatim Level 1 (PTY, line-buffered) Scenario C output ===
  [rcu_lab    211ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
  [rcu_lab    211ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
  [rcu_lab    214ms]   cpu1: self-reported QS at g=4
  [rcu_lab    216ms]   cpu0: self-reported QS at g=4
  [rcu_lab    262ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    462ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    663ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    723ms] g=4 still waiting after 512 ms (forced=25): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    723ms] C done: forced=25 stalled=1 (this is what 'INFO: rcu detected stalls' means)
  [rcu_lab    753ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
  === Verbatim Level 1 pthread_join outcomes (stderr) ===
  [obs] pthread_join tid=140199256405760 -> PTHREAD_CANCELED
  [obs] pthread_join tid=140199248013056 -> PTHREAD_CANCELED
  [obs] pthread_join tid=140199239620352 -> NORMAL_EXIT
  [obs] pthread_join tid=140199231227648 -> NORMAL_EXIT
  ```
- **Decisive verbatim output (Level 1, PTY + `stdbuf -o0` unbuffered)**:
  ```text
  [rcu_lab    725ms] g=4 still waiting after 513 ms (forced=25): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    725ms] C done: forced=25 stalled=1 (this is what 'INFO: rcu detected stalls' means)
  ```
  Both the claim line and `INFO: rcu_lab detected stall on cpu3` are absent despite `stalled=1`.
- **Expected vs. observed**: Per `README.md:89-90` and `README.md:119-126`, Scenario C should print `tick on cpu0: ... claims the report (self_detected=0)` followed by `INFO: rcu_lab detected stall on cpu3 (...)` before `g=4 still waiting...` and `C done: ... stalled=1`. In the triggered run, `cpu0` is cancelled (`PTHREAD_CANCELED`) inside `printf()`, `INFO: rcu_lab detected stall on cpu3` is never printed, and `claims the report` only flushes after `C done:` at process exit.
- **Negative control (same `LD_PRELOAD` with `MC10_DELAY_MS=0`, PTY)**: `0/5` truncated — all 5 trials printed both lines in the expected order before `g=4 still waiting...` and `C done:`:
  ```text
  [rcu_lab    714ms]   tick on cpu1: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
  [rcu_lab    714ms] INFO: rcu_lab detected stall on cpu3 (g=4, 503 ms into GP, in_read=0, irqs_masked=1)
  [rcu_lab    723ms] g=4 still waiting after 512 ms (forced=25): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    723ms] C done: forced=25 stalled=1 (this is what 'INFO: rcu detected stalls' means)
  ```

### Suggested fix

Separate stall-report ownership from stall-report completion and protect the report section from cancellation:

1. Add `static atomic_int g_stall_reported;` (reset to `0` next to `g_stall_claimed = 0` at `rcu_lab.c:208`).
2. In `maybe_check_stall()` (`rcu_lab.c:136-152`), disable cancellation via `pthread_setcancelstate(PTHREAD_CANCEL_DISABLE, &old_cancel)` immediately after winning `g_stall_claimed`, emit the header and per-CPU `logmsg()` loop, then set `atomic_store(&g_stall_reported, 1)` and restore `old_cancel`.
3. In `gp_round()` (`rcu_lab.c:219`), wait on `if (atomic_load(&g_stall_reported)) break;` instead of breaking on `g_stall_claimed`. (Optionally, avoid calling `pthread_cancel()` at `rcu_lab.c:321` altogether since all threads already exit cleanly on `g_stop = 1`.)

**Tested**: Verified on an isolated temporary copy of `HEAD:rcu_lab.c` under the exact same 40 ms Level 1 PTY timing hook: `5/5` trials emitted both `tick on cpu0 ... claims the report` and `INFO: rcu_lab detected stall on cpu3` completely and in order before `g=4 still waiting...` and `C done:`.

## Bug 9: BUSY_BLOCKED CPU receives SIGRTMIN before pthread_sigmask completes, defeating stall detection

**Conditions** · Required delaying reader startup past the initial forced-quiescent-state interval before signal masking completes

**Location**: rcu_lab.c:174-179, rcu_lab.c:282, rcu_lab.c:312-315

### Impact

When a newly spawned `BUSY_BLOCKED` ("IRQs masked") reader thread is delayed by OS scheduling before executing `pthread_sigmask(SIG_BLOCK, &set, NULL)`, `gp_round()` delivers `SIGRTMIN` to it and forces a quiescent state (`cpus[3].qs_seq` advances to the current grace-period target and `cpus[3].forced_qs` increments). As a result:

- `gp_round()` (`rcu_lab.c:215-218`, `255-267`) observes `pending == 0`, terminates the grace period early (~70 ms instead of waiting for `stall_ms = 500 ms`), clears `g_in_gp = 0`, and returns `stalled = 0` to `main()`.
- `main()` (`rcu_lab.c:315-318`) reports `C done: forced=2 stalled=0` for Scenario C, and `maybe_check_stall()` (`rcu_lab.c:131-153`) never detects or logs `INFO: rcu_lab detected stall on cpu3`.
- The failure is permanent for that grace period and Scenario C run; no downstream mechanism corrects the prematurely completed grace period or emits the missed stall report.

### Trigger scenario

Preconditions: standard build (`cc -std=c11 -O2 -Wall -Wextra -pthread -o rcu_lab rcu_lab.c` at commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`) with default `first_fqs_ms = 50` and `stall_ms = 500`.

1. `main()` installs `sigrcu_handler` for `SIGRTMIN` (`rcu_lab.c:286-291`) with `SIGRTMIN` unblocked in `main()`'s thread signal mask, then completes Scenarios A and B (`cpu0`, `cpu1` running `NORMAL`; `cpu2` spinning in `BUSY_UNMASKED`).
2. Entering Scenario C, `main()` calls `start_cpu(3, "cpu3", BUSY_BLOCKED)` (`rcu_lab.c:312`), which calls `pthread_create(&c->tid, NULL, reader_thread, &args[3])` (`rcu_lab.c:282`). Per POSIX, `cpu3` inherits `main()`'s unblocked `SIGRTMIN` signal mask.
3. Without waiting for `cpu3` to initialize its signal mask, `main()` immediately sets `nr_cpus = 4` (`rcu_lab.c:313`) and calls `gp_round(&forced, &stalled)` (`rcu_lab.c:315`), starting `g=4`.
4. Scheduling delays `cpu3` past `first_fqs_ms` (50 ms) before `reader_thread()` executes `pthread_sigmask(SIG_BLOCK, &set, NULL)` (`rcu_lab.c:178`).
5. `gp_round()` wakes from `usleep(first_fqs_ms * 1000)` (`rcu_lab.c:226`) and calls `pthread_sigqueue(cpus[3].tid, SIGRTMIN, sv)` (`rcu_lab.c:245`).
6. Because `SIGRTMIN` is still unblocked on `cpu3`, the kernel delivers `SIGRTMIN` to `cpu3` and runs `sigrcu_handler()` (`rcu_lab.c:99-119`), which sees `in_read == 0` and `force_target (4) > qs_seq (0)`, stores `cpus[3].qs_seq = 4`, increments `cpus[3].forced_qs`, and sets `handler_reported[3] = 1`.
7. On the next wait-loop iteration (`rcu_lab.c:215-218`), `gp_round()` sees `pending == 0`, clears `g_in_gp = 0`, and returns `stalled = 0`.

### Root cause

In `rcu_lab.c:282`, `start_cpu()` creates the `BUSY_BLOCKED` thread via `pthread_create()` while `SIGRTMIN` is unblocked in the parent (`main()`), and returns immediately without synchronizing with `reader_thread()`. `main()` then increments `nr_cpus` (`rcu_lab.c:313`) and enters `gp_round()` (`rcu_lab.c:315`) before `reader_thread()` has executed `pthread_sigmask(SIG_BLOCK, &set, NULL)` (`rcu_lab.c:174-179`).

`gp_round()` relies solely on the `first_fqs_ms` (`50 ms`) wall-clock sleep (`rcu_lab.c:226`) before calling `pthread_sigqueue(..., SIGRTMIN, ...)` (`rcu_lab.c:245`), and `sigrcu_handler()` (`rcu_lab.c:110-118`) relies entirely on `SIGRTMIN` being masked in the thread's signal mask rather than checking `c->mode`. Whenever `cpu3` has not completed `pthread_sigmask()` before `gp_round()` sends `SIGRTMIN`, the signal is delivered and forcibly advances `cpus[3].qs_seq`, defeating the "IRQs masked" stall guarantee.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/10 |
| Controlled timing | 5/5 |

- **Test path**: `repro/test_bugMC-11_busy_blocked_sigmask_race.sh`
- **Command**:
  ```bash
  timeout -k 10s 120s repro/test_bugMC-11_busy_blocked_sigmask_race.sh < /dev/null
  ```
- **Method & source modifications**: None to `rcu_lab.c`. The script compiles clean `HEAD:rcu_lab.c` (`e34f7f4289ea500c3e1733e27dd148d75c38da3e`) with `cc -std=c11 -O2 -Wall -Wextra -pthread`. For Level 1 (`Controlled timing`), it runs the unmodified `rcu_lab` binary under a tiny `LD_PRELOAD` timing interposer (`libdelay_sigmask.so`) that only inserts a 120 ms `nanosleep` immediately before forwarding `pthread_sigmask(SIG_BLOCK, set, NULL)` (when `SIGRTMIN` is in `set`) to the real `pthread_sigmask`, widening the scheduling window between `pthread_create()` and `pthread_sigmask()`.
- **Decisive verbatim output (Level 1, trial 1 — bug triggered)**:
  ```text
  [rcu_lab    211ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
  [rcu_lab    211ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
  [rcu_lab    214ms]   cpu1: self-reported QS at g=4
  [rcu_lab    216ms]   cpu0: self-reported QS at g=4
  [rcu_lab    261ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    281ms] g=4 GP end (70 ms, forced=2)
  [rcu_lab    281ms] C done: forced=2 stalled=0 (this is what 'INFO: rcu detected stalls' means)
  ```
- **Expected behavior (Level 0, trial 1 — no delay)**:
  ```text
  [rcu_lab    211ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
  [rcu_lab    211ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
  [rcu_lab    214ms]   cpu1: self-reported QS at g=4
  [rcu_lab    216ms]   cpu0: self-reported QS at g=4
  [rcu_lab    261ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    462ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    662ms]   cpu3: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    711ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
  [rcu_lab    711ms] INFO: rcu_lab detected stall on cpu3 (g=4, 500 ms into GP, in_read=0, irqs_masked=1)
  [rcu_lab    723ms] g=4 still waiting after 512 ms (forced=25): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    723ms] C done: forced=25 stalled=1 (this is what 'INFO: rcu detected stalls' means)
  ```
- **Controls (separate from measured batches above)**:
  - Zero-delay control (`LD_PRELOAD=libdelay_sigmask.so` with `RCU_LAB_SIGMASK_DELAY_MS=0`): `0/3` triggered (`C done: forced=25 stalled=1` and `INFO: rcu_lab detected stall on cpu3` in all 3 trials), confirming the interposer itself causes no behavioral change without a delay.
  - Fix verification control (masking `SIGRTMIN` around `pthread_create()` in `start_cpu()`, tested under the exact same `DELAY_MS=120` interposer): `0/3` triggered (`C done: forced=25 stalled=1` and `INFO: rcu_lab detected stall on cpu3` in all 3 trials).

### Suggested fix

Block `SIGRTMIN` in `start_cpu()` (`rcu_lab.c:282`) immediately before `pthread_create()` when `mode == BUSY_BLOCKED`, and restore the caller's original signal mask immediately afterward so the new thread inherits `SIGRTMIN` blocked from birth (closing the race window completely even before the first instruction of `reader_thread()`):

```c
    if (mode == BUSY_BLOCKED) {
        sigset_t set, oldset;
        sigemptyset(&set);
        sigaddset(&set, SIGRTMIN);
        pthread_sigmask(SIG_BLOCK, &set, &oldset);
        pthread_create(&c->tid, NULL, reader_thread, &args[idx]);
        pthread_sigmask(SIG_SETMASK, &oldset, NULL);
    } else {
        pthread_create(&c->tid, NULL, reader_thread, &args[idx]);
    }
```

This fix was tested in the reproduction script under the same `DELAY_MS=120` timing hook and prevented the race in 3/3 trials (`C done: forced=25 stalled=1` and `INFO: rcu_lab detected stall on cpu3`).

## Bug 10: C11 cross-thread data race UB on non-atomic volatile sig_atomic_t handler_reported\[\]

**Conditions** · Deterministically fails ThreadSanitizer builds; plain optimized builds did not show observable misbehavior

**Location**: rcu_lab.c:79, rcu_lab.c:116, rcu_lab.c:200, rcu_lab.c:231

### Impact

Every default execution of `rcu_lab` compiled as C11 with ThreadSanitizer (`cc -std=c11 -O2 -g -Wall -Wextra -pthread -fsanitize=thread`) triggers an undefined-behavior cross-thread data race on `handler_reported[]` during Scenario B's forced quiescent-state (`SIGRTMIN`) round and terminates with non-zero exit code `66` (10/10 runs), accompanied by a cascading `signal handler spoils errno` diagnostic inside `sigrcu_handler`. The failure is permanent for the process run; no downstream mechanism recovers from it.

Under a plain non-sanitizer `-O2` build on x86-64, aligned 32-bit `volatile sig_atomic_t` loads/stores happen to be single-copy atomic at the hardware level and `volatile` inhibits register hoisting, so the C11 undefined behavior does not produce hardware word tearing on x86-64; however, the program violates C11 §5.1.2.4p25 and fails standard `-fsanitize=thread` verification builds.

### Trigger scenario

Required configuration: unmodified `rcu_lab.c` (commit `e34f7f4`), compiled with GCC 9.2.1 using `-std=c11 -O2 -g -Wall -Wextra -pthread -fsanitize=thread`, running the default `main()` entry point (Scenario B).

| Step | Thread | Action |
|---|---|---|
| 1 | `main` (`rcu_lab.c:289-291`) | Installs `sigrcu_handler` for `SIGRTMIN` and starts `cpu2` in `BUSY_UNMASKED` mode (`rcu_lab.c:305`). |
| 2 | `main` (`rcu_lab.c:198-200`) | Enters `gp_round()` for Scenario B (`g=3`), executes `atomic_store(&force_target, 3)` (`:199`), then clears `handler_reported[i] = 0` (`:200`) via non-atomic `volatile sig_atomic_t` writes. |
| 3 | `main` (`rcu_lab.c:226-245`) | After `first_fqs_ms` (50 ms), sees `cpus[2].qs_seq < 3` and `handler_reported[2] == 0` (`:231`), and sends `SIGRTMIN` to `cpu2` via `pthread_sigqueue()`. |
| 4 | `cpu2` (`rcu_lab.c:110-116`) | Enters `sigrcu_handler()`, loads `force_target == 3` (`:111`), stores `cpus[2].qs_seq = 3` (`:114`), increments `forced_qs` (`:115`), and writes `handler_reported[2] = 1` (`:116`) via a non-atomic `volatile sig_atomic_t` store without a C11 happens-before edge from `main`'s write at `:200` (or read at `:231`). |
| 5 | `cpu2` / `main` | ThreadSanitizer reports a C11 data race on `handler_reported[2]` (`rcu_lab.c:116` vs `rcu_lab.c:200`) and exits with code `66`. |

### Root cause

`handler_reported[MAX_TASKS]` is declared at `rcu_lab.c:83` (`rcu_lab.c:79` in `HEAD` `e34f7f4`) as:

```c
static volatile sig_atomic_t handler_reported[MAX_TASKS];
```

Unlike all other cross-thread shared variables in `rcu_lab.c` (`qs_seq`, `in_read`, `self_qs`, `forced_qs`, `gp_seq`, `force_target`, `g_stop`, `g_in_gp`, `g_gp_start`, `g_stall_deadline`, `g_stall_claimed`), which use C11 `<stdatomic.h>` types (`atomic_int` / `atomic_long`), `handler_reported[]` is non-atomic. Under C11 §7.14.1.1p5, `volatile sig_atomic_t` only grants async-signal safety within a *single* thread of execution; it does **not** make cross-thread accesses atomic. Under C11 §5.1.2.4p25, two conflicting accesses from different threads where at least one is non-atomic and neither happens before the other constitute a data race with undefined behavior.

In `rcu_lab.c`, `sigrcu_handler()` runs on reader thread `cpus[idx].tid` and writes `handler_reported[idx] = 1` (`rcu_lab.c:116`, worktree `:146`), while `gp_round()` runs on the `main` thread and writes `handler_reported[i] = 0` (`rcu_lab.c:200`, worktree `:488`) and reads `handler_reported[i]` (`rcu_lab.c:231`, worktree `:519`). No C11 happens-before relation orders `:116` against `:200` or `:231`:
- `gp_round()` clears `handler_reported[i] = 0` (`:200`) *after* `atomic_store(&force_target, target)` (`:199`), so `sigrcu_handler()`'s `atomic_load(&force_target)` (`:111`) does not synchronize-with `:200`.
- `sigrcu_handler()` writes `handler_reported[idx] = 1` (`:116`) *after* `atomic_store(&c->qs_seq, t)` (`:114`), so `gp_round()`'s `atomic_load(&cpus[i].qs_seq)` (`:217`, `:230`) does not synchronize-with `:116` before either subsequent polls (`:231`) or the next grace period's clear (`:200`).
- `pthread_sigqueue()` (`:245`) is not a C11 atomic synchronization operation, so even if `:200` is hoisted before `:199`, `:116` still races against `:231`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 10/10 |

- **Test path**: `repro/test_bugCR-D-4_handler_reported_race.sh`
- **Method**: Level 0 (`Public API`) — zero modifications to `rcu_lab.c`, executing the unmodified `main()` binary built with GCC 9.2.1 `-std=c11 -O2 -g -Wall -Wextra -pthread -fsanitize=thread`.
- **Exact command**:
  ```bash
  timeout -k 10s 180s repro/test_bugCR-D-4_handler_reported_race.sh < /dev/null 2>&1 | tee confirmation/CR-D-4/repro.log
  ```
- **Decisive verbatim output (unmodified `HEAD:rcu_lab.c`, trial 1 of 10; 10/10 triggered with exit code `66`)**:
  ```text
  UNMODIFIED_HEAD_TSAN: 10/10 triggered

  WARNING: ThreadSanitizer: data race (pid=259570)
    Write of size 4 at 0x0000004051a8 by thread T3:
      #0 sigrcu_handler <local-path> (rcu_lab_tsan+0x401715)
      #1 <null> <null> (libtsan.so.0+0x29ffd)
      #2 reader_thread <local-path> (rcu_lab_tsan+0x401cbe)
      #3 <null> <null> (libtsan.so.0+0x2b0d6)

    Previous write of size 4 at 0x0000004051a8 by main thread:
      #0 gp_round <local-path> (rcu_lab_tsan+0x401dec)
      #1 main <local-path> (rcu_lab_tsan+0x401413)

    Location is global 'handler_reported' of size 32 at 0x0000004051a0 (rcu_lab_tsan+0x0000004051a8)
  ...
  SUMMARY: ThreadSanitizer: data race <local-path> in sigrcu_handler
  ...
  ThreadSanitizer: reported 2 warnings
  ```
- **Direct verification on unmodified `shared-worktree/rcu_lab.c` (without `-DRCU_TLA_TRACE`)**: also triggered (`exit=66`, `sigrcu_handler` `rcu_lab.c:146` vs `gp_round` `rcu_lab.c:488`, `Location is global 'handler_reported'`).
- **Observed vs. expected behavior**: Expected behavior is race-free forced QS execution exiting `0` with zero TSan warnings. Observed behavior is a deterministic C11 data race on `handler_reported[2]` exiting `66` on 10/10 runs.
- **Negative control (separate from table)**: Replacing `volatile sig_atomic_t handler_reported[MAX_TASKS]` with `atomic_int handler_reported[MAX_TASKS]` and using `atomic_store()` / `atomic_load()` at `:116`, `:200`, and `:231` eliminated all TSan diagnostics (including the cascading `signal handler spoils errno` warning caused by TSan's race reporter running inside `sigrcu_handler`): **10/10 clean** (`exit=0`, `0` TSan warnings).

### Suggested fix

Change `handler_reported[MAX_TASKS]` to a lock-free C11 atomic type (`atomic_int`, verified `ATOMIC_INT_LOCK_FREE == 2` on this target so it remains async-signal-safe per C11 §7.14.1.1p5) and access it via `atomic_store` / `atomic_load`:

```c
_Static_assert(ATOMIC_INT_LOCK_FREE == 2,
               "atomic_int must be always lock-free for async signal handlers");
static atomic_int handler_reported[MAX_TASKS];
```

Update the three access sites:
- `rcu_lab.c:116`: `atomic_store(&handler_reported[idx], 1);`
- `rcu_lab.c:200`: `for (int i = 0; i < nr_cpus; i++) atomic_store(&handler_reported[i], 0);`
- `rcu_lab.c:231`: `if (atomic_load(&handler_reported[i])) continue;`

**Tested**: Yes — validated in the repro script's negative control (`10/10` runs clean under GCC 9.2.1 `-fsanitize=thread`, `exit=0`, `0` warnings). Note that because `gp_round()` already checks `if (atomic_load(&cpus[i].qs_seq) >= target) continue;` immediately before line `:231` and `sigrcu_handler()` updates `cpus[idx].qs_seq` before setting `handler_reported[idx]`, removing `handler_reported[]` altogether (or keying it by GP sequence) is an even cleaner alternative that also avoids stale cross-GP flag writes.

## Bug 11: C11 cross-thread data race UB on plain non-atomic nr_cpus, cpus\[i\].name, and cpus\[i\].mode

**Conditions** · Required external timing delays so an earlier grace period stalls during reader registration

The reproduction script `repro/test_bugCR-D-10_nr_cpus_race.sh` is running in the background (`task-44`); waiting for it to finish and deliver the full batch results.
**Location**: `rcu_lab.c:48`, `rcu_lab.c:53`, `rcu_lab.c:64`, `rcu_lab.c:146-151`, `rcu_lab.c:272-273`, `rcu_lab.c:305-306`, `rcu_lab.c:312-313`

### Impact

When a grace period in Scenario A (`g=2`) or Scenario B (`g=3`) stalls past `stall_ms`, a `NORMAL` reader thread executing `maybe_check_stall()` (`rcu_lab.c:146-151`) races directly with `main()` registering the next scenario's CPU (`start_cpu()` at `rcu_lab.c:272-273` and `nr_cpus = 3`/`4` at `rcu_lab.c:306`, `:313`).

- **Observed live harm (x86-64, unmodified binary & ThreadSanitizer)**:
  1. **Unconditional C11 data race (undefined behavior)** on plain non-atomic `nr_cpus` (`rcu_lab.c:64`) between `maybe_check_stall()` (`rcu_lab.c:146`) and `main()` (`rcu_lab.c:306`, `:313`), directly flagged by ThreadSanitizer.
  2. **Permanent false stall attribution**: `maybe_check_stall()` observes the incremented `nr_cpus`, visits the newly registered CPU whose `qs_seq` is still `0 < target`, and prints `INFO: rcu_lab detected stall on cpu2 (g=2, ...)` (even though `g=2` ran with only 2 CPUs) or `INFO: rcu_lab detected stall on cpu3 (g=3, ...)` (even though `g=3` ran with only 3 CPUs). The erroneous stall report is emitted to `stdout` and is never corrected or retracted.
- **Conditional consequence (C11 / weak-memory architectures such as ARMv8)**: Because `nr_cpus` has no release/acquire semantics and `cpus[i].qs_seq` is already statically zero-initialized before `start_cpu(i)` runs, a weak-memory CPU can speculate `atomic_load(&cpus[i].qs_seq)` (reading the initial `0` rather than `start_cpu()`'s `atomic_store(&c->qs_seq, 0)` at `rcu_lab.c:274`) and read uninitialized `cpus[i].name == NULL` or stale `cpus[i].mode` at `rcu_lab.c:150-151`, risking a `NULL` dereference in `vsnprintf()` or wrong `irqs_masked` reporting.

### Trigger scenario

Required configuration: default build of `rcu_lab.c` (`cc -std=c11 -O2 -Wall -Wextra -pthread`), running its built-in Scenarios A → B → C (`stall_ms = 500`, `first_fqs_ms = 50`).

| Step | Thread | Action |
|---|---|---|
| 1 | `cpu1` (`NORMAL`) | Enters read-side critical section (`rcu_read_lock(1)`) during `g=2` (Scenario A, 2 CPUs) or `g=3` (Scenario B, 3 CPUs) and experiences scheduling/execution delay exceeding `stall_ms` (500 ms). Forced-QS signals cannot report a QS while `in_read != 0`. |
| 2 | `cpu0` (`NORMAL`) | Calls `maybe_check_stall(0)` (`rcu_lab.c:131`), sees `g_in_gp == 1` and `now_ms() >= g_stall_deadline`, wins `atomic_compare_exchange_strong(&g_stall_claimed, 0, 1)` (`rcu_lab.c:136`), loads `target = 2` (or `3`) and `gps`, and formats the `"claims the report"` banner (`rcu_lab.c:143`). |
| 3 | `main` (`gp_round`) | Wakes from its 20 ms FQS poll (`rcu_lab.c:226`), observes `atomic_load(&g_stall_claimed) == 1` (`rcu_lab.c:219`), immediately breaks out of the GP loop, stores `g_in_gp = 0` (`rcu_lab.c:253`), and returns without waiting for `maybe_check_stall()` to finish. |
| 4 | `main` | Advances to the next scenario, calling `start_cpu(2, "cpu2", BUSY_UNMASKED)` and `nr_cpus = 3` (`rcu_lab.c:305-306`) — or `start_cpu(3, "cpu3", BUSY_BLOCKED)` and `nr_cpus = 4` (`rcu_lab.c:312-313`). |
| 5 | `cpu0` (`maybe_check_stall`) | Enters `for (int i = 0; i < nr_cpus; i++)` (`rcu_lab.c:146`), racing with `main()`'s plain store to `nr_cpus`, reads the new `nr_cpus` (`3` or `4`), sees `cpus[2].qs_seq == 0 < 2` (or `cpus[3].qs_seq == 0 < 3`), and emits a stall report blaming `cpu2` for `g=2` (or `cpu3` for `g=3`). |

### Root cause

1. **Missing completion synchronization in `gp_round()`**: `gp_round()` breaks out of its polling loop as soon as `atomic_load(&g_stall_claimed)` becomes non-zero (`rcu_lab.c:219`), clears `g_in_gp` (`rcu_lab.c:253`), and immediately returns to `main()`. Nothing waits for the winning ticker thread in `maybe_check_stall()` (`rcu_lab.c:136-152`) to finish iterating over `cpus[0..nr_cpus-1]`.
2. **Unsynchronized plain non-atomic globals**: `nr_cpus` (`rcu_lab.c:64`), `cpus[i].name` (`rcu_lab.c:48`), and `cpus[i].mode` (`rcu_lab.c:53`) are plain non-atomic types written by `main()` in `start_cpu()` (`rcu_lab.c:272-273`) and `nr_cpus = 3`/`4` (`rcu_lab.c:306`, `:313`) while `maybe_check_stall()` reads them at `rcu_lab.c:146-151`. The only happens-before edge runs from the ticker's `g_stall_claimed` CAS (`:136`) to `gp_round()`'s load (`:219`) to `main()`'s writes (`:305-306`, `:312-313`), leaving `main()`'s writes unordered with respect to the ticker's subsequent reads (`:146-151`).

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 0/15 |
| Controlled timing | 18/20 |

- **Test script**: `repro/test_bugCR-D-10_nr_cpus_race.sh`
- **Exact command**:
  ```bash
  timeout -k 10s 5m repro/test_bugCR-D-10_nr_cpus_race.sh < /dev/null
  ```
- **Method & source modifications**: **Level 1 (`Controlled timing`)** with **zero source modifications** to `rcu_lab.c`. An external timing helper (`LD_PRELOAD` against the prebuilt unmodified `shared-worktree/rcu_lab` binary, and `-Wl,--wrap=usleep -Wl,--wrap=vsnprintf` against unmodified `HEAD:rcu_lab.c` compiled with `-fsanitize=thread`) widens only two OS scheduling windows: (1) one `usleep(3000)` in `cpu1`'s read-side critical section is extended to 650–720 ms so `g=2` or `g=3` exceeds `stall_ms = 500 ms`, and (2) `vsnprintf()` on `maybe_check_stall()`'s `"claims the report"` banner (`rcu_lab.c:143`) pauses 35 ms before returning to the `nr_cpus` loop (`rcu_lab.c:146`).
- **Batch counts**:
  - `Public API`: `0/10` on unmodified `shared-worktree/rcu_lab` + `0/5` on TSan-compiled unmodified `HEAD:rcu_lab.c` (total `0/15`; unloaded Scenarios A and B finish in 50–70 ms, below `stall_ms = 500 ms`).
  - `Controlled timing`: `5/5` (`g=2` → `cpu2` false blame on unmodified binary) + `3/5` (`g=3` → `cpu3` false blame on unmodified binary) + `5/5` (`g=2` → `cpu2` TSan `nr_cpus` race + false blame) + `5/5` (`g=3` → `cpu3` TSan `nr_cpus` race + false blame) = `18/20`.
- **Decisive verbatim output (unmodified `shared-worktree/rcu_lab`)**:
  ```text
  --- Unmodified binary: g=2 falsely blames cpu2 ---
  [rcu_lab     91ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
  [rcu_lab    602ms] g=2 still waiting after 511 ms (forced=24): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    602ms] scenario B: cpu2 spins in a QS-less loop, but signals reach it
  [rcu_lab    602ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
  [rcu_lab    626ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
  [rcu_lab    626ms] INFO: rcu_lab detected stall on cpu1 (g=2, 535 ms into GP, in_read=1, irqs_masked=0)
  [rcu_lab    626ms] INFO: rcu_lab detected stall on cpu2 (g=2, 535 ms into GP, in_read=0, irqs_masked=0)
  --- Unmodified binary: g=3 falsely blames cpu3 ---
  [rcu_lab    140ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
  [rcu_lab    652ms] g=3 still waiting after 512 ms (forced=25): the real GP kthread does NOT stop on a stall -- it keeps forcing until the CPU checks in or someone fixes it
  [rcu_lab    652ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
  [rcu_lab    652ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
  [rcu_lab    675ms]   tick on cpu0: jiffies >= jiffies_stall -> check_cpu_stall() claims the report (self_detected=0)
  [rcu_lab    675ms] INFO: rcu_lab detected stall on cpu1 (g=3, 535 ms into GP, in_read=1, irqs_masked=0)
  [rcu_lab    675ms] INFO: rcu_lab detected stall on cpu3 (g=3, 535 ms into GP, in_read=0, irqs_masked=1)
  ```
- **Decisive verbatim output (ThreadSanitizer on unmodified `HEAD:rcu_lab.c`)**:
  ```text
  WARNING: ThreadSanitizer: data race (pid=23042)
    Read of size 4 at 0x000000405210 by thread T1:
      #0 maybe_check_stall confirmation/CR-D-10/repro_build/rcu_lab_orig.c:146 (rcu_lab_tsan_wrap+0x401bf4)
      #1 reader_thread confirmation/CR-D-10/repro_build/rcu_lab_orig.c:187 (rcu_lab_tsan_wrap+0x401bf4)
    Previous write of size 4 at 0x000000405210 by main thread:
      #0 main confirmation/CR-D-10/repro_build/rcu_lab_orig.c:306 (rcu_lab_tsan_wrap+0x401419)
    Location is global 'nr_cpus' of size 4 at 0x000000405210 (rcu_lab_tsan_wrap+0x000000405210)
  SUMMARY: ThreadSanitizer: data race confirmation/CR-D-10/repro_build/rcu_lab_orig.c:146 in maybe_check_stall

  WARNING: ThreadSanitizer: data race (pid=23269)
    Read of size 4 at 0x000000405210 by thread T1:
      #0 maybe_check_stall confirmation/CR-D-10/repro_build/rcu_lab_orig.c:146 (rcu_lab_tsan_wrap+0x401bf4)
      #1 reader_thread confirmation/CR-D-10/repro_build/rcu_lab_orig.c:187 (rcu_lab_tsan_wrap+0x401bf4)
    Previous write of size 4 at 0x000000405210 by main thread:
      #0 main confirmation/CR-D-10/repro_build/rcu_lab_orig.c:313 (rcu_lab_tsan_wrap+0x4014a7)
    Location is global 'nr_cpus' of size 4 at 0x000000405210 (rcu_lab_tsan_wrap+0x000000405210)
  SUMMARY: ThreadSanitizer: data race confirmation/CR-D-10/repro_build/rcu_lab_orig.c:146 in maybe_check_stall
  ```
- **Observed vs. expected**: Observed: `g=2` (started with 2 CPUs) reports a stall on `cpu2`, `g=3` (started with 3 CPUs) reports a stall on `cpu3`, and TSan reports data races on `nr_cpus` at `rcu_lab.c:146` vs. `:306` and `:313`. Expected: a stall report for `g=2` only inspects `cpu0..cpu1` (and `g=3` only inspects `cpu0..cpu2`) with zero C11 data races.
- **Negative control (tested fix)**: Applying the suggested fix in an isolated scratch copy (`repro_build/rcu_lab_fixed.c`) and running the identical Level 1 timing helper with ThreadSanitizer across 10 trials (5 for `g=2`, 5 for `g=3`) yielded `0/10` `nr_cpus` data races and `0/10` false stall blames.

### Suggested fix

1. Change `static int nr_cpus;` (`rcu_lab.c:64`) to `static atomic_int nr_cpus;`, publish CPU additions after `start_cpu()` via `atomic_store_explicit(&nr_cpus, N, memory_order_release)` (establishing release-acquire synchronization for `cpus[i].name` and `cpus[i].mode`), and read it via `atomic_load_explicit(&nr_cpus, memory_order_acquire)`.
2. Add a completion handshake on `g_stall_claimed` (`0` = unclaimed, `1` = report in flight, `2` = report complete): at the end of `maybe_check_stall()`, execute `atomic_store_explicit(&g_stall_claimed, 2, memory_order_release);`, and in `gp_round()` after clearing `g_in_gp`, wait until `atomic_load_explicit(&g_stall_claimed, memory_order_acquire) == 2` whenever `g_stall_claimed != 0` before returning to `main()`. (Optionally also snapshot `nr_cpus` into an atomic `g_gp_nr_cpus` at GP start.)

This fix was **tested** in the negative control inside `repro/test_bugCR-D-10_nr_cpus_race.sh` (`0/10` TSan races on `nr_cpus` and `0/10` false stall blames under the identical Level 1 timing schedule).

## Bug 12: pthread_sigqueue error logging formats errno instead of the returned error code

**Conditions** · Requires exhausting the per-user pending-signal limit or signaling an exited thread

**Location**: `rcu_lab.c:245-249`

### Impact

When `gp_round()` fails to queue a forced quiescent-state `SIGRTMIN` signal to a reader thread (for example, `EAGAIN` when `RLIMIT_SIGPENDING` is exhausted or `ESRCH` if a target thread has exited), `rcu_lab` prints a contradictory diagnostic to `stdout` reporting `(Success)`—or an unrelated stale `errno` string from an earlier call—instead of the actual error returned by `pthread_sigqueue()`. Because stdout diagnostics are the program's primary observable output and the error branch is not rate-limited, every failed 20 ms forced-QS polling iteration emits a misleading `cannot signal (Success) -- CPU will not be interrupted` line, hiding the real failure cause from any user or script inspecting the output. The misreported output is never corrected or masked downstream.

### Trigger scenario

1. Build and run unmodified `rcu_lab` (`HEAD` commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`) with `RLIMIT_SIGPENDING` set just above the user's current pending-signal count (e.g., `SigQ_cur + 5` via `prlimit --sigpending=...`).
2. `main()` runs Scenarios A and B normally (`forced=0` in A; `forced=1` in B, since `cpu2` leaves `SIGRTMIN` unmasked and immediately dequeues the signal).
3. `main()` enters Scenario C (`rcu_lab.c:314-319` in `HEAD`; `rcu_lab.c:623-630`), spawning `cpu3` in `BUSY_BLOCKED` mode, which masks `SIGRTMIN` via `pthread_sigmask(SIG_BLOCK, &set, NULL)` and spins without ever dequeuing real-time signals.
4. `gp_round()` polls every 20 ms after the initial 50 ms wait and calls `pthread_sigqueue(cpus[3].tid, SIGRTMIN, sv)`. The first calls queue pending `SIGRTMIN` entries until `RLIMIT_SIGPENDING` is reached.
5. Every subsequent `pthread_sigqueue()` call fails in the kernel (`rt_tgsigqueueinfo(...) = -1 EAGAIN`), returns `11` (`EAGAIN`) directly without modifying `errno`, and enters the `else` branch with `errno == 0`, printing `cpu3: cannot signal (Success) -- CPU will not be interrupted`.

### Root cause

In `gp_round()` (`rcu_lab.c:243-250` in `HEAD` commit `e34f7f4`; duplicated in `#ifdef RCU_TLA_TRACE` at `rcu_lab.c:459-469` and `#else` at `rcu_lab.c:531-538`):

```c
union sigval sv;
sv.sival_ptr = (void*)(intptr_t)i;
if (pthread_sigqueue(cpus[i].tid, SIGRTMIN, sv) == 0)
    forced_this_gp++;
else
    logmsg("  %s: cannot signal (%s) -- CPU will not be interrupted", cpus[i].name,
           strerror(errno));
```

Unlike `sigqueue(3)` (which returns `-1` and sets `errno`), `pthread_sigqueue(3)` follows the POSIX `pthread_*` convention: it returns `0` on success and a **positive error number** directly on failure without modifying `errno`. Disassembly of `pthread_sigqueue@@GLIBC_2.11` in `/lib64/libpthread.so.0` (glibc 2.17) confirms that all error paths (`ESRCH`, `EINVAL`, and negated `rt_tgsigqueueinfo` syscall errors) return the error code in `%eax` and never write to TLS `errno`. Because `gp_round()` discards the return value and passes `errno` (still `0` after earlier successful syscalls) to `strerror(errno)`, `logmsg()` formats `"Success"`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugCR-D-12_pthread_sigqueue_errno.sh`
- **Method**: Level 0 (`Public API`) — builds unmodified `HEAD:rcu_lab.c` with the repository's `Makefile` flags (`cc -std=c11 -O2 -Wall -Wextra -pthread`) in a temporary directory and runs the binary with a bounded `RLIMIT_SIGPENDING` (`SigQ_cur + 5`). No source modifications were made to reproduce the defect.
- **Exact command**:
  ```bash
  timeout -k 10s 120s repro/test_bugCR-D-12_pthread_sigqueue_errno.sh
  ```
- **Decisive verbatim output (Level 0 trials + `strace` syscall verification)**:
  ```text
  === Level 0 (Public API): 5 trials with RLIMIT_SIGPENDING = SigQ_cur + 5 ===
  trial 1/5: exit=0 SigQ_cur=475 limit=480 success_log_hits=20 eagain_log_hits=0 -> REPRODUCED
  ...
  [rcu_lab    210ms] scenario C: cpu3 spins with IRQs masked -> nobody can force it
  [rcu_lab    210ms] g=4 GP start (bits set for all 4 CPUs, stall deadline 500 ms)
  [rcu_lab    214ms]   cpu1: self-reported QS at g=4
  [rcu_lab    215ms]   cpu0: self-reported QS at g=4
  [rcu_lab    260ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  [rcu_lab    341ms]   cpu3: cannot signal (Success) -- CPU will not be interrupted
  [rcu_lab    361ms]   cpu3: cannot signal (Success) -- CPU will not be interrupted
  ...
  [rcu_lab    710ms] INFO: rcu_lab detected stall on cpu3 (g=4, 500 ms into GP, in_read=0, irqs_masked=1)
  [rcu_lab    722ms]   cpu3: cannot signal (Success) -- CPU will not be interrupted
  [rcu_lab    723ms] C done: forced=5 stalled=1 (this is what 'INFO: rcu detected stalls' means)
  trial 2/5: exit=0 SigQ_cur=476 limit=481 success_log_hits=19 eagain_log_hits=0 -> REPRODUCED
  trial 3/5: exit=0 SigQ_cur=475 limit=480 success_log_hits=20 eagain_log_hits=0 -> REPRODUCED
  trial 4/5: exit=0 SigQ_cur=475 limit=480 success_log_hits=20 eagain_log_hits=0 -> REPRODUCED
  trial 5/5: exit=0 SigQ_cur=475 limit=480 success_log_hits=20 eagain_log_hits=0 -> REPRODUCED
  Level 0 summary: 5/5 reproduced

  === Syscall proof (strace rt_tgsigqueueinfo on unmodified binary) ===
  strace SigQ_cur=475 limit=480 rt_tgsigqueueinfo_EAGAIN=20 stdout_Success_logs=20
  [pid 32494] rt_tgsigqueueinfo(32494, 32498, SIGRT_2, {si_signo=SIGRT_2, si_code=SI_QUEUE, si_pid=32494, si_uid=505, si_value={int=3, ptr=0x3}}) = -1 EAGAIN (Resource temporarily unavailable)
  [rcu_lab    344ms]   cpu3: cannot signal (Success) -- CPU will not be interrupted
  ```
- **Observed vs. expected**:
  - Observed: `cpu3: cannot signal (Success) -- CPU will not be interrupted` while `rt_tgsigqueueinfo` returned `-1 EAGAIN`.
  - Expected: `cpu3: cannot signal (Resource temporarily unavailable) -- CPU will not be interrupted`.
- **Controls (separate from measured table)**:
  - **Control 1 (unmodified binary, default `RLIMIT_SIGPENDING`)**: `cannot_signal_hits=0`, `C done: forced=25 stalled=1` (normal behavior when signal queue is not exhausted).
  - **Control 2 (temporary patched binary using `strerror(rc)`, same `RLIMIT_SIGPENDING = SigQ_cur + 5`)**: `eagain_log_hits=20`, `success_log_hits=0`, outputting:
    `[rcu_lab    342ms]   cpu3: cannot signal (Resource temporarily unavailable) -- CPU will not be interrupted`.

### Suggested fix

Capture the return value of `pthread_sigqueue()` and pass it to `strerror()` (and remove the now-unused `#include <errno.h>` at `rcu_lab.c:32` if nothing else uses `errno`):

```c
int rc = pthread_sigqueue(cpus[i].tid, SIGRTMIN, sv);
if (rc == 0)
    forced_this_gp++;
else
    logmsg("  %s: cannot signal (%s) -- CPU will not be interrupted", cpus[i].name,
           strerror(rc));
```

Apply the same change to both the uninstrumented branch and the `#ifdef RCU_TLA_TRACE` branch if tracing remains in tree. This fix was tested on a temporary copy of `HEAD:rcu_lab.c` in Control 2 above, which eliminated all `(Success)` lines and logged `(Resource temporarily unavailable)` for all 20 `EAGAIN` failures.

## Bug 13: Unchecked pthread/sigaction return values and missing start_cpu index bounds check

**Conditions** · Unchecked signal-setup, cancellation, join, and index bounds paths were not individually triggered

**Location**: `rcu_lab.c:282` (related sites: `rcu_lab.c:178`, `rcu_lab.c:270`, `rcu_lab.c:291`, `rcu_lab.c:321-322`)

### Impact

When thread creation fails under OS resource limits (such as a virtual-memory limit `RLIMIT_AS` or thread/process exhaustion), `rcu_lab` ignores the `pthread_create()` failure, leaves `cpus[idx].tid == 0`, and proceeds into `gp_round()`. On the first forced quiescent-state attempt for that slot, `pthread_sigqueue(0, SIGRTMIN, sv)` dereferences a NULL `pthread_t` descriptor inside glibc NPTL and immediately crashes the process with `SIGSEGV` (exit status 139) with no recovery and loss of buffered stdout. If `gp_round()` exited before signaling that slot, teardown would similarly pass `tid == 0` to `pthread_cancel()` and `pthread_join()`.

Conditional consequences at the remaining cited sites (not triggered on standard Linux without syscall failure or new callers):
- Discarding `sigaction()` failure (`rcu_lab.c:291`) leaves `SIGRTMIN` at `SIG_DFL`, so the first forced-QS signal terminates the process.
- Discarding `pthread_sigmask()` failure (`rcu_lab.c:178`) leaves a `BUSY_BLOCKED` thread unmasked, preventing the expected stall behavior.
- Discarding `pthread_cancel()` / `pthread_join()` return values (`rcu_lab.c:321-322`) hides teardown errors (note: `ESRCH` from `pthread_cancel()` after `g_stop = 1` is benign if `pthread_join()` succeeds, whereas unchecked `pthread_join()` errors hide failed thread cleanup).
- Omitting a `0 <= idx < MAX_TASKS` check in `start_cpu()` (`rcu_lab.c:270`) is currently masked because `start_cpu()` is `static` and all current callers in `main()` pass hardcoded indices `0..3` (`MAX_TASKS == 8`), but any future caller passing an out-of-range index would corrupt `.bss` via out-of-bounds writes to `cpus[idx]` and `args[idx]`.

### Trigger scenario

1. Run the unmodified `rcu_lab` binary under a standard Linux virtual address-space limit `RLIMIT_AS` of `24576 KB` (`ulimit -v 24576`), which is sufficient for the main process and the two Scenario A reader threads (`cpu0`, `cpu1`) but insufficient to allocate the default 8 MiB stack for the third reader thread (`cpu2`).
2. `main()` completes Scenario A (`A done: forced=0 stalled=0`) and enters Scenario B, calling `start_cpu(2, "cpu2", BUSY_UNMASKED)` (`rcu_lab.c:305`).
3. Inside `start_cpu()`, `pthread_create(&c->tid, NULL, reader_thread, &args[idx])` (`rcu_lab.c:282`) fails and returns `11` (`EAGAIN`), leaving zero-initialized `cpus[2].tid == 0`. `start_cpu()` discards the return value and returns normally.
4. `main()` sets `nr_cpus = 3` (`rcu_lab.c:306`) and calls `gp_round(&forced, &stalled)` (`rcu_lab.c:308`).
5. `cpu0` and `cpu1` self-report QS, while `cpus[2].qs_seq` stays `0 < 3`. After `first_fqs_ms` (50 ms), `gp_round()` logs `cpu2: still in qsmask -> force QS (resched IPI analogue)` and calls `pthread_sigqueue(cpus[2].tid, SIGRTMIN, sv)` (`rcu_lab.c:245`) with `tid == 0`.
6. glibc dereferences `(struct pthread *)0` and raises `SIGSEGV` (exit 139). The same failure occurs for `cpu1` at `ulimit -v 16384` and for `cpu3` at `ulimit -v 32768`.

### Root cause

In `rcu_lab.c` (commit `e34f7f4289ea500c3e1733e27dd148d75c38da3e`):
- `start_cpu()` (`rcu_lab.c:270-283`) indexes `cpus[idx]` and `static reader_arg_t args[MAX_TASKS]` without validating `0 <= idx < MAX_TASKS`, and calls `pthread_create(&c->tid, NULL, reader_thread, &args[idx])` (`rcu_lab.c:282`) without checking its return code or returning an error status to `main()`.
- Because `cpus[]` is a `static` zero-initialized array (`rcu_lab.c:63`), a failed `pthread_create()` leaves `cpus[idx].tid == 0` while `main()` unconditionally updates `nr_cpus` (`rcu_lab.c:296, 306, 313`) and invokes `gp_round()`.
- Although `gp_round()` checks the return value of `pthread_sigqueue()` (`rcu_lab.c:245-249`), passing an invalid/zero `pthread_t` is undefined behavior in POSIX and dereferences a NULL thread descriptor inside glibc before any error code can be returned.
- Similarly, `reader_thread()` (`rcu_lab.c:178`) discards the return value of `pthread_sigmask()`, `main()` (`rcu_lab.c:291`) discards `sigaction()`, and `main()` teardown (`rcu_lab.c:321-322`) discards `pthread_cancel()` and `pthread_join()`.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |

- **Test path**: `repro/test_bugCR-D-13_unchecked_pthread_create.sh`
- **Method**: Level 0 (`Public API`) — unmodified `rcu_lab` binary run under standard POSIX `RLIMIT_AS` (`ulimit -v 24576`), with no source modifications, failpoints, or state injection.
- **Exact command**:
  ```bash
  timeout -k 10s 60s repro/test_bugCR-D-13_unchecked_pthread_create.sh < /dev/null
  ```
- **Decisive verbatim output** (from `confirmation/CR-D-13/repro.log`):
  ```text
  --- Batch 1: Unmodified rcu_lab under ulimit -v 24576 KB (5 trials) ---
  trial 1/5: exit=139 (SIGSEGV)
  trial 2/5: exit=139 (SIGSEGV)
  trial 3/5: exit=139 (SIGSEGV)
  trial 4/5: exit=139 (SIGSEGV)
  trial 5/5: exit=139 (SIGSEGV)
  Result (ulimit -v 24576 KB): 5/5 SIGSEGV (exit 139)

  --- Line-buffered PTY trace (ulimit -v 24576 KB, unmodified binary) ---
  [rcu_lab    140ms] A done: forced=0 stalled=0
  [rcu_lab    140ms] scenario B: cpu2 spins in a QS-less loop, but signals reach it
  [rcu_lab    140ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
  [rcu_lab    141ms]   cpu1: self-reported QS at g=3
  [rcu_lab    144ms]   cpu0: self-reported QS at g=3
  [rcu_lab    190ms]   cpu2: still in qsmask -> force QS (resched IPI analogue)
  _: line 1: 73978 Segmentation fault      "$1"
  child_exit=139

  --- Additional RLIMIT_AS budgets (cpu1 at 16384 KB, cpu3 at 32768 KB) ---
  ulimit -v 16384 KB: exit=139 (SIGSEGV)
  ulimit -v 32768 KB: exit=139 (SIGSEGV)

  --- Root-cause verification (gdb on uninstrumented HEAD:rcu_lab.c) ---
  start_cpu(idx=0, name=cpu0): pthread_create returned 0, c->tid=140737345685248
  start_cpu(idx=1, name=cpu1): pthread_create returned 0, c->tid=140737337292544
  start_cpu(idx=2, name=cpu2): pthread_create returned 11, c->tid=0

  Thread 1 "rcu_lab_dbg" received signal SIGSEGV, Segmentation fault.
  0x00007ffff7bcbad9 in pthread_sigqueue () from /lib64/libpthread.so.0
  #0  0x00007ffff7bcbad9 in pthread_sigqueue () from /lib64/libpthread.so.0
  #1  0x0000000000401be0 in gp_round (out_forced=0x7fffffffbaa8, out_stalled=0x7fffffffbaa0) at .../rcu_lab.c:245
  #2  0x0000000000401fb8 in main () at .../rcu_lab.c:308
  245             if (pthread_sigqueue(cpus[i].tid, SIGRTMIN, sv) == 0)
  $1 = 2
  $2 = {
    tid = 0,
    name = 0x40332f "cpu2",
    qs_seq = 0,
    in_read = 0,
    self_qs = 0,
    forced_qs = 0,
    mode = 1
  }
  ```
- **Observed vs. expected**: Observed: `pthread_create()` fails with `EAGAIN` (`11`), `start_cpu()` silently continues, and `gp_round()` crashes with `SIGSEGV` (exit 139) at `pthread_sigqueue(0, SIGRTMIN, sv)`. Expected: `start_cpu()` detects the non-zero return from `pthread_create()`, logs the error, cleans up already-started threads, and exits with a non-zero error status without crashing.
- **Negative control**: Under `ulimit -v 49152` (48 MiB, sufficient for all 4 thread stacks), the same unmodified binary completes all three scenarios and exits with `control exit=0` (`C done: forced=25 stalled=1`).

### Suggested fix

1. Validate `0 <= idx && idx < MAX_TASKS` at the start of `start_cpu()` (`rcu_lab.c:270`) and have `start_cpu()` return an `int` error code (`0` on success, non-zero on invalid index or `pthread_create()` failure).
2. Check the return value of `pthread_create()` (`rcu_lab.c:282`); on failure, log `strerror(rc)` and do not increment `nr_cpus`. In `main()`, abort cleanly (stopping and joining only the `0..nr_cpus-1` threads that were actually created) and return non-zero.
3. Check `sigaction(SIGRTMIN, &sa, NULL) != 0` (`rcu_lab.c:291`) and fail fast with `perror("sigaction")`.
4. Check `pthread_sigmask(SIG_BLOCK, &set, NULL)` (`rcu_lab.c:178`) and log/abort on non-zero return.
5. Check `pthread_cancel()` (`rcu_lab.c:321`, treating `ESRCH` as benign after `g_stop = 1`) and `pthread_join()` (`rcu_lab.c:322`), logging any unexpected non-zero error code and returning non-zero on join failure.

Status of fix: **Not tested** (shared worktree is read-only).

## Bug 14: Unvalidated si_code/sival_ptr index and missing lock-free atomic assertions in sigrcu_handler

**Conditions** · Requires another same-user process sending real-time signals to the running executable

**Location**: rcu_lab.c:102-118

### Impact

Any same-UID process delivering `SIGRTMIN` to a running `rcu_lab` process via standard POSIX signal syscalls causes unrecoverable crashes, out-of-bounds global `.bss` corruption, or silent grace-period state corruption:

- **Observed — immediate crash (`SIGSEGV`)**: A `sigqueue(pid, SIGRTMIN, sv)` call with an out-of-range `sv.sival_ptr` (e.g., `0x100000`) dereferences unmapped memory inside `sigrcu_handler` and terminates `rcu_lab` with `SIGSEGV` (signal 11). The process does not recover.
- **Observed — out-of-bounds `.bss` corruption and permanent hang**: A `sigqueue(pid, SIGRTMIN, sv)` call with a small out-of-range index writes past `cpus[MAX_TASKS]` and `handler_reported[MAX_TASKS]`. With `idx = 15` against the unmodified `rcu_lab` binary, `handler_reported[15] = 1` overwrites `g_stop` in `.bss` (`0x40417c`), terminating all reader threads mid-run so `gp_round` hangs indefinitely spamming `cannot signal` (verified with ASan at exact boundaries `idx = 8` (`MAX_TASKS`) and `idx = -1` as `global-buffer-overflow`).
- **Observed — silent quiescent-state mutation from an arbitrary thread**: A plain `kill(pid, SIGRTMIN)` (`si_code == SI_USER`, zero/unspecified `sival_ptr`) executes `sigrcu_handler` on any thread with `SIGRTMIN` unmasked (including `main`), treats `idx = 0` as `cpus[0]`, advances `cpus[0].qs_seq = force_target`, increments `cpus[0].forced_qs`, and sets `handler_reported[0] = 1`. Grace periods (`g=1`, `g=3`) then complete without `cpu0` self-reporting or `gp_round` forcing `cpu0`.
- **Conditional — non-lock-free atomic async-signal UB**: On targets where `ATOMIC_INT_LOCK_FREE < 2` or `ATOMIC_LONG_LOCK_FREE < 2`, `sigrcu_handler` calling C11 atomic operations on `atomic_int` / `atomic_long` violates C11 §7.14.1.1p5 and can self-deadlock on runtime atomic locks. On the tested `x86_64` GCC 9.2.1 host both macros evaluate to `2`, so this sub-defect is compile-time/portability-only on `x86_64`.

### Trigger scenario

Precondition: Default unmodified `rcu_lab` binary built from commit `e34f7f4` (`cc -std=c11 -O2 -Wall -Wextra -pthread -o rcu_lab rcu_lab.c`), running on Linux.

1. `main()` (`rcu_lab.c`) installs `sigrcu_handler` process-wide for `SIGRTMIN` with `SA_SIGINFO | SA_RESTART` (`rcu_lab.c:286-291`) and leaves `SIGRTMIN` unmasked on `main`, `cpu0`, `cpu1`, and `cpu2`.
2. While `rcu_lab` is running (once `SigCgt` reflects `SIGRTMIN`), a same-UID process sends `SIGRTMIN` using one of:
   - `sigqueue(pid, SIGRTMIN, (union sigval){ .sival_ptr = (void*)(intptr_t)0x100000 })` → `sigrcu_handler` indexes `cpus[0x100000]` → `SIGSEGV`.
   - `sigqueue(pid, SIGRTMIN, (union sigval){ .sival_ptr = (void*)(intptr_t)15 })` during an active grace period (`force_target >= 1`) → `sigrcu_handler` reads zeroed `.bss` at `cpus[15]` and executes `handler_reported[15] = 1`, overwriting `g_stop` → readers exit and `gp_round` hangs permanently.
   - `kill(pid, SIGRTMIN)` (`si_code == SI_USER`, `sival_ptr == NULL`) during Scenario A (`g=1`) → `sigrcu_handler` runs on an arbitrary unmasked thread (e.g., `main`), casts `NULL` to `idx = 0`, and updates `cpus[0].qs_seq = force_target` and `handler_reported[0] = 1`, closing the grace period without `cpu0` reporting or being forced by `gp_round`.

### Root cause

In `sigrcu_handler()` (`rcu_lab.c:99-119`, uninstrumented `HEAD` `e34f7f4`; `#else` lines `103-149` in `rcu_lab.c`):

- `rcu_lab.c:102-103` unconditionally casts `info->si_value.sival_ptr` to `int idx` and takes `&cpus[idx]` without checking `info != NULL`, `info->si_code == SI_QUEUE`, sender identity (`info->si_pid == getpid()`), or bounds (`0 <= idx < MAX_TASKS`, or `nr_cpus`).
- `rcu_lab.c:110-118` dereferences `c->in_read`, `c->qs_seq`, `c->forced_qs`, and writes `handler_reported[idx] = 1` using that unvalidated index.
- Disassembly of the unmodified binary confirms `sigrcu_handler` (`0x401460`) directly sign-extends `0x18(%rsi)` (`sival_ptr`) into `%rdx` and indexes `cpus` (`0x4041a0`) and `handler_reported` (`0x404140`) with zero `si_code` or bounds checks. Because `g_stop` resides at `0x40417c` (`0x404140 + 15 * 4`), `handler_reported[15] = 1` aliases `g_stop`.
- While the internal sender `gp_round()` (`rcu_lab.c:243-245`) always passes `0 <= i < nr_cpus <= 4` via `pthread_sigqueue`, registering `sigrcu_handler` on process-wide `SIGRTMIN` exposes the handler to external `kill(2)` and `sigqueue(3)` signals.
- In addition, `rcu_lab.c` contains no `_Static_assert(ATOMIC_INT_LOCK_FREE == 2 && ATOMIC_LONG_LOCK_FREE == 2, ...)` guarding the C11 atomic operations in `sigrcu_handler` (`rcu_lab.c:110-115`) as required for async-signal safety under C11 §7.14.1.1p5.

### Reproduction

| Method | Reproduced |
|---|---|
| Public API | 5/5 |
| Public API | 5/5 |
| Public API | 5/5 |
| Public API | 2/2 |

*(Rows correspond respectively to: Batch 1 OOB `sigqueue` `idx=0x100000` → `SIGSEGV`; Batch 2 near-OOB `sigqueue` `idx=15` → `.bss` `g_stop` corruption & hang; Batch 3 `SI_USER` `kill(pid, SIGRTMIN)` → silent `cpus[0]` QS mutation; Batch 4 ASan exact-boundary `sigqueue` `idx={8,-1}` → `global-buffer-overflow`.)*

- **Test file**: `repro/test_bugCR-D-14_sigrcu_validation.c`
- **Method**: Level 0 (`Public API`) — zero source modifications to `rcu_lab`; runs the unmodified prebuilt binary `confirmation/shared-worktree/rcu_lab` (plus an unmodified `HEAD:rcu_lab.c` ASan build for exact-boundary `idx={8,-1}` detection).
- **Exact command**:
```bash
WORKDIR=confirmation/CR-D-14
SHWT=confirmation/shared-worktree
REPRO=repro/test_bugCR-D-14_sigrcu_validation.c
ASAN_LIBDIR=$(dirname "$(cc -print-file-name=libasan.so.5)")

cc -std=c11 -O2 -Wall -Wextra -o "$WORKDIR/test_bugCR-D-14" "$REPRO"
git -C "$SHWT" show HEAD:rcu_lab.c > "$WORKDIR/rcu_lab_head.c"
cc -std=c11 -O1 -g -fsanitize=address -Wl,-rpath,"$ASAN_LIBDIR" -Wall -Wextra -pthread -o "$WORKDIR/rcu_lab_asan" "$WORKDIR/rcu_lab_head.c"
timeout -k 10s 60s "$WORKDIR/test_bugCR-D-14" "$SHWT/rcu_lab" "$WORKDIR/rcu_lab_asan" < /dev/null | tee "$WORKDIR/repro.log"
```

- **Decisive verbatim output** (from `confirmation/CR-D-14/repro.log`):
```text
=== CR-D-14 Reproduction (Level 0: Public OS Signal Interface) ===
Target binary: confirmation/shared-worktree/rcu_lab
Host lock-free macros: ATOMIC_INT_LOCK_FREE=2, ATOMIC_LONG_LOCK_FREE=2

[Control] Unmodified rcu_lab clean exit & QS accounting intact: 5/5

[Batch 1 sample] trial 1: terminated by signal 11 (Segmentation fault)
[Batch 1: OOB sigqueue idx=0x100000 -> SIGSEGV] Reproduced: 5/5

[Batch 2 sample] trial 1: timed_out=1 (normal runtime ~720ms), first 12 output lines:
[rcu_lab      0ms] scenario A: two ordinary CPUs that report on their own
[rcu_lab     20ms] g=1 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab     23ms]   cpu0: self-reported QS at g=1
[rcu_lab     27ms]   cpu1: self-reported QS at g=1
[rcu_lab     35ms] g=1 GP end (15 ms, forced=0)
[rcu_lab     55ms] g=2 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab    106ms]   cpu0: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab    106ms]   cpu0: cannot signal (Interrupted system call) -- CPU will not be interrupted
[rcu_lab    106ms]   cpu1: cannot signal (Interrupted system call) -- CPU will not be interrupted
...
[Batch 2: Near-OOB sigqueue idx=15 -> .bss g_stop corruption & hang] Reproduced: 5/5

[Batch 3 sample] trial 1: hit_g1=1(self=0,forced=1,need=2) hit_g2=0(self=2,forced=0,need=2) hit_g3=1(self=0,forced=2,need=3)
Captured output (first 16 lines):
[rcu_lab      0ms] scenario A: two ordinary CPUs that report on their own
[rcu_lab     20ms] g=1 GP start (bits set for all 2 CPUs, stall deadline 500 ms)
[rcu_lab     21ms]   cpu1: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab     22ms] g=1 GP end (2 ms, forced=1)
...
[rcu_lab     24ms] g=3 GP start (bits set for all 3 CPUs, stall deadline 500 ms)
[rcu_lab     25ms]   cpu1: still in qsmask -> force QS (resched IPI analogue)
[rcu_lab     26ms] g=3 GP end (2 ms, forced=2)
[Batch 3: SI_USER kill(pid, SIGRTMIN) -> silent cpus[0] QS mutation] Reproduced: 5/5

[ASan boundary idx=8] AddressSanitizer global-buffer-overflow:
ERROR: AddressSanitizer: global-buffer-overflow on address 0x000000405df8 at pc 0x000000401348 bp 0x7ffec847ff60 sp 0x7ffec847ff58
READ of size 4 at 0x000000405df8 thread T0
    #0 0x401347 in sigrcu_handler confirmation/CR-D-14/rcu_lab_head.c:110

[ASan boundary idx=-1] AddressSanitizer global-buffer-overflow:
ERROR: AddressSanitizer: global-buffer-overflow on address 0x000000405c90 at pc 0x000000401348 bp 0x7ffe416e6fa0 sp 0x7ffe416e6f98
READ of size 4 at 0x000000405c90 thread T0
    #0 0x401347 in sigrcu_handler confirmation/CR-D-14/rcu_lab_head.c:110
0x000000405c90 is located 16 bytes to the left of global variable 'cpus' defined in 'confirmation/CR-D-14/rcu_lab_head.c:63:18' (0x405ca0) of size 320

[Batch 4 (ASan): exact-boundary sigqueue idx={8,-1}] Reproduced: 2/2
```

- **Observed vs. expected**:
  - Expected: External `SI_USER` or out-of-range `SIGRTMIN` signals are safely ignored without crashing, corrupting `.bss`, or modifying `cpus[0]` state; every completed grace period accounts for all `nr_cpus` CPUs via self-report or `gp_round` forced QS (`self + forced >= nr_cpus`).
  - Observed: `sigqueue` crashes (`SIGSEGV`, 5/5) or corrupts `g_stop` and hangs `gp_round` (5/5) and triggers ASan `global-buffer-overflow` at exact boundaries `8` and `-1` (2/2); `kill(pid, SIGRTMIN)` causes `g=1` (2 CPUs) to close with `self=0, forced=1` and `g=3` (3 CPUs) to close with `self=0, forced=2` (5/5).
- **Negative control**: Unmodified `rcu_lab` without external signals completed cleanly in 5/5 runs (~720 ms each, exit 0, `A done: forced=0 stalled=0`, full QS accounting intact).

### Suggested fix

Add compile-time lock-free assertions and validate `info`, `info->si_code`, `info->si_pid` (`getpid()` is POSIX async-signal-safe), and the raw `intptr_t` index before indexing `cpus[]` and `handler_reported[]` (optionally also bounding against an atomic `nr_cpus` or rejecting signals on non-reader threads):

```c
_Static_assert(ATOMIC_INT_LOCK_FREE == 2 && ATOMIC_LONG_LOCK_FREE == 2,
               "sigrcu_handler requires lock-free atomic_int and atomic_long");

static void sigrcu_handler(int sig, siginfo_t* info, void* uc) {
    (void)sig;
    (void)uc;
    if (!info || info->si_code != SI_QUEUE || info->si_pid != getpid())
        return;
    intptr_t raw = (intptr_t)info->si_value.sival_ptr;
    if (raw < 0 || raw >= MAX_TASKS)
        return;
    int idx = (int)raw;
    rcu_cpu_t* c = &cpus[idx];
    ...
```

**Tested locally**: Applied this exact patch to a standalone copy (`confirmation/CR-D-14/rcu_lab_fixed.c`, leaving the shared worktree untouched) and re-ran the full reproduction suite (`repro_fixed.log`): Control `5/5` pass, Batch 1 `0/5`, Batch 2 `0/5`, Batch 3 `0/5`, Batch 4 (ASan) `0/2`.

