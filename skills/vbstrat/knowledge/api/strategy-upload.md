# 上传 / 更新显示策略（humanStrategyDefinition#updateHumanStrategyDefinition）

把**本地改好的整个 strategy 对象**（`strategy get` 下载、本地 Edit 改过 `humanStrategy.nodes` 的那份 `strategy.json`）回传更新。本地改完上传用这个。`HumanStrategyDefinitionServiceImpl#updateHumanStrategyDefinition`

## 入参

本地 strategy 对象全字段（`id`/`businessType`/`title`/`humanStrategy`/...） + **`operatorId`**（Long，`@NotNull @Positive`，必填）。POST，无需鉴权。

## 出参

`HumanStrategyDefinitionDTO`（字段见 [strategy-get.md](strategy-get.md)），含新 version。

## CLI 映射

`vbstrat strategy upload --id <id> --operator <operatorId> [--dry-run] [--file <path>]`

- 默认按 id 在 `vbstrat/strategies/<bt>/<id>/strategy.json` 找本地文件，整对象 + operatorId 发给接口。
- **上传成功后用返回的 `data` 覆盖本地 `strategy.json`**（含新 version），本地随即与平台一致。
- **写操作**：建议先 `--dry-run` 回显请求体确认，再去掉实际上传。
- 配置项 `metaEndpoints.humanStrategyUpdate`（已接入 `/humanStrategyDefinition/updateHumanStrategyDefinition`）。
