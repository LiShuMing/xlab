# Execution Parameter Profiles

本目录将 **API 调用参数配置（温度、随机种子、Token 预算、思考模式、多轮思维回传、Schema 约束模式、`extra_body`）** 标准化为独立 Markdown 文件，作为评测矩阵的一等公民（`Model × Profile × Suite`）。

新增自定义参数配置无需修改 Python 代码：直接新建 `<name>.md`（或指定 `--profiles-dir`），运行 `llm-bench suite --validate` 即可校验并参与对比。

| Profile | `temperature` | `seed` | `max_tokens` 策略 | `thinking` | 多轮回传思考 | `response_format` | 用途 |
|---|---|---|---|---|---|---|---|
| [fair-default](fair-default.md) | `null`（模型默认） | `null` | `floor: 4096` | `default` | `true` | `native` | 公平默认基线（不强塞 `t=0`、不饿死思考模型） |
| [generous-8k](generous-8k.md) | `null` | `null` | `floor: 8192` | `default` | `true` | `native` | 重思考/长文上限测验（如 DeepSeek Pro / GLM 长改写） |
| [thinking-low](thinking-low.md) | `null` | `null` | `floor: 4096` | `low` | `true` | `native` | 低思考强度快车道（GLM-5.4 实测提速 ~11×） |
| [thinking-off](thinking-off.md) | `null` | `null` | `floor: 2048` | `off` | `true` | `native` | 关闭思考（Qwen/DeepSeek `enable_thinking=False`，GLM 自动降级 `low`） |
| [greedy-t0](greedy-t0.md) | `0.0` | `42` | `floor: 4096` | `default` | `false` | `native` | 贪心对照臂：专门复现 `temperature=0` 与不回传思考历史引起的退化 |
| [tight-1536](tight-1536.md) | `null` | `null` | `override: 1536` | `default` | `true` | `native` | 紧预算压测：验证模型在 1536 上限下的思考自律性 |
| [json-compat](json-compat.md) | `null` | `null` | `floor: 4096` | `default` | `true` | `json_object` | 兼容对照臂：把 `strict json_schema` 降为 `json_object`，隔离服务端语法编译影响 |
