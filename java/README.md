# java —— 现代 Java 21 惯用法与 JVM 归档实验

本目录包含轻量活跃的现代 **Java 21 LTS** 学习模块 [idioms/](idioms/README.md)（零外部 jar，直接 `javac`/`java` 构建测试），以及属于 `tools/modules.toml` 中 **Tier 4 历史归档** 的 Gradle/Maven/SBT 实验。

## 子项目清单

| 目录 | 状态 | 构建系统 | JDK 基线 | 用途 |
| --- | --- | --- | --- | --- |
| [idioms/](idioms/README.md) | **活跃（Tier 2）** | 纯 `javac`/`Makefile`（零依赖） | **Java 21 LTS** | `sealed`/`record` 模式匹配、虚拟线程、Rosetta `Expr`/`LruCache`/`WalKv` |
| [xlab-iceberg/](xlab-iceberg/README.md) | 归档（Tier 4） | Gradle (Kotlin DSL) | Java 17 LTS | Apache Iceberg + Spark 3.4 实验 |
| [xlab-itest/](xlab-itest/README.md) | 归档（Tier 4） | Gradle / Maven / SBT（按子模块独立） | Java 17 LTS（`xlab-interview` 为 Java 23） | JVM 并发、类加载、数据库集成测试与基准集合 |

> 注意：`xlab-itest/settings.gradle.kts` 仅覆盖 `xlab-framework`、`xlab-itest`、`xlab-benchmark`、`xlab-groovy` 四个子项目；其余带 `pom.xml` 或 `build.sbt` 的子目录需各自独立构建。

## 快速开始（`java/idioms/`）

```bash
bash tools/setup_tools.sh jdk    # 若尚未安装 JDK 21，免 sudo 装入 ~/.local/opt/jdk-21
make -C java/idioms doctor       # 自动探测 JDK 21
make -C java/idioms test         # javac --release 21 -Xlint:all -Werror && java -ea
```

## 编码、格式与 Checkstyle 规范

- **版本基线**：现代学习模块使用 **Java 21 LTS**；历史归档模块保持各自声明的 Java 17/23 基线。
- **风格与缩进**：遵循 Google Java Style（适配本仓 4 空格缩进、100 列宽、LF、UTF-8，见根 [.editorconfig](../.editorconfig)）。
- **Checkstyle 基线**：仓库级基线配置为 [checkstyle.xml](checkstyle.xml)（禁止通配符导入、检查未使用导入、`equals`/`hashCode` 成对、大括号与命名规范、公开类 Javadoc 位置与声明）。
- **注释约定**：公开类与核心接口使用标准 Javadoc（说明职责、线程安全与边界条件）；局部注释仅解释“为什么”与不变量。
