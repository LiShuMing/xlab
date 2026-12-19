#pragma once

/*
 * 并行计数器统一接口契约（编译期静态链接 impl/ 下的实现文件，避免间接调用污染快路径）。
 *
 * 生命周期约束：
 *   1. 单线程阶段调用 counter_global_init() 初始化全局状态；
 *   2. 每个工作线程在调用 counter_add/sub 前必须先以唯一 tid ∈ [0, MAX_THREADS)
 *      调用 counter_thread_register(tid)，退出前调用 counter_thread_unregister(tid)；
 *   3. 所有工作线程 join 完成后调用 counter_global_destroy()。
 */

#include <stdbool.h>
#include <stdint.h>

/* 每线程静态槽位上限，tid 必须严格落在 [0, MAX_THREADS) 范围内（支持 96/128 核多路服务器）。 */
#define MAX_THREADS 128

/* 描述当前链接实现的元信息与语义保证，供测试不变量校验和压测报告使用。 */
typedef struct {
    const char *name;         /* 实现标识名（如 "06_lim_sig"） */
    const char *perfbook_ref; /* 对应的 perfbook 上游参考文件名 */
    const char *category;     /* 实现类别（global-atomic / statistical / limit-* 等） */
    bool supports_limit;      /* 是否强制执行 [0, limit] 上下界约束 */
    bool exact_limit;         /* true 表示上下界精确；false 表示允许因本地预留导致的近似提前拒绝 */
    bool exact_read;          /* true 表示 counter_read() 返回单点原子值；false 表示仅最终一致快照 */
} counter_info_t;

/* 返回当前链接计数器实现的静态能力描述（无副作用，任意线程可调用）。 */
counter_info_t counter_info(void);

/*
 * 初始化全局计数状态并清零所有槽位。
 *   - limit:      上限阈值；传 0 表示使用极大默认值（用于纯吞吐基准，不触发上限拒绝）。
 *   - batch_size: 限额类实现的每线程最大本地预留批量；传 0 表示使用默认值（1024），非限额实现忽略。
 */
void counter_global_init(uint64_t limit, uint64_t batch_size);

/* 释放全局资源（当前实现均为静态存储，预留对称生命周期钩子）。 */
void counter_global_destroy(void);

/* 在当前线程绑定槽位 tid 并初始化其 TLS 状态；同一 tid 不可被两个活跃线程同时注册。 */
void counter_thread_register(int tid);

/* 注销当前线程的槽位 tid，并将未汇总的局部计数/预留归并回全局状态，防止线程退出丢数。 */
void counter_thread_unregister(int tid);

/*
 * 将计数器增加 delta。
 * 返回 true 表示成功；返回 false 表示触及上限约束且本次增加未生效（无上限实现恒返回 true）。
 */
bool counter_add(uint64_t delta);

/*
 * 将计数器减少 delta。
 * 返回 true 表示成功；返回 false 表示余额不足且本次减少未生效（无上限实现恒返回 true）。
 */
bool counter_sub(uint64_t delta);

/*
 * 读取当前计数值。
 * 并发写入期间：若 exact_read 为 false，返回值可能为非线性的汇总快照；
 * 所有写线程静止或注销后，保证返回精确累计值。
 */
uint64_t counter_read(void);
