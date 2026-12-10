# 查看流程图（graphDefinition#listGraphDefinition）

分页查询流程图定义列表，可按业务类型过滤。`GraphDefinitionServiceImpl#listGraphDefinition`

```java
ListGraphDefinitionDTO listGraphDefinition(ListGraphDefinitionRequest request)
```

## 入参 `ListGraphDefinitionRequest`

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| businessType | String | 业务类型（过滤） | 否 |
| page | Page | 分页 | 否 |

## 出参 `ListGraphDefinitionDTO` → `items: List<GraphDefinitionDTO>`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | Long | 显示图ID |
| title / description | String | 标题 / 描述 |
| graph | HumanGraphDTO | 显示图主体 |
| createTime / modifiedTime / creatorId / modifierId | Long | 元数据 |

## CLI 映射

`vbstrat graph --business <bt> [--with-module]` / `vbstrat graph --id <graphId>`

- 注意：CLI `graph` 命令实际走的是 `businessDefinition/getBusinessDefinition`（取 graphId）→ `graphDefinition/getGraphDefinition`（单图详情）→ `--with-module` 时逐节点 `moduleDefinition/getModuleDefinition` 的链路，**不是本 list 接口**；本接口是分页列全部流程图的备用查询。
