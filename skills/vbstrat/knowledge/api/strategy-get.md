# 查询补丁策略详情（humanStrategyDefinition#getHumanStrategyDefinition）

按 ID 查询策略完整定义，含元数据。`HumanStrategyDefinitionServiceImpl#getHumanStrategyDefinition`

```java
HumanStrategyDefinitionDTO getHumanStrategyDefinition(GetHumanStrategyDefinitionRequest request)
```

## 入参 `GetHumanStrategyDefinitionRequest`

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| id | Long | 显示策略ID | ✅ `@NotNull @Positive` |

## 出参 `HumanStrategyDefinitionDTO`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | Long | 显示策略ID |
| businessType | String | 业务类型 |
| title / description | String | 标题 / 描述 |
| humanStrategy | HumanStrategyDTO | 显示策略主体 |
| state | HumanStrategyStateEnum | 状态 |
| version | Integer | 版本号 |
| patch | Boolean | 是否策略补丁 |
| sourceHumanStrategyId | Long | 源显示策略ID |
| sourceHumanStrategyVersion | Integer | 源显示策略版本 |
| createTime / modifiedTime | Long | 创建 / 修改时间 |
| creatorId / modifierId | Long | 创建人 / 修改人 |
| reason | String | 修改原因 |

## CLI 映射

`vbstrat strategy get --id <id>`（下载到 `vbstrat/strategies/<bt>/<id>/strategy.json`，联动下载预定义）。
