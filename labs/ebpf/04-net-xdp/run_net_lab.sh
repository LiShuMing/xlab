#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"
make -s all

NS="xlab_cli"
VETH_SRV="veth_ebpf_srv"
VETH_CLI="veth_ebpf_cli"
SRV_IP="10.200.0.1"
CLI_IP="10.200.0.2"
PORT=19999

TMP_DIR="$(mktemp -d)"
BT_PID=""
SRV_PID=""
USRV_PID=""
XDP_PID=""

cleanup_net() {
    sudo ip netns del "$NS" 2>/dev/null || true
    sudo ip link del "$VETH_SRV" 2>/dev/null || true
}

cleanup() {
    if [[ -n "$SRV_PID" ]]; then
        kill -TERM "$SRV_PID" 2>/dev/null || true
        wait "$SRV_PID" 2>/dev/null || true
        SRV_PID=""
    fi
    if [[ -n "$USRV_PID" ]]; then
        kill -TERM "$USRV_PID" 2>/dev/null || true
        wait "$USRV_PID" 2>/dev/null || true
        USRV_PID=""
    fi
    if [[ -n "$BT_PID" ]]; then
        sudo kill -INT "$BT_PID" 2>/dev/null || true
        wait "$BT_PID" 2>/dev/null || true
        BT_PID=""
    fi
    if [[ -n "$XDP_PID" ]]; then
        sudo kill -INT "$XDP_PID" 2>/dev/null || true
        wait "$XDP_PID" 2>/dev/null || true
        XDP_PID=""
    fi
    cleanup_net
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT
cleanup_net

sudo ip netns add "$NS"
sudo ip link add "$VETH_SRV" type veth peer name "$VETH_CLI"
sudo ip link set "$VETH_CLI" netns "$NS"
sudo ip addr add "${SRV_IP}/24" dev "$VETH_SRV"
sudo ip link set "$VETH_SRV" up
sudo ip netns exec "$NS" ip addr add "${CLI_IP}/24" dev "$VETH_CLI"
sudo ip netns exec "$NS" ip link set lo up
sudo ip netns exec "$NS" ip link set "$VETH_CLI" up

echo "================================================================"
echo "Experiment 4A: TCP Probe + Retransmit under tc netem"
echo "================================================================"

for scenario in clean netem; do
    echo ""
    echo "--- TCP Scenario: $scenario ---"
    sudo ip netns exec "$NS" tc qdisc del dev "$VETH_CLI" root 2>/dev/null || true
    if [[ "$scenario" == "netem" ]]; then
        sudo ip netns exec "$NS" tc qdisc add dev "$VETH_CLI" root netem delay 20ms 5ms loss 1%
        echo "Applied tc netem on client veth: delay 20ms 5ms loss 1%"
    fi

    bt_log="$TMP_DIR/bt_tcp_${scenario}.log"
    tcp_srv_log="$TMP_DIR/tcp_srv.log"
    : >"$bt_log"
    sudo sh -c 'exec bpftrace -q -B line --no-warnings ./tcp_trace.bt "$1" >"$2" 2>&1' _ "$PORT" "$bt_log" &
    BT_PID=$!
    for _ in $(seq 1 60); do
        grep -q "Tracing tcp:tcp_probe" "$bt_log" 2>/dev/null && break
        sleep 0.1
    done

    python3 ./net_bench.py tcp-server --host "$SRV_IP" --port "$PORT" --duration 20 >"$tcp_srv_log" 2>&1 &
    SRV_PID=$!
    sleep 0.2

    MB=2.0
    if [[ "$scenario" == "clean" ]]; then MB=32.0; fi
    sudo ip netns exec "$NS" python3 ./net_bench.py tcp-client --host "$SRV_IP" --port "$PORT" --mb "$MB"
    wait "$SRV_PID" || true
    SRV_PID=""
    cat "$tcp_srv_log"
    rm -f "$tcp_srv_log"

    sleep 0.3
    sudo kill -INT "$BT_PID" 2>/dev/null || true
    wait "$BT_PID" 2>/dev/null || true
    BT_PID=""
    cat "$bt_log"
    rm -f "$bt_log"
done

sudo ip netns exec "$NS" tc qdisc del dev "$VETH_CLI" root 2>/dev/null || true

echo ""
echo "================================================================"
echo "Experiment 4B: XDP (SKB mode) UDP Count / Rate-Limit / Drop"
echo "================================================================"

for mode in count ratelimit drop; do
    echo ""
    echo "--- XDP Mode: $mode (1000 UDP pkts @ 1000 pps, max_pps=200) ---"
    xdp_log="$TMP_DIR/xdp_${mode}.log"
    udp_srv_log="$TMP_DIR/udp_srv.log"
    : >"$xdp_log"
    sudo sh -c 'exec ./bin/xdp_udp_guard --iface "$1" --mode "$2" --port "$3" --max-pps 200 --duration 3 >"$4" 2>&1' _ "$VETH_SRV" "$mode" "$PORT" "$xdp_log" &
    XDP_PID=$!
    sleep 0.4

    python3 ./net_bench.py udp-server --host "$SRV_IP" --port "$PORT" --duration 2.2 >"$udp_srv_log" 2>&1 &
    USRV_PID=$!
    sleep 0.2

    sudo ip netns exec "$NS" python3 ./net_bench.py udp-client --host "$SRV_IP" --port "$PORT" --count 1000 --pps 1000
    wait "$USRV_PID" || true
    USRV_PID=""
    wait "$XDP_PID" || true
    XDP_PID=""

    cat "$udp_srv_log"
    cat "$xdp_log"
    rm -f "$udp_srv_log" "$xdp_log"
done
