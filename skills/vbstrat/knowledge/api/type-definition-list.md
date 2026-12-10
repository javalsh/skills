# qu 当前可用字段（typeDefinition#listTypeDefinition）

qu 入参/上下文可用字段的来源。每个 TypeDefinition 含一组 `fields`，meta dsl 里用 `$qu.[字段名]` 引用。`TypeDefinitionServiceImpl#listTypeDefinition`

```java
ListTypeDefinitionDTO listTypeDefinition(ListTypeDefinitionRequest request)
```

## 入参 `ListTypeDefinitionRequest`

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| page | Page | 分页（`@Valid`） | 否 |
| keyword | String | 关键词模糊搜索 | 否 |

## 出参 `ListTypeDefinitionDTO` → `items: List<TypeDefinitionDTO>`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | Long | 类型定义ID |
| className | String | 类型的类名 |
| title / description | String | 标题 / 描述 |
| fields | List\<FieldMetaDTO\> | 类中定义的字段列表 |
| createTime / modifiedTime / creatorId / modifierId | - | 元数据 |

## CLI 映射

`vbstrat params --expr '$qu.<varId>.<字段...>' [--business <bt>] [--refresh]`（别名 `requestParams`）。

- 定义量小变动少：首次拉取缓存到 `vbstrat/context/{qu-definitions,type-definitions}.json`，之后默认读本地，`--refresh` 强制重拉。
