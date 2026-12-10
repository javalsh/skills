# 列某业务的基线（baselineDefinition#listBaselineDefinition）

一个业务下有多条基线（如「C推-首页-默认-基线」「C推-兼职-基线」等）。拿到某条基线的 `humanStrategyVersionId.id` 后，即可 `strategy get --id <id>` 下载该基线对应的策略本体继续操作。`BaselineDefinitionServiceImpl#listBaselineDefinition`

```java
ListBaselineDefinitionDTO listBaselineDefinition(ListBaselineDefinitionRequest request)
```

## 入参

```json
{ "businessType": "C_RECOMMEND", "page": { "pageNo": 1, "pageSize": 500 } }
```

POST，无需鉴权。

## 出参

`data.items[]`，每项为 `BaselineDefinitionDTO`：

| 字段 | 类型 | 说明 |
|---|---|---|
| title / description | String | 基线标题 / 描述 |
| humanStrategyVersionId | { id, version } | 关联的显示策略版本：**`id` 即策略 id**（可直接喂 `strategy get --id`），`version` 为该版本号 |
| businessType | String | 业务类型 |
| createTime / creatorId / ... | - | 元数据 |

## CLI 映射

`vbstrat baseline list --business <bt> [--keyword <kw>] [--page-size <n>]`

- `--keyword` 在本地按 title/description 子串过滤（不区分大小写）。
- 配置项 `metaEndpoints.baselineList`（已接入 `/baselineDefinition/listBaselineDefinition`）。
