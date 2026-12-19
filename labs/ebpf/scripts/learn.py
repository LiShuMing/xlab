#!/usr/bin/env python3
"""Unified eBPF learning CLI for labs/ebpf + bpf-developer-tutorial.

Combines the four deep-dive local labs in labs/ebpf with curated lessons from
eunomia-bpf/bpf-developer-tutorial (defaulting to the Gitee mirror for fast
cloning in China, with GitHub supported as well).

Pure Python 3 standard library; safe to inspect tracks, check progress, and
preview commands (--dry-run) on macOS or Linux, and executes builds/runs on
Linux 6.12+ / 7.0 hosts with BTF (and sched_ext for scheduler labs).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import shlex
import shutil
import subprocess
import sys
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

EBPF_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STATE_DIR = EBPF_ROOT / ".tutorial"
DEFAULT_TUTORIAL_DIR = DEFAULT_STATE_DIR / "bpf-developer-tutorial"
DEFAULT_BIN_DIR = DEFAULT_STATE_DIR / "bin"
DEFAULT_PROGRESS_FILE = DEFAULT_STATE_DIR / "progress.json"

REPO_URLS = {
    "gitee": "https://gitee.com/yunwei37/bpf-developer-tutorial.git",
    "github": "https://github.com/eunomia-bpf/bpf-developer-tutorial.git",
}

EUNOMIA_URLS = {
    "ecc": "https://github.com/eunomia-bpf/eunomia-bpf/releases/latest/download/ecc",
    "ecli": "https://aka.pw/bpf-ecli",
}


@dataclass(frozen=True)
class Lesson:
    """Metadata for a single local lab or bpf-developer-tutorial lesson."""

    id: str
    title: str
    source: str  # "local" | "tutorial"
    rel_path: str
    runner: str  # "local_make" | "local_cmd" | "eunomia" | "libbpf" | "manual"
    tracks: tuple[str, ...]
    summary: str
    key_concepts: tuple[str, ...]
    overlap_note: str = ""
    hands_on_tip: str = ""
    make_target: str = ""
    local_cmd: tuple[str, ...] = ()
    run_hint: str = ""
    needs_sched_ext: bool = False
    caution: str = ""


@dataclass(frozen=True)
class Track:
    """Ordered study track grouping curated lessons."""

    id: str
    name: str
    description: str
    lesson_ids: tuple[str, ...]


LESSONS: tuple[Lesson, ...] = (
    # ---- Local labs/ebpf deep-dive labs ----
    Lesson(
        id="lab-01",
        title="Page Cache 预读与 Futex 两段锁延迟（bpftrace）",
        source="local",
        rel_path="01-bpftrace",
        runner="local_make",
        make_target="run-01",
        tracks=("core", "observability"),
        summary="用 bpftrace 观测大 folio 预读放大，并将 futex 锁等待拆解为等锁与调度排队两段。",
        key_concepts=(
            "tracepoint",
            "filemap + block_rq_*",
            "futex + sched_wakeup + sched_switch",
            "直方图聚合",
        ),
        overlap_note="比 tutorial 17-biopattern 更聚焦 Page Cache folio 与并发锁根因拆解。",
        hands_on_tip="对比 /var/tmp（真实块设备）与 /tmp（tmpfs）行为，再对照 RESULTS.md 1A/1B。",
    ),
    Lesson(
        id="lab-03",
        title="CO-RE + Skeleton + RingBuffer 与 Verifier 画廊",
        source="local",
        rel_path="03-core-ringbuf",
        runner="local_make",
        make_target="run-03",
        tracks=("core",),
        summary="打通 clang -target bpf -> bpftool gen skeleton -> RingBuf 全链路，并实测 3 个 Verifier 拒绝/修复案例。",
        key_concepts=(
            "vmlinux.h",
            "CO-RE",
            "bpftool gen skeleton",
            "BPF_MAP_TYPE_RINGBUF",
            "Verifier 抽象解释",
        ),
        overlap_note="一次性覆盖 tutorial 1/4/6/7/8/9/11-bootstrap 核心底座，学完后这些课可速览跳过。",
        hands_on_tip="额外运行 ./03-core-ringbuf/inspect_pipeline.sh 看 ELF -> xlated -> x86-64 JIT 三连拍。",
    ),
    Lesson(
        id="lab-03-pipeline",
        title="ELF -> xlated -> x86-64 JIT 三连拍透视",
        source="local",
        rel_path="03-core-ringbuf",
        runner="local_cmd",
        local_cmd=("./inspect_pipeline.sh",),
        tracks=("observability",),
        summary="抓取同一段 C 代码在 ELF 字节码、内核 Verifier 重写 xlated、原生 JIT 汇编三个阶段的变形。",
        key_concepts=("llvm-objdump", "bpftool prog dump xlated", "bpftool prog dump jited"),
        overlap_note="labs/ebpf 独有底层透视实验，配合 DEEP_DIVE.md 第 2 节阅读。",
        hands_on_tip="对比 CO-RE 重定位前后字段偏移与 helper 内联变化。",
    ),
    Lesson(
        id="lab-02",
        title="Linux 7.0 手写 sched_ext 调度器（双 DSQ + 抢占 + Watchdog）",
        source="local",
        rel_path="02-sched-ext",
        runner="local_make",
        make_target="run-02",
        tracks=("core", "scheduler"),
        summary="实现双 DSQ 优先级调度器，对比 EEVDF / 全局 FIFO / 关抢占 / 开抢占消融数据与 Watchdog 自救。",
        key_concepts=(
            "struct_ops",
            "SCX_DSQ_LOCAL",
            "BPF_MAP_TYPE_TASK_STORAGE",
            "SCX_KICK_PREEMPT",
            "watchdog",
        ),
        overlap_note="直接覆盖并深化 tutorial 44-scx-simple，自带 4 组受控消融基准。",
        hands_on_tip="跑完默认对比后，手动试一次 --no-preempt 与 --stall-test（查看 dmesg 2 秒回退 EEVDF）。",
        needs_sched_ext=True,
    ),
    Lesson(
        id="lab-04",
        title="TCP netem 拥塞观测与 XDP 协议栈前拦截",
        source="local",
        rel_path="04-net-xdp",
        runner="local_make",
        make_target="run-04",
        tracks=("core", "networking"),
        summary="在隔离 veth + netns 中注入 20ms 抖动与 1% 丢包观测 TCP，并用 XDP 实现计数、限速与 XDP_DROP。",
        key_concepts=(
            "tcp:tcp_probe",
            "tc netem",
            "XDP_PASS / XDP_DROP",
            "data_end 边界校验",
            "netns 安全隔离",
        ),
        overlap_note="整合 tutorial 14-tcpstates / 20-tc / 21-xdp 的实战验证，不干扰 SSH。",
        hands_on_tip="看懂 xdp_udp_guard.bpf.c 每层协议头解析前的 (void *)(hdr + 1) > data_end 检查。",
    ),
    # ---- bpf-developer-tutorial: Foundation (Lessons 1-11) ----
    Lesson(
        id="tut-01",
        title="Lesson 1: helloworld（eunomia-bpf 最小入门）",
        source="tutorial",
        rel_path="src/1-helloworld",
        runner="eunomia",
        tracks=("foundation",),
        summary="20 行代码挂载 tp/syscalls/sys_enter_write，通过 bpf_printk 输出到 trace_pipe。",
        key_concepts=('SEC("tp/...")', "bpf_printk", "ecc / ecli"),
        overlap_note="已掌握 lab-03 可跳过。",
        hands_on_tip="运行后另开终端执行 sudo cat /sys/kernel/debug/tracing/trace_pipe。",
    ),
    Lesson(
        id="tut-02",
        title="Lesson 2: kprobe-unlink（kprobe/kretprobe 挂载内核函数）",
        source="tutorial",
        rel_path="src/2-kprobe-unlink",
        runner="eunomia",
        tracks=("core", "foundation"),
        summary="使用 kprobe/kretprobe 拦截内核 do_unlinkat 函数并读取文件名与返回值。",
        key_concepts=("kprobe / kretprobe", "BPF_KPROBE", "BPF_CORE_READ"),
        overlap_note="补齐 labs/ebpf 未单独对比的 kprobe 机制，建议与 tut-03 对照看。",
        hands_on_tip="对比 kprobe（依赖断点/ftrace 回调）与下一课 fentry 的写法与性能差异。",
    ),
    Lesson(
        id="tut-03",
        title="Lesson 3: fentry-unlink（低开销 fentry/fexit trampoline）",
        source="tutorial",
        rel_path="src/3-fentry-unlink",
        runner="eunomia",
        tracks=("core", "foundation"),
        summary="用 BTF 驱动的 fentry/fexit 替代 kprobe，实现更低开销且参数类型安全的内核函数追踪。",
        key_concepts=("fentry / fexit", "BPF trampoline", "BTF 函数签名直读"),
        overlap_note="补齐 labs/ebpf 未覆盖的 fentry 机制；新内核优先 fentry 而非 kprobe。",
        hands_on_tip="注意 fexit 同时能拿到入参和返回值，不再需要用 Map 在入口/出口间传递参数。",
    ),
    Lesson(
        id="tut-04",
        title="Lesson 4: opensnoop（全局变量过滤与 tracepoint）",
        source="tutorial",
        rel_path="src/4-opensnoop",
        runner="eunomia",
        tracks=("foundation",),
        summary="追踪 openat 系统调用，演示如何用 .rodata 全局变量从用户态下发 PID 过滤条件。",
        key_concepts=("const volatile 全局配置", "tracepoint 上下文"),
        overlap_note="与 lab-03 的 target_pid 过滤思路一致，学完 lab-03 可速览。",
    ),
    Lesson(
        id="tut-05",
        title="Lesson 5: uprobe-bashreadline（uprobe 追踪用户态函数）",
        source="tutorial",
        rel_path="src/5-uprobe-bashreadline",
        runner="eunomia",
        tracks=("core", "foundation"),
        summary="通过 uretprobe 挂载 /bin/bash 的 readline()，无侵入捕获用户态函数返回值。",
        key_concepts=("uprobe / uretprobe", "bpf_probe_read_user_str", "ELF 符号解析"),
        overlap_note="labs/ebpf 尚未覆盖 uprobe，强烈建议必做；它是 SSL/MySQL/Go/Rust 追踪的地基。",
        hands_on_tip="另开一个 bash 终端输入几条命令，观察 uretprobe 实时捕获结果。",
    ),
    Lesson(
        id="tut-06",
        title="Lesson 6: sigsnoop（BPF Hash Map 跨事件保存状态）",
        source="tutorial",
        rel_path="src/6-sigsnoop",
        runner="eunomia",
        tracks=("foundation",),
        summary="追踪 kill 系统调用，在 enter/exit 之间通过 BPF_MAP_TYPE_HASH 关联请求与结果。",
        key_concepts=("BPF_MAP_TYPE_HASH", "bpf_map_update_elem", "bpf_map_delete_elem"),
        overlap_note="与 lab-03 / lab-01 的跨事件关联相同，学完 lab-03 可速览。",
    ),
    Lesson(
        id="tut-07",
        title="Lesson 7: execsnoop（Perf Event Array 事件上报）",
        source="tutorial",
        rel_path="src/7-execsnoop",
        runner="eunomia",
        tracks=("foundation",),
        summary="监控进程 exec，使用传统的 Perf Event Array 向用户态上报事件。",
        key_concepts=("BPF_MAP_TYPE_PERF_EVENT_ARRAY", "bpf_perf_event_output"),
        overlap_note="了解历史机制即可；现代项目优先看 tut-08 / lab-03 的 RingBuffer。",
    ),
    Lesson(
        id="tut-08",
        title="Lesson 8: exitsnoop（Ring Buffer 现代事件通道）",
        source="tutorial",
        rel_path="src/8-exitsnoop",
        runner="eunomia",
        tracks=("foundation",),
        summary="监控进程退出事件，改用内存共享、保序且更高效的 Ring Buffer 上报。",
        key_concepts=("BPF_MAP_TYPE_RINGBUF", "bpf_ringbuf_reserve / submit"),
        overlap_note="已集成在 lab-03 中，学完 lab-03 可跳过。",
    ),
    Lesson(
        id="tut-09",
        title="Lesson 9: runqlat（内核态调度延迟直方图）",
        source="tutorial",
        rel_path="src/9-runqlat",
        runner="eunomia",
        tracks=("foundation",),
        summary="追踪 sched_wakeup -> sched_switch 并在内核态直接聚合 log2 延迟直方图。",
        key_concepts=("sched tracepoint", "内核态 log2 直方图", "减少用户态拷贝"),
        overlap_note="原理与 lab-01 Futex Stage 2 及 lab-03 延迟直方图一致。",
    ),
    Lesson(
        id="tut-10",
        title="Lesson 10: hardirqs（硬中断与软中断延迟统计）",
        source="tutorial",
        rel_path="src/10-hardirqs",
        runner="eunomia",
        tracks=("foundation",),
        summary="使用 irq_handler_entry/exit 与 softirq 探针统计系统中断耗时分布。",
        key_concepts=("irq tracepoint", "Per-CPU 统计"),
        overlap_note="补齐中断子系统观测场景。",
    ),
    Lesson(
        id="tut-11",
        title="Lesson 11: bootstrap（原生 libbpf + Skeleton 工程拐点）",
        source="tutorial",
        rel_path="src/11-bootstrap",
        runner="libbpf",
        tracks=("foundation",),
        summary="告别 ecli，使用原生 libbpf + bpftool gen skeleton 编写完整内核态 + 用户态 C 程序。",
        key_concepts=("libbpf", "skeleton (*.skel.h)", "ring_buffer__poll"),
        overlap_note="与 lab-03 高度同构；学完 lab-03 后只需对照目录结构与 Makefile 即可。",
    ),
    # ---- Observability & Application Tracing ----
    Lesson(
        id="tut-12",
        title="Lesson 12: profile（perf_event 定时采样 + 火焰图调用栈）",
        source="tutorial",
        rel_path="src/12-profile",
        runner="libbpf",
        tracks=("observability",),
        summary="通过 perf_event 定时采样捕获内核态与用户态调用栈，理解持续性能剖析器原理。",
        key_concepts=('SEC("perf_event")', "bpf_get_stack", "符号解析"),
        overlap_note="补齐持续 Profiling（如 Parca / OTel eBPF Profiler）的底层机制。",
    ),
    Lesson(
        id="tut-16",
        title="Lesson 16: memleak（uprobe 追踪内存分配与泄漏定位）",
        source="tutorial",
        rel_path="src/16-memleak",
        runner="libbpf",
        tracks=("observability",),
        summary="拦截 malloc/free 并记录调用栈，周期性报告长期未释放的内存热点。",
        key_concepts=("libc uprobe", "alloc/free 生命周期追踪", "stack trace map"),
    ),
    Lesson(
        id="tut-17",
        title="Lesson 17: biopattern（随机 vs 顺序块 I/O 模式统计）",
        source="tutorial",
        rel_path="src/17-biopattern",
        runner="libbpf",
        tracks=("observability",),
        summary="通过 block_rq_issue 统计磁盘随机/顺序访问比例与平均请求大小。",
        key_concepts=("block_rq_issue", "顺序/随机扇区判定"),
        overlap_note="可与 lab-01 的 Page Cache / folio 预读实验联合对照。",
    ),
    Lesson(
        id="tut-30",
        title="Lesson 30: sslsniff（uprobe 无侵入抓取 TLS/HTTPS 明文）",
        source="tutorial",
        rel_path="src/30-sslsniff",
        runner="libbpf",
        tracks=("observability",),
        summary="挂载 OpenSSL/GnuTLS/NSS 的 SSL_read/SSL_write，在加密前/解密后直接捕获明文流量。",
        key_concepts=("OpenSSL uprobe", "无证书零侵入抓包", "现代可观测性核心手法"),
    ),
    Lesson(
        id="tut-31",
        title="Lesson 31: goroutine（追踪 Go 运行时 Goroutine 状态）",
        source="tutorial",
        rel_path="src/31-goroutine",
        runner="libbpf",
        tracks=("observability",),
        summary="对 Go runtime 内部调度函数挂 uprobe，观测 Goroutine 创建、阻塞与切换。",
        key_concepts=("Go ABI", "runtime.casgstatus uprobe"),
    ),
    Lesson(
        id="tut-33",
        title="Lesson 33: funclatency（通用内核/用户态函数耗时直方图）",
        source="tutorial",
        rel_path="src/33-funclatency",
        runner="libbpf",
        tracks=("observability",),
        summary="给任意内核函数或用户态符号挂探针，实时输出延迟分布直方图。",
        key_concepts=("动态挂载 kprobe/uprobe", "延迟直方图"),
    ),
    Lesson(
        id="tut-37",
        title="Lesson 37: uprobe-rust（追踪 Rust 用户态应用）",
        source="tutorial",
        rel_path="src/37-uprobe-rust",
        runner="libbpf",
        tracks=("observability",),
        summary="演示在 Rust 二进制（含符号修饰）上使用 uprobe 做无侵入追踪。",
        key_concepts=("Rust symbol mangling", "uprobe"),
    ),
    Lesson(
        id="tut-39",
        title="Lesson 39: nginx（追踪 Nginx HTTP 请求处理）",
        source="tutorial",
        rel_path="src/39-nginx",
        runner="libbpf",
        tracks=("observability",),
        summary="通过 uprobe 解析 Nginx 内部请求结构体并输出请求级延迟与信息。",
        key_concepts=("用户态结构体偏移解析", "uprobe"),
    ),
    Lesson(
        id="tut-40",
        title="Lesson 40: mysql（无侵入追踪 MySQL SQL 查询耗时）",
        source="tutorial",
        rel_path="src/40-mysql",
        runner="libbpf",
        tracks=("observability",),
        summary="挂载 mysqld dispatch_command uprobe，直接捕获 SQL 语句与执行耗时。",
        key_concepts=("数据库内核观测", "mysqld uprobe", "查询延迟追踪"),
        hands_on_tip="非常适合作为数据库内核工程师做 SQL/RPC 无侵入观测的参考模板。",
    ),
    Lesson(
        id="tut-52",
        title="Lesson 52: fsession-latency（新特性 fsession 追踪慢 vfs_read）",
        source="tutorial",
        rel_path="src/52-fsession-latency",
        runner="libbpf",
        tracks=("observability",),
        summary="使用较新内核的 fsession 机制单函数共享入口/出口状态，高效追踪慢 vfs_read。",
        key_concepts=("fsession", "入口/出口共享 cookie"),
    ),
    # ---- Scheduler (sched_ext) ----
    Lesson(
        id="tut-44",
        title="Lesson 44: scx-simple（官方最小 sched_ext 调度器剖析）",
        source="tutorial",
        rel_path="src/44-scx-simple",
        runner="libbpf",
        tracks=("scheduler",),
        summary="剖析 sched_ext 官方最小参考实现 scx_simple（FIFO / vtime 双模式）。",
        key_concepts=("sched_ext", "vtime 公平调度", "scx_bpf_dsq_insert_vtime"),
        overlap_note="与 lab-02 对照阅读，重点学 vtime 避免低优任务饿死。",
        needs_sched_ext=True,
    ),
    Lesson(
        id="tut-45",
        title="Lesson 45: scx-nest（缓存亲和性优先的 sched_ext 调度器）",
        source="tutorial",
        rel_path="src/45-scx-nest",
        runner="libbpf",
        tracks=("scheduler",),
        summary="通过限制任务集中在高频热核（nest）来提升 CPU cache 命中率与频率。",
        key_concepts=("CPU nest", "缓存亲和性", "多核负载均衡"),
        needs_sched_ext=True,
    ),
    Lesson(
        id="tut-feat-struct-ops",
        title="Feature: struct_ops（用 BPF 扩展内核子系统）",
        source="tutorial",
        rel_path="src/features/struct_ops",
        runner="libbpf",
        tracks=("scheduler", "security-features"),
        summary="深入理解支撑 sched_ext、TCP CC 等可编程内核子系统的通用机制 struct_ops。",
        key_concepts=("BPF_MAP_TYPE_STRUCT_OPS", "BTF 类型校验", "内核函数指针表"),
    ),
    # ---- Networking ----
    Lesson(
        id="tut-13",
        title="Lesson 13: tcpconnlat（TCP 建连延迟统计）",
        source="tutorial",
        rel_path="src/13-tcpconnlat",
        runner="libbpf",
        tracks=("networking",),
        summary="追踪 TCP 主动建连（SYN -> ESTABLISHED）延迟。",
        key_concepts=("tcp_v4_connect", "tcp_rcv_state_process"),
    ),
    Lesson(
        id="tut-14",
        title="Lesson 14: tcpstates（TCP 状态机流转与 RTT 追踪）",
        source="tutorial",
        rel_path="src/14-tcpstates",
        runner="libbpf",
        tracks=("networking",),
        summary="利用 sock:inet_sock_set_state 追踪连接全生命周期状态变迁与持续时间。",
        key_concepts=("inet_sock_set_state", "TCP 状态机"),
        overlap_note="与 lab-04 的 tcp_trace.bt 互补（一个看状态流转，一个看拥塞窗口与重传）。",
    ),
    Lesson(
        id="tut-20",
        title="Lesson 20: tc（TC 流量控制钩子）",
        source="tutorial",
        rel_path="src/20-tc",
        runner="libbpf",
        tracks=("networking",),
        summary="在内核 TC（Traffic Control）ingress/egress 挂载 BPF 过滤器操作 sk_buff。",
        key_concepts=('SEC("tc")', "__sk_buff", "tc ingress/egress"),
    ),
    Lesson(
        id="tut-21",
        title="Lesson 21: xdp（XDP 可编程包处理入门）",
        source="tutorial",
        rel_path="src/21-xdp",
        runner="libbpf",
        tracks=("networking",),
        summary="在网卡驱动入口用 XDP 解析与过滤数据包。",
        key_concepts=("xdp_md", "XDP_DROP / XDP_PASS"),
        overlap_note="与 lab-04 互补，lab-04 额外提供 netns 隔离压测与按源 IP 限速。",
    ),
    Lesson(
        id="tut-23",
        title="Lesson 23: http（Socket Filter + Syscall L7 HTTP 追踪）",
        source="tutorial",
        rel_path="src/23-http",
        runner="libbpf",
        tracks=("networking", "observability"),
        summary="结合 socket filter 与 syscall tracepoint 解析应用层 HTTP 流量。",
        key_concepts=("L7 协议解析", "socket filter"),
    ),
    Lesson(
        id="tut-29",
        title="Lesson 29: sockops（Socket 层旁路转发加速）",
        source="tutorial",
        rel_path="src/29-sockops",
        runner="libbpf",
        tracks=("networking",),
        summary="使用 sockops + sk_msg + sockhash 绕过本机 TCP/IP 协议栈直接转发（Cilium 核心加速技术）。",
        key_concepts=("sockops", "BPF_MAP_TYPE_SOCKHASH", "bpf_msg_redirect_hash"),
    ),
    Lesson(
        id="tut-41",
        title="Lesson 41: xdp-tcpdump（基于 XDP 的高性能抓包）",
        source="tutorial",
        rel_path="src/41-xdp-tcpdump",
        runner="libbpf",
        tracks=("networking",),
        summary="用 XDP + RingBuffer 在协议栈入口捕获 TCP 包信息。",
        key_concepts=("XDP + RingBuf", "包解析"),
    ),
    Lesson(
        id="tut-42",
        title="Lesson 42: xdp-loadbalancer（XDP 四层负载均衡器）",
        source="tutorial",
        rel_path="src/42-xdp-loadbalancer",
        runner="libbpf",
        tracks=("networking",),
        summary="用 XDP 修改包头与校验和并通过 XDP_TX 转发，理解 Katran 类 L4 LB 原理。",
        key_concepts=("XDP_TX", "IP/TCP 校验和重算", "L4 负载均衡"),
    ),
    Lesson(
        id="tut-50",
        title="Lesson 50: tcx（现代可组合 TCX Link 流量控制）",
        source="tutorial",
        rel_path="src/50-tcx",
        runner="libbpf",
        tracks=("networking",),
        summary="使用 Linux 6.6+ 的 tcx bpf_link 替代传统 netlink tc filter，支持有序链式组合。",
        key_concepts=("TCX", "bpf_link", "多程序安全编排"),
    ),
    Lesson(
        id="tut-53",
        title="Lesson 53: egress-pacer（BPF Qdisc 可编程出口整形）",
        source="tutorial",
        rel_path="src/53-egress-pacer",
        runner="libbpf",
        tracks=("networking",),
        summary="使用现代内核 BPF Qdisc（struct_ops）编写可编程发包速率整形器。",
        key_concepts=("BPF Qdisc", "struct_ops", "网络出口限速"),
    ),
    # ---- Security & Modern Kernel Features ----
    Lesson(
        id="tut-19",
        title="Lesson 19: lsm-connect（LSM 内核安全拦截策略）",
        source="tutorial",
        rel_path="src/19-lsm-connect",
        runner="libbpf",
        tracks=("core", "security-features"),
        summary="挂载 LSM socket_connect 钩子在内核态阻断特定外联，补齐 eBPF 安全控制面。",
        key_concepts=('SEC("lsm/...")', "CONFIG_BPF_LSM", "运行时安全防御"),
        hands_on_tip="确认内核启动参数 lsm= 包含 bpf（检查 /sys/kernel/security/lsm）。",
    ),
    Lesson(
        id="tut-24",
        title="Lesson 24: hide（eBPF 修改系统调用返回数据的风险剖析）",
        source="tutorial",
        rel_path="src/24-hide",
        runner="libbpf",
        tracks=("security-features",),
        summary="演示 bpf_probe_write_user 篡改目录读取结果，理解 eBPF rootkit 攻防原理。",
        key_concepts=("bpf_probe_write_user", "安全审计意识"),
        caution="仅限隔离实验机教学验证，切勿在生产环境运行。",
    ),
    Lesson(
        id="tut-25",
        title="Lesson 25: signal（使用 bpf_send_signal 主动终止恶意进程）",
        source="tutorial",
        rel_path="src/25-signal",
        runner="libbpf",
        tracks=("security-features",),
        summary="在探针命中策略时直接调用 bpf_send_signal 向目标进程发信号（Tetragon 常用能力）。",
        key_concepts=("bpf_send_signal", "主动响应防御"),
        caution="会在命中规则时向目标进程发信号，请在受控测试进程上验证。",
    ),
    Lesson(
        id="tut-28",
        title="Lesson 28: detach（BPF 程序生命周期与 Pinning）",
        source="tutorial",
        rel_path="src/28-detach",
        runner="libbpf",
        tracks=("security-features",),
        summary="演示通过 bpffs pinning 让 eBPF 程序在用户态加载进程退出后持续驻留内核。",
        key_concepts=("bpffs pinning", "bpf_link 生命周期"),
    ),
    Lesson(
        id="tut-35",
        title="Lesson 35: user-ringbuf（用户态向内核异步传数据）",
        source="tutorial",
        rel_path="src/35-user-ringbuf",
        runner="libbpf",
        tracks=("security-features",),
        summary="使用 BPF_MAP_TYPE_USER_RINGBUF 实现与常规 RingBuf 相反方向的异步投递。",
        key_concepts=("USER_RINGBUF", "bpf_user_ringbuf_drain"),
    ),
    Lesson(
        id="tut-38",
        title="Lesson 38: btf-uprobe（用户态 CO-RE 结构体解析）",
        source="tutorial",
        rel_path="src/38-btf-uprobe",
        runner="libbpf",
        tracks=("security-features", "observability"),
        summary="把 BTF/CO-RE 能力扩展到用户态二进制结构体读取，降低跨版本偏移维护成本。",
        key_concepts=("用户态 BTF", "uprobe CO-RE"),
    ),
    Lesson(
        id="tut-43",
        title="Lesson 43: kfuncs（通过内核模块扩展自定义 kfunc）",
        source="tutorial",
        rel_path="src/43-kfuncs",
        runner="libbpf",
        tracks=("security-features",),
        summary="学习现代内核用 kfunc 替代新增 BPF helper 的扩展机制。",
        key_concepts=("kfunc", "BTF_KFUNCS", "内核可扩展性"),
    ),
    Lesson(
        id="tut-feat-dynptr",
        title="Feature: dynptr（动态指针处理变长数据）",
        source="tutorial",
        rel_path="src/features/dynptr",
        runner="libbpf",
        tracks=("security-features",),
        summary="使用 BPF dynptr 安全操作变长切片、ringbuf 和 skb/xdp 数据，减少手写边界体操。",
        key_concepts=("bpf_dynptr", "变长数据安全访问"),
    ),
    Lesson(
        id="tut-feat-arena",
        title="Feature: bpf_arena（内核与用户态零拷贝共享内存）",
        source="tutorial",
        rel_path="src/features/bpf_arena",
        runner="libbpf",
        tracks=("security-features",),
        summary="Linux 6.9+ BPF Arena：允许 BPF 程序与用户态共享稀疏虚拟地址空间与复杂数据结构。",
        key_concepts=("BPF_MAP_TYPE_ARENA", "零拷贝共享数据结构"),
    ),
    Lesson(
        id="tut-feat-wq",
        title="Feature: bpf_wq（BPF 异步可睡眠工作队列）",
        source="tutorial",
        rel_path="src/features/bpf_wq",
        runner="libbpf",
        tracks=("security-features",),
        summary="使用 BPF workqueue 把耗时/可睡眠操作从原子热路径异步卸载出去。",
        key_concepts=("bpf_wq", "sleepable BPF callback"),
    ),
)

LESSON_BY_ID: dict[str, Lesson] = {lesson.id: lesson for lesson in LESSONS}

TRACKS: tuple[Track, ...] = (
    Track(
        id="core",
        name="双仓融合推荐主线（最省时间，8 步打通全栈）",
        description="以 labs/ebpf 4 组纵深实验为骨架，精准穿插 tutorial 的 kprobe/fentry/uprobe/LSM 补齐盲区。",
        lesson_ids=("lab-01", "lab-03", "tut-02", "tut-03", "tut-05", "lab-02", "lab-04", "tut-19"),
    ),
    Track(
        id="foundation",
        name="bpf-developer-tutorial 原味地基（Lesson 1–11）",
        description="按教程原顺序体验 ecc/ecli 入门到 libbpf Skeleton 转折课（已做 lab-03 可跳读重合课）。",
        lesson_ids=(
            "tut-01",
            "tut-02",
            "tut-03",
            "tut-04",
            "tut-05",
            "tut-06",
            "tut-07",
            "tut-08",
            "tut-09",
            "tut-10",
            "tut-11",
        ),
    ),
    Track(
        id="observability",
        name="可观测性、Profiling 与应用/数据库追踪",
        description="覆盖 Page Cache/Futex、JIT 透视、火焰图采样、memleak、TLS 明文抓包及 MySQL/Go/Rust 追踪。",
        lesson_ids=(
            "lab-01",
            "lab-03-pipeline",
            "tut-12",
            "tut-16",
            "tut-17",
            "tut-30",
            "tut-33",
            "tut-31",
            "tut-37",
            "tut-39",
            "tut-40",
            "tut-52",
        ),
    ),
    Track(
        id="scheduler",
        name="Linux 6.12+/7.0 sched_ext 可编程调度器专题",
        description="从双 DSQ + 抢占消融与 Watchdog 自救，延伸到官方 scx_simple / scx_nest 与 struct_ops。",
        lesson_ids=("lab-02", "tut-44", "tut-45", "tut-feat-struct-ops"),
    ),
    Track(
        id="networking",
        name="网络数据面：TCP 观测、TC/TCX、Sockops 与 XDP",
        description="覆盖 TCP 建连/状态/拥塞、隔离 netns XDP 限速丢包、Sockops 旁路加速与 L4 负载均衡。",
        lesson_ids=(
            "lab-04",
            "tut-13",
            "tut-14",
            "tut-20",
            "tut-21",
            "tut-23",
            "tut-29",
            "tut-41",
            "tut-42",
            "tut-50",
            "tut-53",
        ),
    ),
    Track(
        id="security-features",
        name="内核安全（LSM）与现代 eBPF 前沿特性",
        description="涵盖 LSM 拦截、安全攻防意识、bpffs pinning 以及 user_ringbuf / dynptr / arena / wq / kfuncs。",
        lesson_ids=(
            "tut-19",
            "tut-24",
            "tut-25",
            "tut-28",
            "tut-35",
            "tut-38",
            "tut-43",
            "tut-feat-dynptr",
            "tut-feat-arena",
            "tut-feat-wq",
        ),
    ),
)

TRACK_BY_ID: dict[str, Track] = {track.id: track for track in TRACKS}


def resolve_tutorial_dir(cli_dir: str | None) -> Path:
    """Resolve the local checkout directory for bpf-developer-tutorial."""
    if cli_dir:
        return Path(cli_dir).expanduser().resolve()
    env_dir = os.environ.get("EBPF_TUTORIAL_DIR")
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    return DEFAULT_TUTORIAL_DIR


def resolve_progress_file(cli_path: str | None) -> Path:
    if cli_path:
        return Path(cli_path).expanduser().resolve()
    env_path = os.environ.get("EBPF_PROGRESS_FILE")
    if env_path:
        return Path(env_path).expanduser().resolve()
    return DEFAULT_PROGRESS_FILE


def load_progress(path: Path) -> dict[str, dict[str, str]]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    completed = data.get("completed", {})
    return completed if isinstance(completed, dict) else {}


def save_progress(path: Path, completed: dict[str, dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "completed": completed,
    }
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def format_cmd(cmd: Iterable[str]) -> str:
    return " ".join(shlex.quote(part) for part in cmd)


def run_step(cmd: list[str], cwd: Path, dry_run: bool) -> int:
    print(f"$ (cd {cwd} && {format_cmd(cmd)})")
    if dry_run:
        return 0
    proc = subprocess.run(cmd, cwd=str(cwd), check=False)
    return proc.returncode


def find_tool(name: str, extra_dirs: Iterable[Path] = ()) -> Path | None:
    for directory in extra_dirs:
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    found = shutil.which(name)
    return Path(found) if found else None


def detect_lesson_dir(lesson: Lesson, tutorial_dir: Path) -> Path:
    if lesson.source == "local":
        return EBPF_ROOT / lesson.rel_path
    return tutorial_dir / lesson.rel_path


def find_tutorial_bpf_source(lesson_dir: Path) -> Path | None:
    """Pick the primary *.bpf.c source inside an eunomia lesson directory."""
    if not lesson_dir.is_dir():
        return None
    candidates = sorted(lesson_dir.glob("*.bpf.c"))
    if not candidates:
        return None
    for preferred in ("minimal.bpf.c",):
        for candidate in candidates:
            if candidate.name == preferred:
                return candidate
    return candidates[0]


def detect_libbpf_binary(lesson_dir: Path) -> Path | None:
    """Best-effort detection of a compiled binary in a libbpf lesson directory."""
    if not lesson_dir.is_dir():
        return None
    skip_names = {"Makefile", "README.md", "README.zh.md"}
    executables: list[Path] = []
    for entry in sorted(lesson_dir.iterdir()):
        if not entry.is_file() or entry.name in skip_names:
            continue
        if entry.suffix in {".c", ".h", ".o", ".sh", ".py", ".md", ".json", ".bt"}:
            continue
        if os.access(entry, os.X_OK):
            executables.append(entry)
    if len(executables) == 1:
        return executables[0]
    dir_slug = lesson_dir.name.split("-", 1)[-1]
    for exe in executables:
        if exe.name == dir_slug or exe.name.replace("-", "_") == dir_slug.replace("-", "_"):
            return exe
    return executables[0] if executables else None


def cmd_doctor(args: argparse.Namespace) -> int:
    tutorial_dir = resolve_tutorial_dir(args.tutorial_dir)
    sys_name = platform.system()
    release = platform.release()
    arch = platform.machine()

    print("=== eBPF 学习环境体检 (labs/ebpf + bpf-developer-tutorial) ===")
    print(f"OS / Kernel : {sys_name} {release} ({arch})")
    print(f"labs/ebpf   : {EBPF_ROOT}")
    print(
        f"Tutorial Dir: {tutorial_dir} ({'已就绪' if (tutorial_dir / 'src').is_dir() else '未克隆'})"
    )

    if sys_name != "Linux":
        print("\n[提示] 当前为非 Linux 主机（如 macOS）：")
        print("  - 本地可执行 tracks / list / info / status / next / --dry-run。")
        print("  - 实际编译与运行内核探针请在 Linux 6.12+/7.0 主机（如 a2）上执行。")
        return 0

    print("\n--- 内核能力 ---")
    btf_path = Path("/sys/kernel/btf/vmlinux")
    scx_path = Path("/sys/kernel/sched_ext")
    lsm_path = Path("/sys/kernel/security/lsm")
    tracefs_ok = Path("/sys/kernel/tracing").is_dir() or Path("/sys/kernel/debug/tracing").is_dir()

    checks = [
        (
            "BTF (/sys/kernel/btf/vmlinux)",
            btf_path.is_file(),
            f"{btf_path.stat().st_size // 1024} KiB" if btf_path.is_file() else "缺失",
        ),
        (
            "sched_ext (/sys/kernel/sched_ext)",
            scx_path.is_dir(),
            "已开启（可跑 lab-02 / tut-44 / tut-45）" if scx_path.is_dir() else "未开启",
        ),
        ("tracefs", tracefs_ok, "可用" if tracefs_ok else "未挂载"),
        (
            "BPF LSM",
            lsm_path.is_file() and "bpf" in lsm_path.read_text(errors="ignore"),
            lsm_path.read_text(errors="ignore").strip() if lsm_path.is_file() else "未知",
        ),
    ]
    for label, ok, detail in checks:
        mark = "OK  " if ok else "WARN"
        print(f"  [{mark}] {label}: {detail}")

    # Check /var/tmp backing filesystem for lab-01.
    df_proc = subprocess.run(
        ["df", "-T", "/var/tmp"], capture_output=True, text=True, check=False, timeout=10
    )
    if df_proc.returncode == 0:
        lines = df_proc.stdout.strip().splitlines()
        if len(lines) >= 2:
            fs_type = lines[-1].split()[1]
            mark = "OK  " if fs_type != "tmpfs" else "WARN"
            print(f"  [{mark}] /var/tmp 文件系统: {fs_type}（lab-01 需非 tmpfs 块设备）")

    print("\n--- 工具链 ---")
    extra_bins = (DEFAULT_BIN_DIR, Path.home())
    required_tools = (
        "clang",
        "llvm-strip",
        "gcc",
        "make",
        "bpftool",
        "bpftrace",
        "ip",
        "tc",
        "git",
        "pkg-config",
    )
    missing_core: list[str] = []
    for tool in required_tools:
        found = find_tool(tool)
        if found:
            print(f"  [OK  ] {tool:<12} -> {found}")
        else:
            print(f"  [MISS] {tool:<12} -> 未安装")
            missing_core.append(tool)

    # Check libbpf via pkg-config.
    libbpf_ok = False
    if find_tool("pkg-config"):
        pc = subprocess.run(
            ["pkg-config", "--modversion", "libbpf"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        )
        if pc.returncode == 0:
            libbpf_ok = True
            print(f"  [OK  ] {'libbpf':<12} -> {pc.stdout.strip()}")
        else:
            print(f"  [MISS] {'libbpf':<12} -> 缺少 libbpf-dev")
    else:
        print(f"  [WARN] {'libbpf':<12} -> 无法检查（缺 pkg-config）")

    print("\n--- 可选工具（仅 tutorial Lesson 1-10 需要） ---")
    for tool in ("ecc", "ecli"):
        found = find_tool(tool, extra_bins)
        mark = "OK  " if found else "INFO"
        detail = str(found) if found else "未安装（可用 bootstrap --with-eunomia 下载）"
        print(f"  [{mark}] {tool:<12} -> {detail}")

    print("\n--- 下一步建议 ---")
    if missing_core or not libbpf_ok:
        print("  1. 安装缺失依赖: ./scripts/learn.py bootstrap --install-deps")
    if not (tutorial_dir / "src").is_dir():
        print("  2. 克隆教程（默认 Gitee 镜像）: ./scripts/learn.py bootstrap")
    if not (EBPF_ROOT / "common" / "vmlinux.h").is_file():
        print("  3. 生成 common/vmlinux.h: make -C labs/ebpf vmlinux")
    print("  4. 查看推荐路线并开始下一课: ./scripts/learn.py next")
    return 0


def cmd_bootstrap(args: argparse.Namespace) -> int:
    tutorial_dir = resolve_tutorial_dir(args.tutorial_dir)
    repo_url = REPO_URLS[args.source]
    is_linux = platform.system() == "Linux"

    if args.install_deps:
        if not is_linux and not args.dry_run:
            print(
                "error: --install-deps 仅支持在 Ubuntu/Debian Linux 上执行（可用 --dry-run 预览）。",
                file=sys.stderr,
            )
            return 1
        apt_cmd = [
            "sudo",
            "apt-get",
            "install",
            "-y",
            "bpftrace",
            "clang",
            "llvm",
            "libbpf-dev",
            "libelf-dev",
            "zlib1g-dev",
            "pkg-config",
            "iproute2",
            "gcc",
            "make",
        ]
        rc = run_step(["sudo", "apt-get", "update"], EBPF_ROOT, args.dry_run)
        if rc != 0:
            return rc
        rc = run_step(apt_cmd, EBPF_ROOT, args.dry_run)
        if rc != 0:
            return rc

    if not args.skip_clone:
        if (tutorial_dir / ".git").exists():
            print(f"[INFO] 教程目录已存在，更新子模块: {tutorial_dir}")
            rc = run_step(
                ["git", "submodule", "update", "--init", "--recursive"], tutorial_dir, args.dry_run
            )
            if rc != 0:
                return rc
        else:
            if not args.dry_run:
                tutorial_dir.parent.mkdir(parents=True, exist_ok=True)
            clone_cmd = ["git", "clone", "--depth", "1", repo_url, str(tutorial_dir)]
            rc = run_step(clone_cmd, EBPF_ROOT, args.dry_run)
            if rc != 0:
                return rc
            rc = run_step(
                ["git", "submodule", "update", "--init", "--recursive", "--depth", "1"],
                tutorial_dir,
                args.dry_run,
            )
            if rc != 0:
                return rc

    if args.with_eunomia:
        if not is_linux and not args.dry_run:
            print(
                "error: 预编译 ecc/ecli 为 Linux 二进制，请在 Linux 主机执行（或加 --dry-run 预览）。",
                file=sys.stderr,
            )
            return 1
        if not args.dry_run:
            DEFAULT_BIN_DIR.mkdir(parents=True, exist_ok=True)
        for name, url in EUNOMIA_URLS.items():
            dest = DEFAULT_BIN_DIR / name
            rc = run_step(["curl", "-fSL", url, "-o", str(dest)], EBPF_ROOT, args.dry_run)
            if rc != 0:
                return rc
            rc = run_step(["chmod", "+x", str(dest)], EBPF_ROOT, args.dry_run)
            if rc != 0:
                return rc

    print(
        "\n[完成] 可运行 `./scripts/learn.py doctor` 检查环境，或 `./scripts/learn.py next` 开始学习。"
    )
    return 0


def cmd_tracks(args: argparse.Namespace) -> int:
    progress = load_progress(resolve_progress_file(args.progress_file))
    print("=== eBPF 学习路线（labs/ebpf + bpf-developer-tutorial） ===\n")
    for track in TRACKS:
        done_count = sum(1 for lid in track.lesson_ids if lid in progress)
        total = len(track.lesson_ids)
        print(f"[{track.id}] {track.name} ({done_count}/{total})")
        print(f"  {track.description}")
        print(f"  步骤: {' -> '.join(track.lesson_ids)}\n")
    print("提示: 用 `./scripts/learn.py list --track core` 查看某路线详情。")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    progress = load_progress(resolve_progress_file(args.progress_file))
    if args.track:
        track = TRACK_BY_ID.get(args.track)
        if not track:
            print(
                f"error: 未知路线 '{args.track}'，可选: {', '.join(TRACK_BY_ID)}", file=sys.stderr
            )
            return 1
        lesson_list = [LESSON_BY_ID[lid] for lid in track.lesson_ids]
        print(f"=== 路线 [{track.id}]: {track.name} ===\n")
    else:
        lesson_list = list(LESSONS)
        print("=== 全部课程目录 ===\n")

    for lesson in lesson_list:
        mark = "[x]" if lesson.id in progress else "[ ]"
        tag = "LOCAL" if lesson.source == "local" else lesson.runner.upper()
        scx = " [sched_ext]" if lesson.needs_sched_ext else ""
        print(f"{mark} {lesson.id:<20} ({tag:<10}) {lesson.title}{scx}")
        if args.verbose:
            print(f"      路径: {lesson.rel_path}")
            print(f"      简介: {lesson.summary}")
            if lesson.overlap_note:
                print(f"      对照: {lesson.overlap_note}")
    return 0


def cmd_info(args: argparse.Namespace) -> int:
    lesson = LESSON_BY_ID.get(args.lesson_id)
    if not lesson:
        print(
            f"error: 未知课程 '{args.lesson_id}'，可用 `./scripts/learn.py list` 查看全部 ID。",
            file=sys.stderr,
        )
        return 1
    tutorial_dir = resolve_tutorial_dir(args.tutorial_dir)
    progress = load_progress(resolve_progress_file(args.progress_file))
    lesson_dir = detect_lesson_dir(lesson, tutorial_dir)

    status_str = "已完成" if lesson.id in progress else "未完成"
    print(f"=== {lesson.id}: {lesson.title} ===")
    print(f"状态      : {status_str}")
    print(f"来源/模式 : {lesson.source} / {lesson.runner}")
    print(f"所属路线  : {', '.join(lesson.tracks)}")
    print(f"目录路径  : {lesson_dir} ({'存在' if lesson_dir.is_dir() else '尚未就绪'})")
    print(f"核心内容  : {lesson.summary}")
    print(f"关键概念  : {', '.join(lesson.key_concepts)}")
    if lesson.overlap_note:
        print(f"双仓对照  : {lesson.overlap_note}")
    if lesson.hands_on_tip:
        print(f"动手建议  : {lesson.hands_on_tip}")
    if lesson.caution:
        print(f"安全提示  : {lesson.caution}")

    readme_zh = lesson_dir / "README.zh.md"
    readme_en = lesson_dir / "README.md"
    if readme_zh.is_file():
        print(f"中文文档  : {readme_zh}")
    elif readme_en.is_file():
        print(f"说明文档  : {readme_en}")

    print("\n推荐命令:")
    print(f"  预览步骤: ./scripts/learn.py run {lesson.id} --dry-run")
    print(f"  编译课程: ./scripts/learn.py build {lesson.id}")
    print(f"  运行课程: ./scripts/learn.py run {lesson.id}")
    print(f"  学完打卡: ./scripts/learn.py done {lesson.id}")
    return 0


def ensure_linux_or_dry_run(dry_run: bool) -> bool:
    if platform.system() != "Linux" and not dry_run:
        print(
            "error: 编译和运行 eBPF 程序需要 Linux 环境；当前主机可加 --dry-run 预览命令。",
            file=sys.stderr,
        )
        return False
    return True


def build_lesson(lesson: Lesson, tutorial_dir: Path, dry_run: bool) -> int:
    if not ensure_linux_or_dry_run(dry_run):
        return 1
    lesson_dir = detect_lesson_dir(lesson, tutorial_dir)
    if lesson.source == "tutorial" and not lesson_dir.is_dir() and not dry_run:
        print(
            f"error: 未找到教程目录 {lesson_dir}，请先运行 `./scripts/learn.py bootstrap`。",
            file=sys.stderr,
        )
        return 1

    if lesson.runner in ("local_make", "local_cmd"):
        if lesson.id != "lab-01":
            rc = run_step(["make", "vmlinux"], EBPF_ROOT, dry_run)
            if rc != 0:
                return rc
        return run_step(["make", "-C", lesson.rel_path, "all"], EBPF_ROOT, dry_run)

    if lesson.runner == "libbpf":
        return run_step(["make"], lesson_dir, dry_run)

    if lesson.runner == "eunomia":
        ecc = find_tool("ecc", (DEFAULT_BIN_DIR, Path.home()))
        ecc_cmd = str(ecc) if ecc else str(DEFAULT_BIN_DIR / "ecc")
        if not ecc and not dry_run:
            print(
                "error: 未找到 ecc，请运行 `./scripts/learn.py bootstrap --skip-clone --with-eunomia`。",
                file=sys.stderr,
            )
            return 1
        src_file = find_tutorial_bpf_source(lesson_dir)
        src_name = src_file.name if src_file else "<lesson>.bpf.c"
        if not src_file and not dry_run:
            print(f"error: 在 {lesson_dir} 下未找到 *.bpf.c 源文件。", file=sys.stderr)
            return 1
        return run_step([ecc_cmd, src_name], lesson_dir, dry_run)

    print(f"[INFO] 课程 {lesson.id} 为手动阅读/自定义编译模式，目录: {lesson_dir}")
    return 0


def cmd_build(args: argparse.Namespace) -> int:
    lesson = LESSON_BY_ID.get(args.lesson_id)
    if not lesson:
        print(f"error: 未知课程 '{args.lesson_id}'。", file=sys.stderr)
        return 1
    tutorial_dir = resolve_tutorial_dir(args.tutorial_dir)
    return build_lesson(lesson, tutorial_dir, args.dry_run)


def cmd_run(args: argparse.Namespace) -> int:
    lesson = LESSON_BY_ID.get(args.lesson_id)
    if not lesson:
        print(f"error: 未知课程 '{args.lesson_id}'。", file=sys.stderr)
        return 1
    if not ensure_linux_or_dry_run(args.dry_run):
        return 1

    tutorial_dir = resolve_tutorial_dir(args.tutorial_dir)
    lesson_dir = detect_lesson_dir(lesson, tutorial_dir)

    if (
        lesson.needs_sched_ext
        and platform.system() == "Linux"
        and not Path("/sys/kernel/sched_ext").is_dir()
        and not args.dry_run
    ):
        print(
            "error: 当前内核未开启 CONFIG_SCHED_CLASS_EXT（缺少 /sys/kernel/sched_ext）。",
            file=sys.stderr,
        )
        return 1

    if lesson.caution and not args.yes and not args.dry_run:
        print(f"[安全提示] {lesson.caution}")
        print(
            f"请确认已在隔离测试机上运行，然后重新执行并附带 `--yes`：./scripts/learn.py run {lesson.id} --yes"
        )
        return 2

    if lesson.runner == "local_make":
        return run_step(["make", lesson.make_target], EBPF_ROOT, args.dry_run)

    if lesson.runner == "local_cmd":
        rc = build_lesson(lesson, tutorial_dir, args.dry_run)
        if rc != 0:
            return rc
        return run_step(list(lesson.local_cmd) + args.extra, lesson_dir, args.dry_run)

    if lesson.runner == "eunomia":
        rc = build_lesson(lesson, tutorial_dir, args.dry_run)
        if rc != 0:
            return rc
        ecli = find_tool("ecli", (DEFAULT_BIN_DIR, Path.home()))
        ecli_cmd = str(ecli) if ecli else str(DEFAULT_BIN_DIR / "ecli")
        if not ecli and not args.dry_run:
            print(
                "error: 未找到 ecli，请运行 `./scripts/learn.py bootstrap --skip-clone --with-eunomia`。",
                file=sys.stderr,
            )
            return 1
        if lesson.hands_on_tip:
            print(f"[提示] {lesson.hands_on_tip}")
        return run_step(
            ["sudo", ecli_cmd, "run", "package.json"] + args.extra, lesson_dir, args.dry_run
        )

    if lesson.runner == "libbpf":
        rc = build_lesson(lesson, tutorial_dir, args.dry_run)
        if rc != 0:
            return rc
        if args.dry_run:
            target_bin = f"./{lesson_dir.name.split('-', 1)[-1]}"
            print(f"$ (cd {lesson_dir} && sudo {target_bin} {format_cmd(args.extra)})".rstrip())
            print(
                "[提示] 实际二进制文件名以该课程 Makefile 编译产物为准，可先读该目录 README.zh.md。"
            )
            return 0
        binary = detect_libbpf_binary(lesson_dir)
        if not binary:
            print(
                f"[INFO] 编译完成，但未自动识别单一可执行文件，请检查 {lesson_dir} 目录及 README.zh.md。"
            )
            return 0
        return run_step(["sudo", f"./{binary.name}"] + args.extra, lesson_dir, args.dry_run)

    print(f"[INFO] 请按 {lesson_dir}/README.zh.md 手动运行。")
    return 0


def cmd_mark(args: argparse.Namespace, done: bool) -> int:
    lesson = LESSON_BY_ID.get(args.lesson_id)
    if not lesson:
        print(f"error: 未知课程 '{args.lesson_id}'。", file=sys.stderr)
        return 1
    progress_file = resolve_progress_file(args.progress_file)
    completed = load_progress(progress_file)
    if done:
        completed[lesson.id] = {
            "completed_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "note": args.note or "",
        }
        save_progress(progress_file, completed)
        print(f"[OK] 已打卡完成: {lesson.id} ({lesson.title})")
    else:
        if lesson.id in completed:
            completed.pop(lesson.id)
            save_progress(progress_file, completed)
            print(f"[OK] 已取消完成状态: {lesson.id}")
        else:
            print(f"[INFO] {lesson.id} 当前未标记完成。")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    progress_file = resolve_progress_file(args.progress_file)
    completed = load_progress(progress_file)
    print(f"=== eBPF 学习进度 ({len(completed)}/{len(LESSONS)} 门课) ===")
    print(f"记录文件: {progress_file}\n")
    for track in TRACKS:
        done = sum(1 for lid in track.lesson_ids if lid in completed)
        total = len(track.lesson_ids)
        bar_len = 16
        filled = round(bar_len * done / total) if total else 0
        bar = "#" * filled + "-" * (bar_len - filled)
        print(f"  {track.id:<18} [{bar}] {done:>2}/{total:<2}  {track.name}")
    if completed:
        print("\n已完成:")
        for lid, meta in sorted(completed.items()):
            title = LESSON_BY_ID[lid].title if lid in LESSON_BY_ID else lid
            note = f" | 笔记: {meta.get('note')}" if meta.get("note") else ""
            print(f"  - {lid:<18} {title}{note}")
    return 0


def cmd_next(args: argparse.Namespace) -> int:
    track = TRACK_BY_ID.get(args.track)
    if not track:
        print(f"error: 未知路线 '{args.track}'，可选: {', '.join(TRACK_BY_ID)}", file=sys.stderr)
        return 1
    completed = load_progress(resolve_progress_file(args.progress_file))
    for idx, lid in enumerate(track.lesson_ids, start=1):
        if lid not in completed:
            lesson = LESSON_BY_ID[lid]
            print(f"=== 路线 [{track.id}] 下一课 ({idx}/{len(track.lesson_ids)}) ===")
            print(f"课程 ID  : {lesson.id}")
            print(f"标题     : {lesson.title}")
            print(f"目标     : {lesson.summary}")
            print(f"关键概念 : {', '.join(lesson.key_concepts)}")
            if lesson.overlap_note:
                print(f"双仓对照 : {lesson.overlap_note}")
            if lesson.hands_on_tip:
                print(f"动手建议 : {lesson.hands_on_tip}")
            print("\n执行命令:")
            print(f"  ./scripts/learn.py info {lesson.id}")
            print(f"  ./scripts/learn.py run {lesson.id}")
            print(f"  ./scripts/learn.py done {lesson.id}")
            return 0

    print(f"[恭喜] 路线 [{track.id}] ({track.name}) 已全部完成！")
    print("可切换到其他专题路线，例如 `./scripts/learn.py next --track observability`。")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="learn.py",
        description="labs/ebpf + bpf-developer-tutorial 融合学习助手",
    )
    parser.add_argument(
        "--tutorial-dir",
        help="bpf-developer-tutorial 本地目录（默认 labs/ebpf/.tutorial/bpf-developer-tutorial 或 $EBPF_TUTORIAL_DIR）",
    )
    parser.add_argument(
        "--progress-file",
        help="学习进度 JSON 文件路径（默认 labs/ebpf/.tutorial/progress.json 或 $EBPF_PROGRESS_FILE）",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="检查内核 BTF/sched_ext/工具链与教程目录状态")

    p_boot = sub.add_parser(
        "bootstrap", help="克隆 bpf-developer-tutorial（默认 Gitee）并可选安装依赖与 ecc/ecli"
    )
    p_boot.add_argument(
        "--source", choices=("gitee", "github"), default="gitee", help="克隆源（默认 gitee）"
    )
    p_boot.add_argument(
        "--install-deps", action="store_true", help="在 Ubuntu/Debian 上 apt 安装所需编译依赖"
    )
    p_boot.add_argument(
        "--with-eunomia", action="store_true", help="下载 ecc 与 ecli（仅 Lesson 1-10 需要）"
    )
    p_boot.add_argument("--skip-clone", action="store_true", help="跳过克隆/更新教程仓库")
    p_boot.add_argument("--dry-run", action="store_true", help="仅打印将执行的命令，不实际修改系统")

    sub.add_parser("tracks", help="列出所有推荐学习路线")

    p_list = sub.add_parser("list", help="列出全部或指定路线的课程")
    p_list.add_argument(
        "--track",
        help="按路线过滤（如 core / foundation / observability / scheduler / networking）",
    )
    p_list.add_argument("-v", "--verbose", action="store_true", help="显示路径、简介与双仓对照说明")

    p_info = sub.add_parser("info", help="查看单节课程详情、文档路径与动手建议")
    p_info.add_argument("lesson_id", help="课程 ID（如 lab-01 / lab-03 / tut-03 / tut-30）")

    p_build = sub.add_parser("build", help="编译指定课程")
    p_build.add_argument("lesson_id", help="课程 ID")
    p_build.add_argument("--dry-run", action="store_true", help="仅打印构建命令")

    p_run = sub.add_parser("run", help="编译并运行指定课程")
    p_run.add_argument("lesson_id", help="课程 ID")
    p_run.add_argument("--dry-run", action="store_true", help="仅打印运行命令")
    p_run.add_argument("--yes", action="store_true", help="确认运行带安全提示的实验")
    p_run.add_argument("extra", nargs="*", help="透传给目标程序的额外参数（用 -- 分隔）")

    p_done = sub.add_parser("done", help="标记课程已完成")
    p_done.add_argument("lesson_id", help="课程 ID")
    p_done.add_argument("--note", default="", help="可选学习笔记/收获摘要")

    p_undone = sub.add_parser("undone", help="取消课程完成标记")
    p_undone.add_argument("lesson_id", help="课程 ID")

    sub.add_parser("status", help="查看各路线学习进度")

    p_next = sub.add_parser("next", help="推荐当前路线的下一节未完成课程")
    p_next.add_argument("--track", default="core", help="路线 ID（默认 core）")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    dispatch = {
        "doctor": cmd_doctor,
        "bootstrap": cmd_bootstrap,
        "tracks": cmd_tracks,
        "list": cmd_list,
        "info": cmd_info,
        "build": cmd_build,
        "run": cmd_run,
        "done": lambda a: cmd_mark(a, done=True),
        "undone": lambda a: cmd_mark(a, done=False),
        "status": cmd_status,
        "next": cmd_next,
    }
    return dispatch[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
