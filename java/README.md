# java —— JVM 语言与数据库集成实验（Tier 4 历史归档）

本目录收纳 Java / Kotlin / Scala / Groovy 学习与数据库集成实验，属于 `tools/modules.toml` 中声明的 **Tier 4 历史/参考模块**（不纳入全仓默认 CI，改动时由所在子项目独立构建验证）。

## 子项目清单

| 目录 | 构建系统 | JDK 基线 | 用途 |
| --- | --- | --- | --- |
| [xlab-iceberg/](xlab-iceberg/README.md) | Gradle (Kotlin DSL) | Java 17 LTS | Apache Iceberg + Spark 3.4 实验 |
| [xlab-itest/](xlab-itest/README.md) | Gradle / Maven / SBT（按子模块独立） | Java 17 LTS（`xlab-interview` 为 Java 23） | JVM 并发、类加载、数据库集成测试与基准集合 |

> 注意：`xlab-itest/settings.gradle.kts` 仅覆盖 `xlab-framework`、`xlab-itest`、`xlab-benchmark`、`xlab-groovy` 四个子项目；其余带 `pom.xml` 或 `build.sbt` 的子目录需各自独立构建。

## 编码、格式与 Checkstyle 规范

- **版本基线**：新增或更新的 JVM 模块统一以 **Java 17 LTS** 为默认版本（`xlab-interview` 保留 Java 23 特性实验）。
- **风格与缩进**：遵循 Google Java Style（适配本仓 4 空格缩进、100 列宽、LF、UTF-8，见根 [.editorconfig](../.editorconfig)）。
- **Checkstyle 基线**：仓库级基线配置为 [checkstyle.xml](checkstyle.xml)（禁止通配符导入、检查未使用导入、`equals`/`hashCode` 成对、大括号与命名规范、公开类 Javadoc 位置与声明）。历史存量代码不强行批量重排，新增或修改文件应遵守该基线。
- **注释约定**：公开类与核心接口使用标准 Javadoc（说明职责、线程安全与边界条件）；局部注释仅解释“为什么”与不变量。

## 后续扩展约定

若后续重新启动现代 Java（Java 21/25 虚拟线程、Record Patterns、Structured Concurrency、FFM API）学习实验，请新建轻量独立子目录 `java/idioms/`（单模块、零重框架、统一提供 `Makefile` 的 `doctor`/`test`），避免混入 `xlab-itest/` 的历史多构建清单。
