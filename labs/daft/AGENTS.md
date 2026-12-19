# AGENTS.md — labs/daft（Tier 3 Daft 列式执行引擎本地实验台）

先读根 `RULES.md` 与 `AGENTS.md`。本目录用可复现的小实验解释 Daft 的列式计划优化、batch、Python UDF 与进程间搬运。

## 定位与 Non-Goals

- 教学与机制观察优先：耗时用于解释计划与执行差异，**Non-Goals**：不作为 Daft / Ray Data / Spark 的跨框架性能榜单。
- **宿主要求**：离线引导测试只需 Python 标准库；运行完整 Daft 实验需要隔离 `.venv`（`pyproject.toml` / `uv.lock`）。

## 硬性不变量

1. **离线可测试**：`test_bootstrap.py` 必须零网络、不依赖外部集群即可运行；不把镜像或大数据集提交入库。
2. **版本锚定**：依赖版本与参考源码锚定在 `uv.lock`、`image.lock.json` 与 `source-reference.json`，升级版本须同步更新。
3. **产物隔离**：所有本地执行输出、缓存与虚拟环境保持在 `.venv/` / `.local/`。

## 验证命令

```bash
python3 tools/lab.py test daft
python3 tools/lab.py lint daft
```

## 已知陷阱

- 对比不同 batch size 或 UDF 写法时，先确保预热一致并关闭外部并发干扰，否则单次耗时抖动容易误判为优化收益。
