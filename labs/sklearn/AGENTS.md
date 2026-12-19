# AGENTS.md — labs/sklearn（Tier 2 传统 ML 机制与 LLM 路由实验）

先读根 `RULES.md` 与 `AGENTS.md`。本目录是确定性、零泄漏的 scikit-learn 工程机制实验台。

## 定位与 Non-Goals

- 用 8 组确定性离线实验讲清 Pipeline 零泄漏、切分语义、正则化、HistGB、概率校准、代价阈值、Nested CV 与 LLM 路由决策。
- **Non-Goals**：不需要 GPU 或真实 LLM API Key；不下载外部未固定数据集；不提交 `.venv/` 或导出图表。

## 架构与依赖方向

- `common/`（数据生成、切分与公共度量）← `experiments/`（8 组独立实验互不耦合）← `lab.py`（CLI 入口）。

## 硬性不变量

1. **零数据泄漏**：任何标准化、编码器、特征选择与阈值拟合必须严守 fold 内拟合原则（放进 `Pipeline` / 内层 CV），绝不允许全量 fit 后再切分。
2. **完全确定性、全离线**：所有随机过程显式传入固定 `random_state`；`make -C labs/sklearn test` 零网络即可通过。
3. **环境与产物隔离**：依赖装在本地 `.venv/`，运行输出落 `.local/`，不得污染仓库根目录。

## 验证命令

```bash
python3 tools/lab.py doctor sklearn
python3 tools/lab.py test sklearn
python3 tools/lab.py lint sklearn
```

## 已知陷阱

- 对比不同阈值或校准器时必须把验证集（校准/选阈值）与最终测试集分离，避免乐观偏差掩盖真实泛化误差。
