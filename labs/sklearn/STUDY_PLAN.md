# scikit-learn 系统学习计划（面向 LLM 时代的系统工程师）

本计划以 [scikit-learn Stable 官方文档](https://scikit-learn.org/stable/) 为权威蓝本，按 **4 周（每周 2 个核心模块、约 4~6 小时）** 推进。目标不是刷完所有 API，而是把**机器学习工程不变量、核心模型家族、统计评估与 LLM 混合架构**真正跑通、验证并内化。

---

## 0. 学习方法论：怎么读 scikit-learn 官方文档

官方文档（`https://scikit-learn.org/stable/`）体量很大，推荐按以下顺序而非从头通读：

1. **先抓架构契约（User Guide 的结构骨架）**
   - [Getting Started](https://scikit-learn.org/stable/getting_started.html)
   - [Common pitfalls and recommended practices](https://scikit-learn.org/stable/common_pitfalls.html) —— **全站 ROI 最高的一页，建议第 1 天先读完**
   - [Developing scikit-learn estimators](https://scikit-learn.org/stable/developers/develop.html) —— 理解为什么 `fit`、`__init__`、`clone`、尾部下划线属性（如 `coef_`）被这样设计
2. **再攻核心工作流（User Guide 第 3、6、7 章）**
   - 第 3 章 [Model selection and evaluation](https://scikit-learn.org/stable/model_selection.html)（切分、CV、指标、阈值、超参搜索）
   - 第 6 章 [Dataset transformations](https://scikit-learn.org/stable/data_transforms.html)（`Pipeline`、`ColumnTransformer`、预处理、缺失值、编码）
   - 第 4 章 [Inspection](https://scikit-learn.org/stable/inspection.html)（Permutation Importance、Partial Dependence）
3. **聚焦 3 个最常用模型家族（User Guide 第 1、2 章精选）**
   - [1.1 Linear Models](https://scikit-learn.org/stable/modules/linear_model.html)（Ridge、Lasso、ElasticNet、LogisticRegression）
   - [1.11 Ensembles](https://scikit-learn.org/stable/modules/ensemble.html)（重点精读 `HistGradientBoostingClassifier/Regressor` 与 `RandomForest`）
   - [1.16 Probability calibration](https://scikit-learn.org/stable/modules/calibration.html)
   - [2.3 Clustering](https://scikit-learn.org/stable/modules/clustering.html)（`KMeans`、`HDBSCAN`）、[2.5 Decomposing](https://scikit-learn.org/stable/modules/decomposition.html)（`PCA`、`TruncatedSVD`）、[2.7 Novelty and Outlier Detection](https://scikit-learn.org/stable/modules/outlier_detection.html)（`IsolationForest`）
4. **关注现代 scikit-learn（1.4 ~ 1.8）关键演进**
   - `set_output(transform="pandas")`：保留列名贯穿整个 `Pipeline`
   - `TargetEncoder`：原生支持折内交叉拟合的高基数类别编码（防目标泄漏）
   - `TunedThresholdClassifierCV`：面向业务自定义收益/代价矩阵的阈值后处理优化
   - `FrozenEstimator`：冻结已训练模型用于校准或集成（替代旧版 `cv="prefit"`）
   - **Metadata Routing** 与 **Array API（实验性 PyTorch/CuPy 张量支持）**、**Free-Threaded CPython 支持**

---

## Week 1：契约、Pipeline 与切分语义（彻底杜绝数据泄漏）

> **核心认知**：90% 的线下指标虚高、线上效果崩盘，不是模型选错了，而是预处理或切分阶段发生了数据泄漏。

### Module 1.1 — Estimator 契约与零泄漏流水线
- **对应实验**：`./run.sh run 01`（[exp01_estimator_pipeline.py](experiments/exp01_estimator_pipeline.py)）
- **官方文档**：
  - [Pipelines and composite estimators](https://scikit-learn.org/stable/modules/compose.html)
  - [Common pitfalls: Data leakage](https://scikit-learn.org/stable/common_pitfalls.html#data-leakage)
  - [Rolling your own estimator](https://scikit-learn.org/stable/developers/develop.html#rolling-your-own-estimator)
- **要搞懂的机制**：
  1. 为什么在纯随机噪声标签上，“先 `SelectKBest` 再 `cross_val_score`” 会跑出远超 0.50 的假高分，而包进 `Pipeline` 后立刻回到 ~0.50？
  2. `ColumnTransformer` 如何同时处理数值列、缺失值、低基数 One-Hot 与高基数 `TargetEncoder` 并用 `set_output(transform="pandas")` 保留字段名？
  3. 自定义 Estimator 的硬规矩：`__init__` 只存超参不做计算、`fit` 产出带下划线后缀的属性（`clip_bounds_`）、返回 `self`、支持 `sklearn.base.clone`。
- **动手改造练习**：
  - 在 `exp01` 中调大噪声特征数 `n_features`（例如 200 → 2000），观察泄漏分数的虚高幅度如何随特征维度上升。

### Module 1.2 — 交叉验证与切分语义（IID / Group / TimeSeries）
- **对应实验**：`./run.sh run 02`（[exp02_cv_and_splitting.py](experiments/exp02_cv_and_splitting.py)）
- **官方文档**：
  - [Cross-validation: evaluating estimator performance](https://scikit-learn.org/stable/modules/cross_validation.html)
- **要搞懂的机制**：
  1. 当样本存在自然分组（同一用户、同一数据库租户、同一 SQL 模板的多次执行）时，普通 `KFold` 会把同组样本拆进 train 和 val，测出的是“记忆能力”而非“对新租户的泛化能力”。
  2. 当数据存在时间演化/概念漂移时，随机切分让模型“偷看未来”，必须使用 `TimeSeriesSplit`（或带 embargo gap 的前向滚动切分）。
- **检查点**：能根据任意新任务的业务主键和时间戳，10 秒内说出应该用 `StratifiedKFold`、`StratifiedGroupKFold` 还是 `TimeSeriesSplit`。

---

## Week 2：核心模型家族与偏差-方差权衡

> **核心认知**：线性模型给你可解释的强基线和稀疏特征筛选；Histogram GBDT 是结构化表格数据的默认主力武器。

### Module 2.1 — 正则化线性模型、共线性与数值对拍
- **对应实验**：`./run.sh run 03`（[exp03_linear_regularization.py](experiments/exp03_linear_regularization.py)）
- **官方文档**：
  - [1.1 Linear Models](https://scikit-learn.org/stable/modules/linear_model.html)
- **要搞懂的机制**：
  1. 多重共线性下普通最小二乘（OLS）为何权重剧烈震荡、测试集炸裂，而 `Ridge`（L2）通过给 `X^T X` 对角线加 `αI` 改善条件数。
  2. `Lasso`（L1）如何把冗余特征权重精确压成 `0`，`ElasticNet` 如何结合两者处理成组相关特征。
  3. 为什么特征量纲差 1000 倍时，未缩放直接上 L2/L1 正则化会错误惩罚小量纲特征。
  4. **手写对拍**：亲手用 NumPy 写 5 行闭式解 `(X_c^T X_c + αI)^-1 X_c^T y_c`，与 `Ridge(alpha=...)` 的 `coef_`、`intercept_` 做到 `1e-10` 级对齐。

### Module 2.2 — 决策树、RandomForest 与 HistGradientBoosting
- **对应实验**：`./run.sh run 04`（[exp04_trees_and_hgb.py](experiments/exp04_trees_and_hgb.py)）
- **官方文档**：
  - [1.10 Decision Trees](https://scikit-learn.org/stable/modules/tree.html)
  - [1.11.1 Gradient-boosted trees (`HistGradientBoosting`)](https://scikit-learn.org/stable/modules/ensemble.html#histogram-based-gradient-boosting)
- **要搞懂的机制**：
  1. `DecisionTreeRegressor` 随着 `max_depth` 增加的训练/验证误差分叉曲线（直观看到 Bias → Variance 切换点）。
  2. Bagging（`RandomForest`，并行降方差）与 Boosting（`HistGradientBoosting`，串行降偏差）的本质区别。
  3. `HistGradientBoosting` 为什么比老版 `GradientBoosting` 快 1~2 个数量级（255-bin 直方图分箱，设计思路同 LightGBM）：支持**原生 NaN 缺失值**、**原生类别列** `categorical_features="from_dtype"`、**单调约束** `monotonic_cst`（例如“扫描行数越多，预测查询延迟必须不减”——系统领域极其好用！）。

---

## Week 3：决策质量、超参选择与误差可解释性

> **核心认知**：输出概率 ≠ 做好决策；调参本身也会过拟合；特征重要性用错方法会得出完全相反的归因结论。

### Module 3.1 — 类别不平衡、概率校准与业务代价阈值
- **对应实验**：`./run.sh run 05`（[exp05_calibration_threshold.py](experiments/exp05_calibration_threshold.py)）
- **官方文档**：
  - [1.16 Probability calibration](https://scikit-learn.org/stable/modules/calibration.html)
  - [3.3 Tuning the decision threshold for class prediction](https://scikit-learn.org/stable/modules/classification_threshold.html)
  - [3.4 Metrics and scoring](https://scikit-learn.org/stable/modules/model_evaluation.html)
- **要搞懂的机制**：
  1. 正例仅占 3% 的故障/异常检测中，全预测 0 也有 97% Accuracy；必须看 **PR-AUC（Average Precision）**、Recall@Precision 与 **Brier Score / LogLoss**。
  2. 很多强分类器（如树集成、Naive Bayes、线性 SVM）的原始分数排序好（AUC 高），但概率本身失准；用 `CalibratedClassifierCV`（Platt sigmoid / Isotonic）+ `FrozenEstimator` 校准概率。
  3. 不要盲信默认阈值 `0.5`：使用 `TunedThresholdClassifierCV` 结合业务代价矩阵（例如漏掉一次线上故障代价 = 20，误报一次告警代价 = 1）自动求出最优决策阈值。

### Module 3.2 — Nested CV、高效搜索与特征重要性陷阱
- **对应实验**：`./run.sh run 06`（[exp06_inspection_and_selection.py](experiments/exp06_inspection_and_selection.py)）
- **官方文档**：
  - [3.2 Tuning the hyper-parameters of an estimator](https://scikit-learn.org/stable/modules/grid_search.html)
  - [4.2 Permutation feature importance](https://scikit-learn.org/stable/modules/permutation_importance.html)
- **要搞懂的机制**：
  1. 在单一验证集/非嵌套 CV 上反复试 50 组超参后，直接汇报最佳 CV 分数会系统性高估泛化能力；用 **Nested CV（外层评估 + 内层调参）** 给模型家族做诚实打分。
  2. `GridSearchCV`、`RandomizedSearchCV` 与 `HalvingRandomSearchCV`（逐轮淘汰低潜候选）在计算预算与精度间的对比。
  3. **必踩之坑**：树模型的内置 `feature_importances_`（MDI / Gini importance）对高基数连续噪声列存在严重偏好，甚至可能把纯随机噪声排在真正因果特征之前；在验证集上跑 `permutation_importance` 才能看清真实贡献。

---

## Week 4：无监督分析与 LLM 时代的混合工程模式

> **核心认知**：把 scikit-learn 嵌入 LLM 系统的“前后链路”，往往比继续堆大 Prompt 或换更贵模型性价比高一个量级。

### Module 4.1 — 降维、聚类与无监督异常检测
- **对应实验**：`./run.sh run 07`（[exp07_unsupervised_anomaly.py](experiments/exp07_unsupervised_anomaly.py)）
- **官方文档**：
  - [2.3 Clustering](https://scikit-learn.org/stable/modules/clustering.html)（含 `HDBSCAN`）
  - [2.5 Decomposing signals (`PCA`, `TruncatedSVD`)](https://scikit-learn.org/stable/modules/decomposition.html)
  - [2.7 Novelty and Outlier Detection](https://scikit-learn.org/stable/modules/outlier_detection.html)
- **要搞懂的机制**：
  1. `PCA`（稠密矩阵，中心化）vs `TruncatedSVD`（稀疏矩阵如 TF-IDF，不中心化），如何用累计方差解释率选主成分维度。
  2. `KMeans` 假设簇为球状且强行把噪声点归入某个簇；`HDBSCAN` 基于密度无需预设 `k`，能自动识别非球状结构并把离群点标为 `-1`（噪声）。
  3. 无标签系统监控数据上，用 `IsolationForest` 基于“异常点更容易被少量随机切分孤立”的原理做无监督异常检出。

### Module 4.2 — LLM 混合实战：请求路由、置信度兜底与 Badcase 聚类
- **对应实验**：`./run.sh run 08`（[exp08_llm_hybrid_router.py](experiments/exp08_llm_hybrid_router.py)）
- **官方文档**：
  - [Working With Text Data](https://scikit-learn.org/stable/modules/feature_extraction.html#text-feature-extraction)
  - [Probability calibration & thresholding](https://scikit-learn.org/stable/modules/classification_threshold.html)
- **要搞懂的机制**：
  1. **LLM Router 架构**：输入请求 → 文本/向量特征（实验内置离线可复现的 `TfidfVectorizer + TruncatedSVD`，生产可直接替换为 `bge`/`text-embedding-3` 等 Embedding 向量）→ `LogisticRegression` / `Ridge` / 校准分类器 → 估算任务复杂度概率 `p_hard`。
  2. **三段式置信度兜底（Abstention / Escalation）**：只有当路由器对“简单任务”高度自信（`p_hard < τ`）时才派发给小模型；不确定和困难请求全部路由给大模型，从而在几乎不损失准确率的前提下大幅砍掉 LLM 推理成本。
  3. **Badcase 自动聚类**：把路由错误或评测失败的样本向量做 `KMeans` 聚类并提取每个簇的关键词，快速定位系统薄弱场景。

---

## 推荐源码阅读入口（从“会用”到“看穿实现”）

安装好本实验室环境后，运行 `./run.sh doctor` 会打印本机 `sklearn` 的实际安装路径，可直接对照阅读以下关键文件（均为高密度精华代码）：

| 源码路径（相对 `sklearn/`） | 阅读重点 |
| --- | --- |
| `base.py` | `BaseEstimator`、`clone()`、`TransformerMixin`、`ClassifierMixin`、`MetaEstimatorMixin` 的设计哲学 |
| `pipeline.py` | `Pipeline` 如何转发 `fit`/`transform`/`predict` 与 Metadata Routing |
| `compose/_column_transformer.py` | 多类型列并行变换、稀疏/稠密拼接与 `set_output` |
| `model_selection/_split.py` | `KFold`、`StratifiedKFold`、`GroupKFold`、`TimeSeriesSplit` 的索引切分实现 |
| `model_selection/_classification_threshold.py` | `TunedThresholdClassifierCV` 如何在 CV 内做阈值优化而不泄漏 |
| `ensemble/_hist_gradient_boosting/` | 直方图分箱（`_binning.py`）、Cython 节点分裂（`splitting.pyx`）、单调约束实现 |
| `calibration.py` | Platt Scaling（sigmoid）与保序回归（Isotonic）如何避免在训练集上自校准 |
| `inspection/_permutation_importance.py` | 置换重要性的简洁实现与多进程调度 |

---

## 完成标准（学完这 4 周你应该具备的能力）

1. 拿到任何结构化/日志/系统指标预测任务，能在 15 分钟内搭出**零泄漏 `ColumnTransformer + Pipeline` + 正确切分语义 + `HistGradientBoosting` / `Ridge` 基线**。
2. 看到离线 0.99 的指标时，第一反应不是庆祝，而是排查：是否全局做了预处理？是否有租户/时间泄漏？是否用了高基数 ID？验证集是否被反复调参污染？
3. 在 LLM 工程项目中，知道什么时候该用经典 ML 做**前置路由、护栏、重排、校准与 Badcase 聚类**，而不是把所有问题都硬塞给大模型。
