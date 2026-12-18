#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
make -s all

HOGS=4
SAMPLES=150
PERIOD_MS=15
WORK_LOOPS=50000
HOG_SEC=10

TMP_DIR="$(mktemp -d)"
ACTIVE_HOG_PIDS=()
ACTIVE_PROBE_PID=""
ACTIVE_SCX_PID=""

cleanup() {
    for hp in "${ACTIVE_HOG_PIDS[@]}"; do
        kill -TERM "$hp" 2>/dev/null || true
        wait "$hp" 2>/dev/null || true
    done
    ACTIVE_HOG_PIDS=()
    if [[ -n "$ACTIVE_PROBE_PID" ]]; then
        kill -TERM "$ACTIVE_PROBE_PID" 2>/dev/null || true
        wait "$ACTIVE_PROBE_PID" 2>/dev/null || true
        ACTIVE_PROBE_PID=""
    fi
    if [[ -n "$ACTIVE_SCX_PID" ]]; then
        sudo kill -INT "$ACTIVE_SCX_PID" 2>/dev/null || true
        wait "$ACTIVE_SCX_PID" 2>/dev/null || true
        ACTIVE_SCX_PID=""
    fi
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

run_case() {
    local label="$1"
    local scx_mode="$2" # none | fifo | prio_nopreempt | prio
    echo ""
    echo "================================================================"
    echo "Case: $label"
    echo "================================================================"

    local hog_log="$TMP_DIR/scx_hogs_${scx_mode}.log"
    rm -f "$hog_log"
    ACTIVE_HOG_PIDS=()
    for _ in $(seq 1 "$HOGS"); do
        ./bin/cpu_compete hog "$HOG_SEC" >>"$hog_log" &
        ACTIVE_HOG_PIDS+=("$!")
    done

    local probe_log="$TMP_DIR/scx_probe_${scx_mode}.log"
    rm -f "$probe_log"
    ./bin/cpu_compete probe "$SAMPLES" "$PERIOD_MS" "$WORK_LOOPS" >"$probe_log" &
    local probe_pid=$!
    ACTIVE_PROBE_PID="$probe_pid"

    local scx_log="$TMP_DIR/scx_ctl_${scx_mode}.log"
    ACTIVE_SCX_PID=""
    if [[ "$scx_mode" == "fifo" ]]; then
        : >"$scx_log"
        sudo sh -c 'exec ./bin/scx_prio_fifo --short-us 0 >"$1" 2>&1' _ "$scx_log" &
        ACTIVE_SCX_PID=$!
        sleep 0.25
        echo "sched_ext state: $(cat /sys/kernel/sched_ext/state) ops=$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || echo none)"
    elif [[ "$scx_mode" == "prio_nopreempt" ]]; then
        : >"$scx_log"
        sudo sh -c 'exec ./bin/scx_prio_fifo --pid "$1" --short-us 500 --no-preempt >"$2" 2>&1' _ "$probe_pid" "$scx_log" &
        ACTIVE_SCX_PID=$!
        sleep 0.25
        echo "sched_ext state: $(cat /sys/kernel/sched_ext/state) ops=$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || echo none)"
    elif [[ "$scx_mode" == "prio" ]]; then
        : >"$scx_log"
        sudo sh -c 'exec ./bin/scx_prio_fifo --pid "$1" --short-us 500 >"$2" 2>&1' _ "$probe_pid" "$scx_log" &
        ACTIVE_SCX_PID=$!
        sleep 0.25
        echo "sched_ext state: $(cat /sys/kernel/sched_ext/state) ops=$(cat /sys/kernel/sched_ext/root/ops 2>/dev/null || echo none)"
    else
        echo "sched_ext state: $(cat /sys/kernel/sched_ext/state) (default EEVDF)"
    fi

    wait "$probe_pid" || true
    ACTIVE_PROBE_PID=""

    for hp in "${ACTIVE_HOG_PIDS[@]}"; do
        kill -TERM "$hp" 2>/dev/null || true
        wait "$hp" 2>/dev/null || true
    done
    ACTIVE_HOG_PIDS=()

    if [[ -n "$ACTIVE_SCX_PID" ]]; then
        sudo kill -INT "$ACTIVE_SCX_PID" 2>/dev/null || true
        wait "$ACTIVE_SCX_PID" 2>/dev/null || true
        ACTIVE_SCX_PID=""
        cat "$scx_log"
        rm -f "$scx_log"
        echo "post-detach sched_ext state: $(cat /sys/kernel/sched_ext/state)"
    fi

    cat "$probe_log"
    awk '/iters_per_s=/{split($5,a,"="); sum+=a[2]; n++} END{printf("hogs_agg_throughput: count=%d total_iters_per_s=%.1f\n", n, sum)}' "$hog_log"
    rm -f "$probe_log" "$hog_log"
}

run_case "1) Default Linux 7.0 EEVDF (baseline)" "none"
run_case "2) sched_ext Global FIFO (--short-us 0)" "fifo"
run_case "3) sched_ext Priority DSQ WITHOUT preempt kick (--no-preempt)" "prio_nopreempt"
run_case "4) sched_ext Priority DSQ WITH preempt kick (--pid + --short-us 500)" "prio"
