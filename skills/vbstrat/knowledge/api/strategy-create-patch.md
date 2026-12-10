# 创建策略补丁（humanStrategyDefinition#createHumanStrategyPatch）

基于源策略派生新补丁记录。`HumanStrategyDefinitionServiceImpl#createHumanStrategyPatch`——**创建与上传补丁是同一方法**（上传见 [strategy-upload.md](strategy-upload.md)，实际接入的是 update 接口）。

```java
HumanStrategyDefinitionDTO createHumanStrategyPatch(CreateHumanStrategyPatchRequest request)
```

## 入参 `CreateHumanStrategyPatchRequest`

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| businessType | String | 业务类型 | 否 |
| title / description | String | 标题 / 描述 | 否 |
| humanStrategy | HumanStrategyDTO | 显示策略（`@Valid`），**承载 meta dsl** | 否 |
| sourceHumanStrategyId | Long | 源显示策略ID | 否 |
| sourceHumanStrategyVersion | Integer | 源显示策略版本号 | 否 |
| operatorId | Long | 操作人ID（`@OperatorIdOapiInjection` 自动注入） | ✅ `@NotNull @Positive` |

## 出参

`HumanStrategyDefinitionDTO`（字段见 [strategy-get.md](strategy-get.md)），`patch=true` 标识补丁版本。

## 备注

- **创建补丁**：指定 `sourceHumanStrategyId` + `sourceHumanStrategyVersion`，系统基于源策略派生一个新补丁记录。
- **上传补丁**：改完补丁内容（`humanStrategy` 里的 meta dsl）后用同一方法提交，系统识别并更新对应补丁版本。

## CLI 映射

`vbstrat strategy create --empty --business <bt> --title <t> --description <d> --reason <r>` / `strategy create --from-baseline <源策略id>`（建成后自动下到 strategies/，建议先 `--dry-run`）。
