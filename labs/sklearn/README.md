# scikit-learn 学习实验室（LLM 时代工程视角）

前置条件：Linux / macOS、Python 3.11+（本机 `.venv` 验证版本为 Python 3.12.3 + scikit-learn 1.9.1）、无需 GPU 与外部 API Key。所有实验全部在 CPU 上数秒内确定性复现。

本实验室面向已有系统/数据库/LLM 工程背景的开发者，回答两个问题：
1. **在 LLM 时代，为什么仍然必须掌握 scikit-learn？**
2. **如何以“机制 + 契约 + 工程防坑”而非“背诵 50 个古典算法 API”的方式高效学完 [scikit-learn 稳定版文档](https://scikit-learn.org/stable/)？**

详细四周学习计划、官方文档章节映射与源码入口见 [STUDY_PLAN.md](STUDY_PLAN.md)。

---

## 为什么在 LLM 时代仍要研究 scikit-learn？

不是为了拿 SVM 去做聊天机器人，而是因为以下四类核心工程问题 LLM 替代不了，或者需要与经典 ML 协同：

| 工程场景 | 为什么是 scikit-learn 而非直接调 LLM | 代表能力 |
| --- | --- | --- |
| **表格数据与系统指标预测** | 数据库代价/基数估计、慢查询预测、缓存准入、风控排序等结构化数据上，GBDT / 线性模型精度更高、延迟在微秒~毫秒级、单次推理成本低 4~6 个数量级 | `HistGradientBoosting*`、`Ridge`/`ElasticNet`、`ColumnTransformer` |
| **LLM 系统的外围控制面** | 用 Embedding + 线性探针/轻分类器做**大小模型路由（Router）**、安全护栏（Guardrail）、意图分流；用聚类分析评测 Badcase 与去重 | `LogisticRegression`、`TruncatedSVD`、`KMeans`/`HDBSCAN`、`TunedThresholdClassifierCV` |
| **统计评估与决策校准** | LLM-as-a-judge 与在线分类器普遍存在概率失准与样本泄漏；分组切分、时序切分、概率校准、非对称代价阈值决策是通用方法论 | `GroupKFold`、`TimeSeriesSplit`、`CalibratedClassifierCV`、`precision_recall_curve` |
| **ML 工程抽象范式** | `BaseEstimator` / `TransformerMixin` / `Pipeline` / `set_output` / Metadata Routing 是整个 Python ML 生态的接口教科书 | 零泄漏组合、可复现、可序列化（`joblib` / ONNX） |

**减法原则（学什么 vs 不必深陷什么）**：
- **深挖（占 80% 工程价值）**：数据泄漏防护与 `Pipeline` 契约、正确的交叉验证拆分、正则化线性模型、`HistGradientBoosting`、概率校准与业务代价阈值、Nested CV 与 `permutation_importance`、无监督降维/聚类/异常检测、Embedding + 轻模型混合流水线。
- **按需查手册（占 20% 边缘场景）**：核技巧 SVM 复杂推导、冷门流形学习算法、海量暴力网格调参（特征定义、切分语义与目标校准远比微调第 4 位小数重要）。

---

## 快速开始

```bash
cd labs/sklearn
./setup.sh              # 基于本机 Python 建独立 .venv，已装包自动复用、缺包自动补齐
./run.sh doctor         # 核对 Python、scikit-learn、NumPy/pandas/SciPy 版本
./run.sh list           # 查看 4 阶段 8 个实验
./run.sh run 01         # 运行单个实验（例如 01 数据泄漏对照）
./run.sh run all        # 顺序跑完全部 8 个实验并输出 JSON 结果到 results/
./run.sh test           # 运行 pytest 全量机制断言测试
make lint               # 运行 ruff 静态检查
```

也可激活本地环境后自由写代码或启动 JupyterLab：

```bash
source labs/sklearn/env.sh
./run.sh notebook       # 打开 notebooks/01_quickstart_playground.ipynb
```

---

## 4 阶段 8 实验总览

每个实验均采用**确定性合成数据 + 明确假设断言**，修改一个变量即可观察机制变化：

| 阶段 | 实验 | 核心机制 | 重点观察指标 |
| --- | --- | --- | --- |
| **Stage 1: 契约与防泄漏** | `01` `estimator_pipeline` | 数据泄漏 vs `Pipeline` 折内拟合、`ColumnTransformer`、`BaseEstimator` 契约 | 泄漏带来的纯噪声数据虚假分数虚高；自定义 Transformer 通过 `clone`/`get_params`/`set_output` 检查 |
| **Stage 1: 契约与防泄漏** | `02` `cv_and_splitting` | `KFold` vs `GroupKFold` vs `TimeSeriesSplit` | 同一租户/查询模板泄漏下 `KFold` 虚高多少；时间漂移下随机切分如何掩盖退化 |
| **Stage 2: 核心模型家族** | `03` `linear_regularization` | `OLS` / `Ridge` / `Lasso` / `ElasticNet` 与手写闭式解对拍 | 共线性下 OLS 权重爆炸 vs Ridge 收敛；L1 稀疏筛选；手写 `(X^T X + αI)^-1 X^T y` 与 sklearn 误差 `< 1e-10` |
| **Stage 2: 核心模型家族** | `04` `trees_and_hgb` | 决策树过拟合、`RandomForest`、`HistGradientBoosting` | 模拟 OLAP 慢查询预测：原生缺失值/类别列、单调约束 `monotonic_cst`、推理 P99 延迟 |
| **Stage 3: 决策与诊断** | `05` `calibration_threshold` | 不平衡告警、概率校准、业务代价敏感阈值 | 3% 正类下的 Accuracy 陷阱 vs PR-AUC；`CalibratedClassifierCV` 降低 Brier/ECE；`TunedThresholdClassifierCV` 降低误报+漏报总成本 |
| **Stage 3: 决策与诊断** | `06` `inspection_and_selection` | Nested CV、预算搜索、特征重要性陷阱 | 非嵌套调参乐观偏差；`HalvingRandomSearchCV` vs `GridSearchCV` 评估预算；MDI 高基数噪声偏置 vs `permutation_importance` |
| **Stage 4: 无监督与 LLM 协同** | `07` `unsupervised_anomaly` | `PCA` 降维、`KMeans` vs `HDBSCAN`、`IsolationForest` | 主成分方差解释率；非球状/带噪簇上 HDBSCAN 识别离群噪声；无标签系统异常 F1/PR-AUC |
| **Stage 4: 无监督与 LLM 协同** | `08` `llm_hybrid_router` | 文本/向量路由、低置信度兜底、Badcase 聚类 | 大小模型路由：成本下降比例、准确率保持、微秒/毫秒级路由延迟、误判样本自动聚类 |

---

## 目录结构

```text
labs/sklearn/
├── README.md                              # 本文件：价值分析、快速开始与实验总表
├── STUDY_PLAN.md                          # 4 周系统学习计划 + 官方文档章节地图 + 源码阅读入口
├── Makefile                               # setup / doctor / list / all / test / lint / clean
├── pyproject.toml                         # 依赖声明、pytest 与 ruff 配置
├── requirements.txt                       # 最小运行依赖
├── env.sh / setup.sh / run.sh             # 环境隔离、依赖检查与统一执行入口
├── lab.py                                 # 实验调度器与结果落盘（results/<UTC>/）
├── common/datasets.py                     # 确定性工程场景数据集（OLAP 查询、告警、LLM 路由语料）
├── experiments/exp01_*.py .. exp08_*.py   # 8 个可独立运行、带机制断言的实验脚本
├── notebooks/01_quickstart_playground.ipynb
└── tests/test_experiments.py              # pytest 自动化回归测试
```

---

## 实验范围与边界说明

- **离线可复现**：所有实验使用确定性随机种子和工程风格合成数据，不依赖外网下载数据或云端 LLM API；实验 `08` 展示 `TfidfVectorizer + TruncatedSVD` 与真实 LLM Embedding 矩阵可互换的统一下游接口。
- **机制验证而非硬件跑分**：所有实验默认固定 `OMP_NUM_THREADS=1` 以确保结果稳定与可复现；测得的毫秒/微秒延迟用于建立量级直觉（如经典模型推理 vs 远程 LLM 调用的数量级差距），不作为多核吞吐基准。
- **环境隔离**：`.venv/`、`results/`、`cache/`、`tmp/` 均位于 `.gitignore` 忽略路径，不修改宿主机系统 Python，也不依赖仓库内其他目录。
