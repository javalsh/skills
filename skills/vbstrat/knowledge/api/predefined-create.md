# 创建预定义（predefinedDefinition#createPredefinedDefinition）

创建可复用的预定义 query。`PredefinedDefinitionServiceImpl#createPredefinedDefinition`

```java
PredefinedDefinitionDTO createPredefinedDefinition(CreatePredefinedDefinitionRequest request)
```

## 入参 `CreatePredefinedDefinitionRequest`

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| businessType | String | 业务类型 | ✅ `@NotBlank` |
| categoryId | Long | 分类ID | ✅ `@NotNull @Positive` |
| name | String | 名称 | ✅ `@NotBlank` |
| title | String | 标题 | ✅ `@NotBlank` |
| query | QueryDTO | 查询主体 | ✅ `@Valid @NotNull` |
| operatorId | Long | 操作人ID（自动注入） | ✅ `@NotNull @Positive` |

## 出参

`PredefinedDefinitionDTO`（字段见 [predefined-get.md](predefined-get.md)）。

## CLI 映射

`vbstrat predefined create --business <bt> --category <id> --name "<name>" --title "<title>" --operator <operatorId> --query-file <query.json> [--dry-run]`

- **写操作**：先 `predefined categories --business <bt>` 选 categoryId → `--dry-run` 回显请求体给用户确认 → 创建。
- 实际创建前**自动重名检测**：按 `businessType+categoryId+name` 查一次，已存在则不创建，展示已有预定义并提示换名（`--dry-run` 不触发检测）。
- `categoryId`/`operatorId` 发请求时自动转字符串。分类列表接口为 `predefinedCategory/listPredefinedCategory`。
