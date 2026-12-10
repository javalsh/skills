# 查询预定义（predefinedDefinition#getPredefinedDefinition）

按三元组精确定位一条预定义。`PredefinedDefinitionServiceImpl#getPredefinedDefinition`

> **约定：查询或寻找预定义时，先用 [predefined-list.md](predefined-list.md) 拉全量再匹配**，而不是凭名字猜 `categoryId` 逐个 get——三元组的 `categoryId` 一般未知。

```java
PredefinedDefinitionDTO getPredefinedDefinition(GetPredefinedDefinitionRequest request)
```

## 入参 `GetPredefinedDefinitionRequest`（三元组定位，唯一）

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| businessType | String | 业务类型 | ✅ `@NotBlank` |
| categoryId | Long | 分类ID | ✅ `@NotNull @Positive` |
| name | String | 名称 | ✅ `@NotBlank` |

## 出参 `PredefinedDefinitionDTO`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | Long | 预定义ID |
| businessType / categoryId / name / title | - | 定位与标题 |
| query | QueryDTO | 查询主体 |
| state | PredefinedStateEnum | 状态 |
| version | Integer | 版本号 |
| createTime / modifiedTime / creatorId / modifierId | - | 元数据 |

## 备注

预定义 = 可复用的 query 片段，meta dsl 里用 `predefined` 语法按 `categoryId + name + version` 引用（见 meta-dsl.md 的 predefined）。
