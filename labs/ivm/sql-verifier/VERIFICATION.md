# 历史原型记录（非本项目验收）

以下内容随原暂存代码移入；路径已泛化。所述生成产物未随之导入，不构成本次 DuckDB/Iceberg 验证证据。当前结果见设计 0005。

2026-11-08：原型文件已按设计 0013 移入 `dbsp/prototype/`，共享实现移入 `core/`、`engine/`、`planner/`。下表命令与日志保持当时路径的历史记录，不代表当前目录结构。

# 本轮验证记录

**日期：** 2026-10-29 · **状态：** verified（下列限定环境和输入）

分支 `optd-incremental-ivm`，HEAD `7b945efef0ed550f6062eec353899f81c476a5f3`。
本轮 Python 代码未提交；实际执行代码身份使用结果 JSON 内的逐文件 SHA-256，不能仅用 HEAD。
Feldera 参考源码 HEAD 为 `d1dfb6447a30f194c2b59d3c66c3708dda6e5699`。
本轮没有安装依赖、执行集群 SQL、生成正式 TPC 数据、构建/验证 Rust 或推送。

## 已验证

环境：Linux x86_64，`python3.11` 为 Python 3.11.4，
SQLite 3.41.2。测试和工具均使用标准库。

| 实际命令 | 观察结果 | 边界 |
|---|---|---|
| `python3.11 -m unittest discover -s dbsp -p 'test_*.py' -v` | exit 0，59 tests，OK；`results/unittest.log` | 包括 5 个真实 CLI subprocess 测试；不把原来只打印示例的 pytest 函数计入这 59 项 |
| `python3.11 dbsp/optimizer_experiment.py --seeds 7,19 --output dbsp/results` | exit 0，3 个完整原 SQL × 14 epoch × 2 seed = 84 次 | 每次分别比较原计划与优化计划的完整结果、输出差分和排序合法性；独立 SQLite 参照 |
| `python3.11 dbsp/experiment.py --scales 1,10,100 --seeds 7,19 --repetitions 3 --output dbsp/results` | exit 0，8 个查询 × 14 epoch × 6 组合 = 672 次 | 手工算子图；fixture scale 不是官方 scale factor；SQLite 全量参照独立执行 |
| `python3.11 dbsp/run_sql.py --sql dbsp/results/demo.query.sql --input dbsp/results/demo.workload.json --output dbsp/results/demo.report.json` | exit 0，2 epoch，status verified | 新查询与表结构，无 TPC 编号分派；原/优化计划均与原文 SQLite 查询一致 |

额外的通用端到端测试使用新表结构、4 条 SQL 和 100 个随机多表 epoch，包含
自连接、NULL、重复行、嵌套表达式、COUNT DISTINCT、整数除法。优化器测试另覆盖
规则插件、预算耗尽回退、外连接屏障和列顺序恢复；算子测试覆盖连接交叉项、
首次/最后匹配、空全局聚合、集合阈值和重复行 LIMIT。

独立只读评审发现并修复了 Q13 Unicode LIKE、引号关键字列身份、复合 ORDER BY
输入列/输出别名优先级、ISNULL/NOTNULL 被误当别名和 Boolean Unicode 转换问题。
TPCDS Q3/Q12 的 fixture 有超过 100 个输出组，实际触发 LIMIT 截断与删除后补位。

## 增量与优化效果

另一组通用三表测试每表 1000 行、更新 100 个事实键：完整结果及 signed delta
都与 SQLite 一致。实际 `join_pair_visits` 从 400 降到 2；初次构建从 2000 降到 2。
这里计数的是被测试的 tuple 对，不是机器指令或耗时加速比。源行校验、物化状态
更新、索引探测和受影响分组扫描也有单独计数。两种物理连接确实执行不同算法。

通用 SQL 轨迹累计候选连接对：TPCH Q3 为 206624 -> 940，TPCDS Q3 为
1731906 -> 3456；这个比较的原始 comma-JOIN 计划尚未提取 WHERE 里的等值连接，
因此不能据此推断与成熟数据库优化器相比的收益。

所有时间都是当前本地运行的观察值；初始化、维护、SQL 全量执行和参照表装载
分别记录。没有官方 TPC 性能结论，也没有真实规模、状态内存或崩溃恢复结论。

## 失败的额外入口

没有修改测试预期来迁就旧环境，以下结果保留且不计入通过：

* 系统默认 `python3` 为 3.11.7 / SQLite 3.7.17。`python3 -m pytest -q dbsp`
  exit 1：一个 Boolean 字符串转换测试方法和其 8 个 subtest 失败；旧 SQLite
  把 `' .5z'` 的布尔值处理为 0，而 3.41.2 及本原型按数值前缀 0.5 处理为真。
  日志为 `results/pytest_sqlite_3_7_17.log`。不能把早期 24 项通过记录当作最终测试结果。
* 尝试让 conda Python 从系统 site-packages 加载 pytest，分别在开启和关闭第三方
  pytest 插件自动加载时都 exit 139，未进入成功测试报告。这个跨解释器入口不可用；
  不是一个通过的 pytest gate。最终验收使用上方不混用包的标准库 unittest。

## 保留与未覆盖

原文件哈希在结束前复核相同：

* `dbsp.py`：`db2ebd8162d948bb8a93788dfe0687687e0cabca6b2bbc55222dd258b7462247`
* `test_dbsp.py`：`93a363e0f998973b6765c45e9e0e03330efa2e8ae4602b8459c2960c9e86dbac`

本轮期间工作区出现其他会话的 Rust planner、engine 和文档改动，本轮未修改、
回退或将其测试状态纳入 Python 结论。SUMMARY 中也保留了这些并行文档入口。

当前是通用的可扩展框架和受限 SQL 前端；尚未覆盖全部 TPCH 22/TPCDS 99 编译、
子查询去相关、CTE、通用窗口/范围连接、完整 SQL 类型与 DECIMAL、完整 Cascades
等价组/任务调度、共享索引、统计反馈、持久化/恢复和标准 refresh 数据流。
已有 Rust 功能及历史报告的状态应由对应工作另行核验。

`results/results.json`、`optimizer_results.json` 内记录的源码哈希已重新与最终
Python 文件逐一核对，未发现不匹配。生成结果目录被忽略，不应自动发布。
