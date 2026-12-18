#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
make -s all

echo "================================================================"
echo "Experiment 3A: libbpf + CO-RE + RingBuffer (exec/exit + R/W)"
echo "================================================================"

TMP_DIR="$(mktemp -d)"
GO_FILE="$TMP_DIR/ebpf_core_go"
PID_FILE="$TMP_DIR/ebpf_rw_pid.txt"
TRACE_LOG="$TMP_DIR/ebpf_core_trace.log"
PY_PID=""
TR_PID=""

cleanup() {
    if [[ -n "$PY_PID" ]]; then
        kill -TERM "$PY_PID" 2>/dev/null || true
        wait "$PY_PID" 2>/dev/null || true
        PY_PID=""
    fi
    if [[ -n "$TR_PID" ]]; then
        sudo kill -INT "$TR_PID" 2>/dev/null || true
        wait "$TR_PID" 2>/dev/null || true
        TR_PID=""
    fi
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

# Launch a Python child that waits for GO_FILE before issuing 200 writes + 200 reads.
python3 - "$GO_FILE" <<'PY' >"$PID_FILE" &
import os
import sys
import time

go_file = sys.argv[1]
print(os.getpid(), flush=True)
while not os.path.exists(go_file):
    time.sleep(0.02)
path = "/var/tmp/ebpf_core_rw.dat"
buf = b"x" * 4096
with open(path, "wb+", buffering=0) as f:
    for _ in range(200):
        f.write(buf)
    f.flush()
    os.fsync(f.fileno())
    f.seek(0)
    for _ in range(200):
        _ = f.read(4096)
os.remove(path)
PY
PY_PID=$!

for _ in $(seq 1 50); do
    if [[ -s "$PID_FILE" ]]; then break; fi
    sleep 0.02
done
TARGET_PID=$(cat "$PID_FILE")
rm -f "$PID_FILE"

: >"$TRACE_LOG"
sudo sh -c 'exec ./bin/exec_rw_trace --pid "$1" --duration 2 --max-print 16 >"$2" 2>&1' _ "$TARGET_PID" "$TRACE_LOG" &
TR_PID=$!

for _ in $(seq 1 50); do
    if grep -q "RingBuffer tracer active" "$TRACE_LOG" 2>/dev/null; then break; fi
    sleep 0.05
done

# Release the R/W workload AND spawn short-lived processes concurrently.
touch "$GO_FILE"
for _ in 1 2 3 4 5; do
    /bin/true
    /bin/echo -n ""
done

wait "$PY_PID" || true
PY_PID=""
wait "$TR_PID" || true
TR_PID=""
cat "$TRACE_LOG"

echo ""
./verifier_cases/run_verifier_gallery.sh
