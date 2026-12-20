# Cache 策略实验

前置条件：C++17 编译器（GCC 9+ 或 Clang）、CMake 3.16+、Python 3.10+；Linux/POSIX 进程 CPU 时钟。
构建、测试、运行和离线报告只使用标准库，不下载依赖。实验源码不依赖其它 lab，
也不读取仓库外的任何 checkout。

研究缓存**淘汰**（谁离开）和**准入**（谁值得留下），比较 FIFO、LRU、LFU、SLRU、
W-TinyLFU、标准 ARC、S3-FIFO（SOSP'23）与 SIEVE（NSDI'24）。算法原理、优劣和混合负载下的策略取舍见 [ALGORITHMS.md](ALGORITHMS.md)，
standard 套件的实测结果与分析报告见 [RESULTS.md](RESULTS.md)。

## 运行

```sh
make test
python3 tools/run.py --suite quick
python3 tools/run.py --suite standard
```

`--compiler`、`--cxx-flags`、`--linker-flags` 可显式指定工具链；`--cpu` 选择当前允许的 CPU。
默认固定在一个允许的 CPU 上。所有生成物在 `.local/`；每次运行新建时间戳目录，不覆盖历史报告。
程序最后输出 `REPORT=.../report.html`，浏览器可以离线打开。

```sh
cmake -S . -B .local/sanitize -DCMAKE_BUILD_TYPE=Debug -DCACHE_SANITIZE=ON
cmake --build .local/sanitize --parallel 2
ASAN_OPTIONS=halt_on_error=1 UBSAN_OPTIONS=halt_on_error=1 \
  ctest --test-dir .local/sanitize --output-on-failure
```

## 评测内容

所有算法逐项重放同一条预生成轨迹，容量按等大条目数比较，缺失后执行读穿缓存：
取回结果，再由策略决定如何保留。每轮从空缓存开始，冷启动计入；不预热数据再只测命中。
算法看不到扫描/点查标签，标签仅用于分开统计。不同容量也使用同一条轨迹。

| 负载 | 输入规则 | 观察问题 |
| --- | --- | --- |
| `uniform` | 4096 键均匀随机 | 无局部性时的容量和策略开销 |
| `zipf` | 4096 键、排名权重 `(rank+1)^-1.1` | 稳定频率偏斜 |
| `loop` | 顺序循环访问固定 768 个键，独立于容量 | 循环扫描、缓存装不下与装得下的差异 |
| `one_hit` | 每次访问全新键 | 没有可复用内容的维护成本 |
| `scan_mix` | 四段等长：点查、长扫描混合、原热点点查、长扫描混合；混合段每 2304 请求前 2048 个为新扫描块 | 扫描污染、点查稳定性与扫描后的恢复 |
| `interleaved` | 80% 点查 256 键热点，20% 单次扫描块 | 频繁交错的点查和扫描 |
| `hot_shift` | 每四分之一轨迹换一组 256 键热点，5% 单次扫描块 | 频率历史与热点适应速度 |
| `recency_bursts` | 每批 64 键按顺序重复四次后换批，64 个批区轮换 | 短期二次复用与小窗口的关系 |

完整矩阵：3 个种子 × 3 个容量（128/512/1024）× 8 个负载 × 8 种策略（FIFO / LRU / LFU / SLRU / W-TinyLFU / ARC / S3-FIFO / SIEVE）。
另在 `hot_shift` / `recency_bursts`、C=512 对照 W-TinyLFU 的 10%/20% 窗口、
2C/40C 衰减周期，以及 SLRU 的 50%/90% 保护区。默认 W=1%、P=80%、A=10C。
加上参考 LRU 共 684 个任务，每任务 3 个至少 20ms 的批量样本。

## 可观测性与证据边界

- **命中**：总体、点查、扫描命中率，分窗口趋势；分母分开，避免扫描稀释点查问题。
- **行为**：准入、淘汰、主区准入拒绝、晋升、降级、草图减半次数、ARC 历史命中与动态目标。
- **容量**：实际驻留、窗口/试用/保护区条目数、历史键数、草图实际字节数。
- **成本**：批量墙钟与进程 CPU ns/请求；另一次重放收集逐操作 P50/P95/P99、最大值和对数直方图，
  分开保留命中/缺失、点查/扫描、四阶段。记录空时钟对开销，不直接相减。
- **审计**：相同输入摘要、逐次命中摘要、固定种子、编译器与有效选项、CPU 亲和、源码和二进制 SHA256、
  参考实现来源与源码摘要、测试与构建日志、运行进度。

批量耗时包含缓存创建、完整轨迹重放、销毁及命中摘要计算，不逐操作读时钟。
分位数来自单独的逐请求墙钟测量，只覆盖策略 `Access`，含时钟测量影响；
报告的组分位数是每个种子分位数的中位数，不是合并后的精确分位数。
共享主机的调度和频率变化可能影响耗时，确定性命中率不受这些计时波动影响。

4KiB 块只用于换算逻辑载荷预算，没有分配或读取块内容。不同策略额外拥有不同元数据；
历史键/草图不是完整元数据内存，未统计链表、哈希桶和分配器开销，不声称同总内存预算。
未测 I/O、查询延迟、并发/锁竞争、分片、可变大小块、TTL、写入、一致性或 pinned block。
CacheSystem 的参考 LRU 带锁、shared_ptr 和值检查，属于实现对照；本实验其余结构无锁、只保存键。
参考实现按本目录源码编译（[reference_lru.h](reference_lru.h)），不读取外部 checkout。

输出文件：`samples.csv` 批量数据，`windows.csv` 窗口行为，`jobs.jsonl` 分位数与直方图，
`summary.json` 汇总，`manifest.json` 运行身份，`report.html` 自包含报告。
报告沿用 html-report-design 的离线主题，样式与脚本在本目录 `assets/`，运行不依赖技能目录。

测试采用独立 Python 列表/未压缩计数器模型，逐请求对照命中与最终驻留集合；
覆盖容量 0/1、冲突/极值键、扫描、热点变化、不同分区与衰减配置。
参考 LRU 必须与实验 LRU 的命中序列一致；所有正式任务再次验证重放摘要、容量及事件守恒。
