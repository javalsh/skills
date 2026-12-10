# query-dsl 语法（b 层）

> ⚠️ **这是三层 DSL 的 b 层（query-dsl），由 meta-dsl 拼装派生，不是 agent 直接编写的语法。** agent 要生成的是 a 层 meta-dsl，见 `knowledge/meta-dsl/meta-dsl.md`；三层关系见 `knowledge/dsl-layers.md`。本文件当前仅作知识参考。

DSL 示例位于同层 `knowledge/query-dsl/examples/` 目录。不要凭记忆补不存在的字段。

## 查询流程

1. 用户问某个语法怎么用：先把别名归一化，如 `hits score` -> `hits_score`，用 `vbstrat grammar show <syntax> [--json]` 查看分类、必要参数、样例路径和示例内容。
2. 用户问某个字段用哪个语法：先查 schema，读取字段的 `query` 数组，再对每个 query 值查 DSL 示例。命令：`vbstrat grammar for-field <businessType> <field> [--schema <schemaName>] [--json]`。
3. 用户要执行 DSL：优先从 businessType 映射 `sourceName`，也可以用显式 `sourceName`。命令：`vbstrat debug --business C_SEARCH --file <yaml-file>` 或 `vbstrat debug --source-name <sourceName> --file <yaml-file>`。

## 语法分类

原子语法是能直接作用在字段或单一条件上的查询语法：

| DSL | 常见 schema query | 用途 | 必要参数 |
|---|---|---|---|
| `match` | `match` | 字段文本/枚举匹配 | 字段名和值，或字段名下的 `query` |
| `match_boolean` | `match_boolean` | 字段布尔表达式匹配 | 字段名 + `query` |
| `range` | `range` | 数值/日期范围 | 字段名 + `gt/gte/lt/lte` 至少一个 |
| `distance` | `distance` | 经纬度距离 | 字段名 + 坐标/距离参数，按项目 demo 确认 |
| `span_near` | `span_near` | 词距/顺序匹配 | 字段名 + `query`，可选 `slop/in_order/boost/analyzer` |
| `span_score` | `span_score` | span 命中位置分段打分 | 字段名 + `query`，常配 `ranges/scores/def/slop/inOrder` |
| `ngram_match` | `ngram_match` | ngram 匹配 | 字段名 + `query` 或简写值 |
| `reverse` | `reverse` | 反向匹配 | 字段名 + `query` 或简写值 |
| `prefix` | `prefix` | 前缀匹配 | 字段名 + 查询值 |
| `payload_check` | `payload_check` | payload 条件检查 | 字段名 + query/payload 条件 |
| `payload_score` | `payload_score` | payload 打分 | 字段名 + query/payload 分数配置 |
| `payload_boost` | `payload_boost` | payload boost | 字段名 + query/boost 配置 |

复合语法需要组合原子语法或其他 query：

| DSL | 用途 | 必要参数 |
|---|---|---|
| `and` | 多条件 AND | `clauses` |
| `or` | 多条件 OR，可配 minimum_should_match | `clauses` |
| `not` | 条件取反 | `query` |
| `bool` | must/should/must_not/filter 组合 | 至少一个子句数组 |
| `dis_max` | 多分支取最高分/合并分 | `queries` 或 `clauses`，可选 `tie` |
| `boost` | 包装查询并加权/常量分 | `query` + `boost` |
| `function_score` | 函数打分 | `query` + function/score 配置 |
| `condition_score` | 条件打分 | 条件子句 + 分数配置 |
| `hits_score` | 按多个 clause 命中集合给分 | `clauses` + `hits[].hit` + `hits[].score`，可选 `limit/def` |
| `foreach` | 参数数组展开组合 query | `query` + `params` + `operator` |
| `if` | 条件式 query | condition + then/else query |
| `nested` | nested/parent-child 场景 | `path` + `query` |
| `join` | join 查询 | join 字段、目标与子 query，按 demo 确认 |
| `knn` | 向量近邻 | 向量字段 + 向量/召回参数 |

## Schema query 到 DSL

schema 字段返回的 `query` 数组可直接作为候选 DSL 语法：

```json
"query": ["match", "match_boolean", "range"]
```

回答“字段该用哪个语法”时：

- 先列出 schema 原始 `query` 候选，不要自行扩展。
- 根据用户意图推荐：精确枚举/简单文本优先 `match`；布尔表达式优先 `match_boolean`；区间条件优先 `range`；短语词距优先 `span_near`；位置分段打分优先 `span_score`。
- 给出对应 demo 路径和最小 DSL 片段。

## 执行测试

接口：

```text
POST https://zpsearch.zhaopin.com/gateway-server-pre/api/solr/dsl?sourceName={sourceName}
```

规则：

- `sourceName` 必填；可由以下规则场景映射得到。
- body 必须是完整 DSL JSON。YAML demo 需要先转 JSON 或改用 JSON demo。
- 输出 HTTP 状态码、接口返回体的精简摘要；失败时展示服务端错误，不猜测。

示例 body：

```json
{
  "select": ["ID"],
  "start": 0,
  "rows": 10,
  "query": {
    "span_near": {
      "JD_TITLE_SEG": {
        "query": "测试开发工程师"
      }
    }
  }
}
```

### sourceName 映射

| 规则场景 | businessType | sourceName |
|---|---|---|
| 职位搜索规则 | C_SEARCH | `source_solr_jd_search_pre` |
| 职位推荐规则 | C_RECOMMEND | `source_solr_jd_recommend_pre` |
| 简历搜索规则 | B_SEARCH | `source_solr_cv_search_alias_all_pre` |
| 简历推荐规则 | B_RECOMMEND | `source_solr_cv_recommend_all_pre` |
