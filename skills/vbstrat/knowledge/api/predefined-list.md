# 列预定义（predefinedDefinition#listPredefinedDefinition）

分页列某业务全部预定义。**查找/寻找预定义先用这个**：一次拿到 `id/categoryId/name/title/query/version`，便于按名称/标题查找、重名检测、确认引用参数。`PredefinedDefinitionServiceImpl#listPredefinedDefinition`

## 入参

```json
{ "businessType": "HOT_WORD", "page": { "pageNo": 1, "pageSize": 500 } }
```

POST，无需鉴权。

## 出参

`data.items[]`，每项为 `PredefinedDefinitionDTO`（字段见 [predefined-get.md](predefined-get.md)）。

## CLI 映射

`vbstrat predefined list --business <bt> [--keyword <kw>] [--page-size <n>]`

- `--keyword` 在本地按 name/title 子串过滤（不区分大小写）。
- 配置项 `metaEndpoints.predefinedList`（已接入 `/predefinedDefinition/listPredefinedDefinition`）。
