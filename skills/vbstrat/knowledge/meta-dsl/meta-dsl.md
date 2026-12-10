# meta dsl 语法规范

> **这是 agent 最终要生成、保存、上传的语法（三层 DSL 的 a 层，见 dsl-layers.md）。**
> 对应 Java 源码 `java-s-meta` 的 `com.zhaopin.search.meta.bo.dsl` 包。
> 生成的 meta dsl 序列化为 JSON，塞进 `HumanStrategyDTO` 经 `createHumanStrategyPatch` 上传（见 api/strategy-create-patch.md）。
> 字段以源码为准，**禁止臆造字段或语法**；不确定时回查 BO 类。

## 约定

- **`HumanExpressionBO` 类型字段** = 人类表达式，可写字面量、也可引用 qu 入参 `$qu.xxx` 或上下文变量，求值在下游（b 层）完成。文中标注 `表达式`。其取值字符串本质是 **OGNL 表达式**（`$qu`/`$request`/`$dynamic`/`$node` + `CollectionUtils`/`StringUtils`/`NumberUtils` 等辅助函数）；完整语法、辅助函数库与**提前编译必须判空**的避坑见 **[query-expression-ognl.md](query-expression-ognl.md)**。⚠️ 它是策略里的**第 4 套表达式**，与 `rerank.expression`(exp4j)、`script` func 的 `source`(FunctionQuery)、`foreach` 的 func 函数(ValueSourceParser，见 **[../query-dsl/foreach-functions.md](../query-dsl/foreach-functions.md)**) **都不是同一套引擎，别混用**。
- **`enabled`（HumanExpressionBO）**：几乎所有 query 都有，布尔表达式控制该子句是否生效，不写默认生效。
- **`watchName` / `description`**：观察点名 / 描述，可选，用于调试。
- query 类的 JSON 形态统一是 `{ "<语法名>": { ... } }`，由外层 `QueryBO` 这个 oneof 包装挑选。

## ⚠️ 两种 JSON 形态：BO 形态(a层) vs generateDsl 形态(b层)

**这是最容易踩的坑。** 同一个语法有两种序列化形态，**agent 写策略只用 BO 形态**：

| | BO 形态（a 层，**agent 用这个**） | generateDsl 形态（b 层，编译产物，agent 不写） |
|---|---|---|
| 出现在 | `strategy.json`、预定义 `query`、本框架 `examples/*.json` | 下游编译后的 query-dsl/solr-dsl |
| 来源 | Java BO 类的 Jackson 字段名 | BO 的 `generateDsl()` 方法 `object.put(...)` |
| 命名 | **全 camelCase**：`payloadScore`/`matchBoolean`/`ngramMatch`/`spanNear`/`spanScore`/`payloadCheck`/`payloadBoost`/`disMax`/`hitsScore`/`matchAll` | 多为 snake_case：`payload_score`/`match_boolean`/`span_near`… |
| 字段写法 | `fieldName` 单列 + 值用 `{"expression":{"expression":"..."}}` 包一层 | 字段名作 key：`{"FIELD":{"query":"..."}}` |

**BO 形态的原子 query 通用骨架**（务必照此写，**不要**用"字段名作 key"的紧凑形态）：

```json
{ "match": { "fieldName": "CV_PROTECTED_TYPE", "expression": { "expression": "1" }, "operator": "or", "miniTerm": { "expression": "1" } } }
```

- `fieldName`：字段名（字符串，平级，**不是** key）。
- 取值类字段（query 值、上下、上界等）是 `HumanExpressionBO`，形态 `{"expression":"<值或$qu.x>"}`，常见外层名 `expression`/`query`/`lower`/`upper`/`key`/`value`/`boostExpression`/`source`。
- 复合 query（and/or/not/disMax）用 `{"clauses":[ ...子query... ]}`。

> **本文档下方"二、query 语法"小节里的紧凑示例（如 `{"match":{"JD_TITLE_SEG":{"query":...}}}`）是 b 层/旧示意写法，写 strategy.json 时一律改用上面的 BO 形态。**每个语法的**真实 BO 形态样例见 `examples/<语法>.json`（已用真实策略提炼）**，第五节也给了下载形态速查。

---

# 一、顶层结构 RecallDslBO

一个召回节点的完整配置。序列化 JSON 的 key 顺序与含义：

| JSON key | 来源字段 | 类型 | 说明 |
|---|---|---|---|
| `select` | select | SelectBO | 输出字段列表 |
| `filter` | filter | FilterBO | 过滤（不打分，筛文档） |
| `query` | query | QueryBO | 召回 + 打分主体 |
| `sort` | sort | ListSortBO | 排序 |
| `aggs` | aggregate | AggregateBO | 聚合 |
| `rank` | rank | RankBO | 一排（粗排打分） |
| `rerank` | rerank | RerankBO | 二排（重排打分） |
| `group` | group | GroupBO | 分组统计 |
| `facet` | facet | List\<FacetBO\> | 分面统计 |
| `model` | nebulaGrammarModel | enum | Nebula 语法模式名 |
| `rows` | limit / dynamic | Integer/表达式 | 召回最大数；dynamic 时为 `$dynamic.rule.limit` |
| `start` | （固定） | int | 恒为 `0` |

顶层还有不进 dsl-json、但属补丁元信息的字段：`name`(节点名)、`weight`(权重)、`extraScore`(附加分)、`scoreLimit`(保留高于此分)、`condition`(生效表达式)、`description`、`policyType`(分区策略)、`uuStrategyId`、`partitions`(分区)、`dynamic`(动态调参)。

最小 demo：

```json
{
  "select": { "clauses": [ { "stringQuery": { "fieldName": "ID" } }, { "stringQuery": { "fieldName": "score" } } ] },
  "filter": { "clauses": [ { "match": { "fieldName": "CV_PROTECTED_TYPE", "expression": { "expression": "1" }, "operator": "or" } } ], "enableGlobal": true },
  "query": { "match": { "fieldName": "CV_JOB_NAME_LAST", "expression": { "expression": "{{keyword}}" }, "operator": "and" } },
  "sort": { "clauses": [ { "scoreSort": { "asc": false } } ] },
  "rows": 100,
  "start": 0
}
```

> ⚠️ **两种 JSON 形态，别混用**：上面是**紧凑/上传形态**（`select` 是字符串数组、`sort` 是 `{field:DESC}`）。
> 但 `strategy get` **下载下来的 `strategy.json` 用的是展开的 BO 形态**（`{clauses:[...]}` 包裹）。
> **在已下载的 strategy.json 上本地改节点时，必须照它现有的 BO 形态写**，否则结构不一致。两种形态对照见下方「五、下载形态 (BO) 速查」。

---

# 二、query 语法（30 种）

外层 `QueryBO` 是 oneof：填哪个字段就用哪种语法。字段名 → 语法名映射见下各节标题。

## 原子语法（直接作用于字段）

### match — 文本匹配
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | 字段名 | ✅ |
| expression | 表达式 | 查询值 | ✅ |
| operator | String | AND/OR | |
| analyzer | String | 分词器 | |
| miniTerm | 表达式 | 最低命中个数 → `minimum_should_match` | |
| boost | Double | 权重 | |
| similarity | SimilarityBO | 相似度打分模式 | |

```json
{ "match": { "fieldName": "CV_PROTECTED_TYPE", "expression": { "expression": "1" }, "operator": "or", "miniTerm": { "expression": "1" } } }
```
> 真实样例 `examples/match.json`（B 端屏蔽标识匹配）。

### matchBoolean — 布尔表达式匹配
| 字段 | 类型 | 必填 |
|---|---|---|
| fieldName | String | ✅ |
| expression | 表达式 | ✅ |

```json
{ "matchBoolean": { "fieldName": "JD_FLAG", "expression": { "expression": "$qu.flag" }, "operator": "and" } }
```

### ngramMatch — N元组匹配
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | | ✅ |
| expression | 表达式 | 查询值 | ✅ |
| minGramSize | Integer | 最小词长 → `min_gram_size` | |
| maxGramSize | Integer | 最大词长 → `max_gram_size` | |

```json
{ "ngramMatch": { "fieldName": "CV_EXCLUSIVE_KEYWORD_WS", "expression": { "expression": "GetExcludeCompany.eval($request.excludeOrgNames,$qu.org.orgName)" } } }
```

### range — 范围
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | | ✅ |
| lower / upper | 表达式 | 下界 / 上界 | 至少一个 |
| includingLower / includingUpper | Boolean | 是否含界 → gte/gt、lte/lt | |

```json
{ "range": { "fieldName": "CV_WORK_YEAR_MONTH", "includingLower": true, "includingUpper": true, "lower": { "expression": "{{multiFilterWorkYearLower}}" }, "upper": { "expression": "{{multiFilterWorkYearUpper}}" } } }
```
> 真实样例 `examples/range.json`。`{{xxx}}` 是 foreach 参数占位。

### prefix — 前缀
| 字段 | 类型 | 必填 |
|---|---|---|
| fieldName | String | ✅ |
| query | 表达式 | ✅ |

```json
{ "prefix": { "fieldName": "JD_TITLE", "expression": { "expression": "$qu.query" } } }  // 注: 下载数据未见, 按 BO 推断
```

### exists — 字段存在
| 字段 | 类型 | 必填 |
|---|---|---|
| fieldName | String | ✅ |
| operator | String | ✅ |

```json
{ "exists": { "fieldName": "JD_LOGO", "operator": "exists" } }  // 注: 下载数据未见, 按 BO 推断
```

### distance — 经纬度距离
| 字段 | 类型 | 必填 |
|---|---|---|
| fieldName | String | ✅ |
| distance | 表达式 | ✅ |
| longitude / latitude | 表达式 | ✅ |

```json
{ "distance": { "expression": "GetJsonPathValue.eval($request,\"location.distance\",5)" } }
```

### spanNear — 词距/顺序匹配
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | | ✅ |
| expression | 表达式 | 查询值 | ✅ |
| slop | Integer | 最大间隔 | |
| inOrder | Boolean | 仅正序 → `in_order` | |
| analyzer | String | 分词器 | |
| boost | Double | 权重 | |

```json
{ "spanNear": { "fieldName": "CV_JOB_NAME_LAST", "expression": { "expression": "{{keyword}}" }, "inOrder": true, "slop": 0 } }
```

### spanScore — span 分段打分
spanNear 全部字段 + 打分配置：

| 额外字段 | 类型 | 说明 |
|---|---|---|
| ranges | List\<String\> | 按步长的得分区间 |
| scores | List\<Double\> | 对应得分 |
| def | Double | 仅 1 个 term 时默认得分 |

```json
{ "spanScore": { "fieldName": "CV_JOB_NAME_LAST", "expression": { "expression": "{{word}}" }, "ranges": ["0","1,5"], "scores": [3000,2000,2000], "slop": 10, "def": 3000 } }
```

### reverse — 反向匹配
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | | ✅ |
| expression | 表达式 | 查询值 | ✅ |
| analyzer | String | 分词器 | |
| type | String | 类型 | |

```json
{ "reverse": { "fieldName": "JD_TITLE", "expression": { "expression": "$qu.query" } } }  // 注: 下载数据未见, 按 BO 推断
```

### payloadCheck — payload 条件检查
| 字段 | 类型 | 必填 |
|---|---|---|
| fieldName | String | ✅ |
| key | 表达式 | ✅ |
| value | 表达式 | ✅ → `val` |

```json
{ "payloadCheck": { "fieldName": "CV_FEATURE_CHAT_PAYLOAD", "key": { "expression": "1.0D" }, "value": { "expression": "0" } } }
```

### payloadScore — payload 打分
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | | ✅ |
| expression | 表达式 | 查询值 | ✅ |
| operator | String | 操作符 | |
| function | String | 权重计算法（如 average） | |

```json
{ "payloadScore": { "fieldName": "HOT_WORD_PAYLOADS", "expression": { "expression": "$request.keyword" }, "operator": "and" } }
```

### payloadBoost — payload boost
payloadScore 字段 + `calculate`（query 与 index 权重计算关系）：

```json
{ "payloadBoost": { "fieldName": "JD_TAG", "expression": { "expression": "$qu.tags" }, "operator": "contains", "function": "max", "calculate": "multiply" } }  // 注: 下载数据未见, 按 BO 推断
```

### knn — 向量近邻
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| fieldName | String | | ✅ |
| topK | Integer | 取前 K | ✅ |
| query | 表达式 | 向量数组表达式 | ✅ |

```json
{ "knn": { "fieldName": "CV_VECTOR_EXP3_V2", "query": { "expression": "$qu.searchVectorForB.vectors" }, "topK": 400 } }
```

### value — 按名引用值
| 字段 | 类型 | 必填 |
|---|---|---|
| name | String | ✅ |

```json
{ "value": { "name": "myValue" } }
```

### script — 脚本查询
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| lang | String | 语言（如 painless） | ✅ |
| source | 表达式 | 脚本源码 | ✅ |
| queryArguments | List\<NamedQueryBO\> | query 参数 → `query_params` | |
| expressionArguments | List\<Named表达式\> | 值参数 → `value_params` | |

```json
{ "script": { "lang": "painless", "source": "doc['x'].value > params.t", "value_params": { "t": 100 } } }
```

## 复合语法（组合子查询）

### and / or / not / disMax — clauses 数组
四者结构相同：`clauses: List<QueryBO>`（+ `enabled`）。
- `and`：全部满足（交集）
- `or`：任一满足（并集）
- `not`：取反（补集）
- `dis_max`：多分支取最高分

```json
{ "and": { "clauses": [ { "match": {} }, { "range": {} } ] } }
{ "disMax": { "clauses": [ { "knn": { "fieldName": "CV_VECTOR_EXP1_V2", "query": { "expression": "$qu.searchVectorForB.vectors" }, "topK": 400 } }, { "knn": { "fieldName": "CV_VECTOR_EXP2_V2", "query": { "expression": "$qu.searchVectorForB.vectors" }, "topK": 400 } } ] } }
```

### bool — must / should
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| must | QueryBO | 必须满足 | ✅ |
| should | List\<QueryBO\> | 应满足 | |
| minMatchChildQuery | 表达式 | `minimum_should_match` | |

```json
{ "bool": { "must": { "match": {} }, "should": [ { "range": {} } ], "minimum_should_match": 1 } }
```

### boost — 加权/常量分
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| query | QueryBO | 被包装查询 | ✅ |
| boost / boostExpression | Double/表达式 | 权重 | |
| constant / constantExpression | Double/表达式 | 常量分 | |
| function | String | query 与 index 权重计算关系（有则输出 `function_score`） | |

```json
{ "boost": { "boostExpression": { "expression": "GetJsonPathValue.eval($dynamic.context.queryDetail,\"should.query.skillClear.score\",0)" }, "function": "REPLACE", "query": { "predefined": { "categoryId": 20, "name": "UU.【技能明确】", "version": 6, "watchId": "503253..." } } } }
```

### condition — 条件打分
| 字段 | 类型 | 必填 |
|---|---|---|
| query | QueryBO | ✅ |
| score | String | |

```json
{ "condition": { "expression": "$dynamic.rule.filter.filterAge.options.filterAge!=null" } }
```

### hitsScore — 命中集合打分
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| clauses | List\<QueryBO\> | 候选子查询 | ✅ |
| hits | List\<HitScoreBO\> | 命中规则 | ✅ |
| defaultScore | Double | 默认得分 → `def` | |

`HitScoreBO`：`indexes`(子查询序号,从1开始→`hit`)、`score`(得分)、`limit`(最大文档数)、`description`。

```json
{ "hitsScore": { "clauses": [ { "when": { "condition": { "expression": "$dynamic.rule.query.options.desiredJobTypeDefinite_1" }, "query": { "predefined": { "categoryId": 35, "name": "UU.【期望-职类-明确】", "version": 5, "watchId": "ef7a98..." } }, "watchId": "8d382e..." } } ], "hits": [], "defaultScore": 1, "dynamic": true } }
```

### foreach — 参数循环展开

把一个**列表表达式**展开成多份子查询，再用 `operator` 把这些子查询拼起来。是召回里高频语法（已下载策略/预定义中 **403 处**）。

| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| operator | String | 各循环项之间的关系，`and`/`or`（大小写都接受，4 种写法都在用：`and`/`AND`/`or`/`OR`） | ✅ |
| params | **数组**，每项 `{ name, expression }` | 循环变量定义；`name` 是占位名，`expression` 求值出**列表**供逐项展开 | ✅ |
| query | QueryBO | 子查询模板，里面用 `{{name}}` 引用 params 的当前项 | ✅ |
| minMatchChildQuery | 表达式 | 命中下限 → `minimum_should_match` | |

> ⚠️ BO 形态（strategy.json）里 **`params` 是数组**：`[ { "name": "x", "expression": { "expression": "<列表表达式>" } } ]`（420/420 项都是 `{expression:{expression:...}}` 双层包裹）。源码 `ForeachQueryBO` 里声明的 `Map<String,表达式>` 是 b 层 generateDsl 形态，**写策略不要用 map 写法**。

**最简形态**（单 param，query 里用 `{{name}}` 占位）—— 真实样例 `examples/foreach.json`：

```json
{ "foreach": {
  "operator": "or",
  "params": [ { "name": "org_label", "expression": { "expression": "$request.orgLabels" } } ],
  "query": { "match": { "fieldName": "CV_ORG_RANK_TAGS", "expression": { "expression": "{{org_label}}" }, "operator": "and" } }
} }
```
语义：把 `$request.orgLabels`（一个列表）逐项取出，每项填进 `{{org_label}}` 生成一个 match，再用 `or` 连接。

#### params.expression 能写什么（真实用法归类）

`expression` 是 `HumanExpressionBO`，要求**求值结果是一个集合/列表**。实测用到的形态：

| 形态 | 真实例子 | 说明 |
|---|---|---|
| **上下文/入参取值**（直接是列表字段） | `$request.orgLabels`、`$request.majors`、`$qu.configuration.bSearchRecallData.entityIntentGroups`、`$dynamic.context.multiFilterWorkYearLower` | 最常见。`$request.*` / `$qu.*` / `$dynamic.context.*` 指向一个 List |
| **`getByKey('{{外层param}}', '字段名')`** | `getByKey('{{entityIntentGroup}}', 'entities')`、`getByKey('{{entity}}','jobLevel3Codes')` | **嵌套 foreach 专用**：从外层循环项这个对象里取出名为某字段的子列表。出现 135 次，是嵌套召回的核心 |
| **函数 `.eval/.evalList/.evalMap` 调用** | `GetJsonPathValue.eval($qu.aiChatFeatureRebuild.rebuildTags,'crossEducationSchoolTypeEduType.clearPos',CollectionUtils.listOf())`、`GetBSearchQueryKgIdList.evalList($request.keyword.orgName,$qu.orgKeywordKnowledge,2)`、`GetBSearchQueryWordList.evalMap($request.keyword)` | 调函数算出列表。`CollectionUtils.listOf()` 常作兜底默认值 |
| **三元 + SpEL 投影** | `CollectionUtils.isEmpty($qu.searchKeywordKeyOrg.items)?'99999':$qu.searchKeywordKeyOrg.items.{#list=#this.orgId,#list}` | 空集合给兜底值；`list.{#this.xxx}` 是 SpEL 投影，从对象列表抽某字段成新列表 |

观察到的辅助函数（params 表达式里）：`getByKey`(135)、`Xxx.eval`(20)、`CollectionUtils.listOf`(15)、`evalMap`(6)、`CollectionUtils.isNotEmpty/isEmpty`、`evalList`、`CollectionUtils.joinToString`。

##### 内置 func 函数清单 → 见 query-dsl

> func 表达式层（`ValueSourceParser`）的**函数全集、每个参数的引号/类型约束、报错诊断矩阵与修复速查**已统一收在 **[../query-dsl/foreach-functions.md](../query-dsl/foreach-functions.md)**，本文不再重复。常用：`getByKey`(135)、`get`/`getByIndex`、`containsAny`、`equals`、`not`、`and`/`or`、`gt`/`lt` 系列、`isNull`/`isNotNull`、`contains`/`startsWith`/`endsWith`/`matches`，**可任意嵌套**（如 `not(equals(...))`、`equals(get('职位,技能',0),'职位')`）。
>
> ⚠️ 这套 func 函数是 **dsl-api 的 `ValueSourceParser`**，与 rerank 的两套引擎（`Exp4jUtil` 的 exp4j、Solr FunctionQuery）以及本文 `HumanExpressionBO` 的 OGNL **都不是同一个**，别混用；只在 foreach 的 func 表达式（`params.expression` 及 `query` 里 `lang: func`）里有效。

#### query 体里能写什么

`query` 是任意 QueryBO（不止 match）。实测分布：`spanNear`(161)、`foreach`(74，**嵌套**)、`when`(42)、`and`(32)、`or`(29)、`boost`(18)、`match`(16)、`nested`(13)、`disMax`(9)、`predefined`(5)、`bool/spanScore/payloadCheck` 少量。`{{name}}` 占位在真实数据中**只出现在内层 query 的 `expression` 字段**（676 处），即用来填查询值；不要拿它拼 `fieldName`。

#### 多 param（并行 lockstep）

params 可有多项，**同一索引并行取值**（不是笛卡尔积），常用 SpEL 从同一份 items 投影出多列：

```json
{ "foreach": {
  "operator": "OR",
  "params": [
    { "name": "orgId",    "expression": { "expression": "CollectionUtils.isEmpty($qu.searchKeywordKeyOrg.items)?'99999':$qu.searchKeywordKeyOrg.items.{#list=#this.orgId,#list}" } },
    { "name": "jobTypes", "expression": { "expression": "CollectionUtils.isEmpty($qu.searchKeywordKeyOrg.items)?'99999':$qu.searchKeywordKeyOrg.items.{#list=#this.jobTypes,CollectionUtils.joinToString(#list)}" } }
  ],
  "query": { "and": { "clauses": [
    { "match": { "fieldName": "SOU_COMPANY_AUTOID", "expression": { "expression": "{{orgId}}" }, "operator": "or" } },
    { "match": { "fieldName": "JD_JOB_LEVEL3", "expression": { "expression": "{{jobTypes}}" }, "operator": "or" } }
  ] } }
} }
```

#### 嵌套 foreach（外层产组、内层钻取）

114/403 的 foreach 内层还是 foreach。典型：外层遍历"意图组"列表，内层用 `getByKey('{{外层项}}', '子字段')` 钻进每组的子列表，再展开成实际查询/预定义：

```json
{ "foreach": {
  "operator": "or",
  "params": [ { "name": "entityIntentGroup", "expression": { "expression": "$qu.configuration.bSearchRecallData.entityIntentGroups" } } ],
  "query": { "foreach": {
    "operator": "or",
    "params": [ { "name": "entity", "expression": { "expression": "getByKey('{{entityIntentGroup}}', 'entities')" } } ],
    "query": { "predefined": { "categoryId": 104, "name": "kwd-dq1-能干-属性词筛选-qu", "version": 2, "watchId": "8b0120d1..." } }
  } }
} }
```

> 嵌套规律：**外层 param 的列表项是对象**，内层用 `getByKey('{{外层name}}','属性')` 取该对象下的子列表；占位符可跨层引用（内层 expression 里写 `{{外层name}}`）。

### when — 条件式启用
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| condition | 表达式 | 生效条件 | ✅ |
| query | QueryBO | 命中后的子查询 → `then` | ✅ |

```json
{ "when": { "condition": "$qu.city == 1", "then": { "match": {} } } }
```

### nested — 嵌套/子索引
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| path | String | 嵌套路径 | ✅ |
| query | QueryBO | 子查询 | ✅ |
| scoreMode | String | 打分模式 → `score_mode` | |

```json
{ "nested": { "path": "skills", "query": { "match": {} }, "score_mode": "avg" } }
```

### join — 跨索引关联
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| tag | EntityBO | 标签实体 | |
| path | EntityBO | 路径实体 | |
| nextList | List\<JoinQueryBO\> | 子关联 → `next` | |
| scoreMode | String | `score_mode` | |

`EntityBO`：`name`、`alias`、`limit`、`select`(List\<String\>)、`where`(QueryBO)。

```json
{ "join": { "tag": { "name": "t" }, "path": { "name": "p" }, "score_mode": "sum" } }
```

### dynamic — 动态生成查询
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| expression | 表达式 | 求值结果本身是一段查询语法 | ✅ |

### predefined — 引用预定义
| 字段 | 类型 | 说明 | 必填 |
|---|---|---|---|
| name | String | 预定义名 | ✅ |
| categoryId | Long | 分类ID | ✅ |
| version | Integer | 版本号 | ✅ |

引用 `createPredefinedDefinition` 创建的预定义 query（见 api/predefined-create.md）。

### matchAll — 匹配所有
无字段，输出 `{ "match_all": {} }`。query 为空时的默认值。

---

# 三、结构语法

## select — 输出字段
`SelectBO.clauses: List<SelectQueryBO>` → JSON 数组。每项二选一：
- **stringQuery**（`SelectStringQueryBO.fieldName`）→ 直接输出字段名字符串 `"JD_ID"`
- **functionQuery**（`SelectFunctionQueryBO`：`query`(QueryBO) + `alias`）→ `{ "query": {...}, "alias": "x" }`

```json
"select": { "clauses": [ { "stringQuery": { "fieldName": "ID" } }, { "functionQuery": { "alias": "m", "query": { "match": {} } } } ] }
```

## filter — 过滤
`FilterBO.clauses: List<QueryBO>`（+ `enableGlobal` 全局过滤开关）→ QueryBO 数组。单元素且为 and 时展开其内部 clauses。不打分，只筛文档。

```json
"filter": { "clauses": [ { "range": { "fieldName": "CV_WORK_YEAR_MONTH", "includingLower": true, "lower": { "expression": "0" } } } ], "enableGlobal": true }
```

## sort — 排序
`ListSortBO.clauses: List<SortBO>` → 数组。每项 `SortBO` 三选一（均含基类 `asc`、`enabled`）：

| 类型 | 字段 | JSON 形态 |
|---|---|---|
| scoreSort | （基类） | `{ "score": "ASC/DESC" }` 或 `{ "_score": { "order": "...", "enabled": "..." } }` |
| fieldSort | fieldName | `{ "<field>": "ASC/DESC" }` 或带 `order/enabled` 对象 |
| distanceSort | fieldName, distance, longitude, latitude | `{ "_geo_distance": { "<field>": { "lon": "...", "lat": "..." }, "order": "..." } }` |

```json
"sort": { "clauses": [ { "scoreSort": { "asc": false } }, { "fieldSort": { "fieldName": "HOT_CLICK", "asc": false } } ] }
```

## rank — 一排（粗排打分）
`RankBO`：
- `features: Map<String,QueryBO>` → `features` 数组，每特征一对象 `{ "<name>": {query} }`
- `transforms: Map<String,QueryBO>` → `transforms` 数组（同上）
- `conditions: List<ConditionBO>` → `conditions` 数组

`ConditionBO`：`query`(QueryBO，空则 match_all)、`score`(String)、`description`。

```json
"rank": {
  "features": [ { "f1": { "script": {} } } ],
  "conditions": [ { "query": { "match_all": {} }, "score": "10000" } ]
}
```

## rerank — 二排（重排打分）
`RerankBO`：

| 字段 | 类型 | JSON key（BO形态） | 说明 |
|---|---|---|---|
| features | Map\<String,QueryBO\> | `features` | 命名特征：key=特征名，value=任意 QueryBO（常为 `script`/`predefined`/`when`/`match`） |
| firstCutoff | Double | `firstCutoff` | 准入分，低于丢弃 |
| rerankDocs | Integer | `rerankDocs` | 单分片最多重排数（实测常 2000） |
| expression | String | `expression` | **最终打分表达式**：用算术/函数把各 `features` 的特征名组合成一个分 |
| limits | List | `limits` | 重排限制（常为 `[]`） |
| dynamic | Boolean | `dynamic` | 动态调参 |
| enabled | 表达式 | `enabled` | 是否启用 |

**机制**：`features` 里每个 key 定义一个特征（算出一个数或子查询命中分），`expression` 再把这些**特征名当变量**做四则/函数运算得到最终重排分。真实样例 `examples/rerank.json`（C搜职位二排，随机分 + 加油包/超火加权）：

```json
"rerank": {
  "expression": "randomScore + is_supplement * 10000 + is_superhot * 20000",
  "features": {
    "randomScore": { "script": { "lang": "func", "source": { "expression": "\"rand(10000)\"" }, "expressionArguments": [], "queryArguments": [] } },
    "is_superhot":  { "predefined": { "categoryId": 67, "name": "【feature-jd-是超火】", "version": 6, "watchId": "1917c29c..." } },
    "is_supplement":{ "predefined": { "categoryId": 67, "name": "【feature-jd-是加油包pro】", "version": 5, "watchId": "46097e39..." } }
  },
  "limits": []
}
```
> `expression` 里的 `randomScore`/`is_supplement`/`is_superhot` 就是上面 `features` 的 key。预定义型特征命中得 1、不命中得 0，于是 `is_superhot*20000` = 超火职位加 2 万分。

#### 总分模型（务必理解，最易错）

**最终得分 = q 的召回得分 + rerank 得分**，二者自动相加，**不用在 `expression` 里显式写 `_score`**。

- 🔒 **命名铁律**：`expression` 顶层里能出现的标识符，**只有两类**——(1) `features` 里定义过的特征名；(2) 唯一内置变量 **`_score`**（系统自动注入的 q 得分）。除此之外**不存在任何其他内置变量**。名字必须**一字不差是 `_score`**：前后各一个下划线，中间 `score`。**写成 `score`、`_score_`、`Score`、`qscore` 等一律是错的、会直接报错**。
- 🚫 **错误示例 A（变量名写错 + 重复叠加 q 分）**——这是最近真实写错的：
  ```json
  // ❌ 两处错：① 顶层 expression 写了 score（应是 _score 且本就不该出现）；② q 分自动叠加，不该再 +q 分
  "rerank": { "expression": "score + freshnessScore", "features": { "freshnessScore": { "script": {...} } } }
  ```
  正确：q 分系统自动加，`expression` **只写 rerank 增量**：
  ```json
  "rerank": { "expression": "freshnessScore", "features": { "freshnessScore": { "script": {...} } } }
  // 最终分 = _score(q分) + freshnessScore，系统自动完成
  ```

- **`_score`** = 上游 q（召回/粗排）的得分，**rerank 表达式里默认就内嵌了这个变量，开箱即用**，常用于在 `expression` 里判断 q 分高低来决定其他特征怎么算。**只能在 `expression` 里引用，绝对禁止在 `features` 里再定义一个 `_score`**（它不是特征，是已有的 q 分）。
- 🚫 **错误示例 B（把 `_score` 当成一个 feature、用 script 把它"再取一遍"）**：
  ```json
  // ❌ 错误：_score 已是内置变量，features 里再定义就是重复造、且会污染特征表
  "features": {
    "_score": { "script": { "lang": "func", "source": { "expression": "\"_score\"" }, "expressionArguments": [], "queryArguments": [] } }
  }
  ```
  正确做法：**features 里不要出现 `_score` 这个 key**，要用到 q 分时直接在 `expression` 字符串里写 `_score` 即可（如 `if(_score > 1000, is_superhot * 20000, 0)`）。
- **`expression` 的求值结果 = rerank 得分**，会被**自动叠加到 `_score` 之上**。所以正常写法是只写增量特征，如 `is_supplement * 10000 + is_superhot * 20000`，系统等价于算 `_score + (该表达式)`。
- 因此**不要**写成 `_score + is_supplement * 10000 + ...`——那会把 q 分重复计一次。仅当你要**改变 q 分的参与方式**（如缩放/封顶 `min(_score, 50000) + ...`、或完全替代 q 分）时才在 `expression` 里显式引用 `_score`。
- **`firstCutoff`**：重排**准入分**，q 得分（`_score`）低于该值的文档直接丢弃、不进入重排。

```json
// 推荐：只写增量，q 分自动叠加
"rerank": { "expression": "is_supplement * 10000 + is_superhot * 20000", "firstCutoff": 1000, "features": { ... } }
// 等价于最终分 = _score + is_supplement*10000 + is_superhot*20000，且 _score<1000 的文档被准入分丢弃
```

> ⚠️ **两套语法严禁混淆**（重叠函数名 `sum`/`max`/`if`… 语义不同）：
> - **`rerank.expression`** = **exp4j**（`Exp4jUtil`），变量是 features 的 key，纯标量算术。完整函数表见 **[rerank-exp4j-expression.md](rerank-exp4j-expression.md)**。
> - **`script` 且 `lang=func` 的 `source`** = **Solr/Lucene FunctionQuery**，作用于字段/doc。完整函数表见 **[script-func-functionquery.md](script-func-functionquery.md)**。

### script — 打分脚本（lang=func，写 Lucene/Solr query function）

`features` 里最常见的特征是 `script`：

| 字段 | 说明 |
|---|---|
| lang | 固定 `func`（Solr FunctionQuery 语法） |
| source | 表达式（HumanExpressionBO），**值是一段被引号包住的函数表达式字符串**，如 `"\"rand(10000)\""` |
| expressionArguments / queryArguments | 实测基本为 `[]` |

> `source.expression` 的值本身常带一层转义双引号（`"\"...\""`），因为它最终作为字符串字面量喂给 Solr 的 `func` 解析器。里面写的就是 **Lucene/Solr ValueSource 函数**（外加本仓 Solr 插件 `Exp4jUtil` 注册的算子函数）。

#### script 里可用的函数（按真实策略提炼 + Solr 插件源码 `Exp4jUtil.java`）

**A. Lucene/Solr 标准 ValueSource 函数**（FunctionQuery 内置，实测在用）：

| 函数 | 含义 | 真实用例 |
|---|---|---|
| `sum(a,b,...)` / `sub(a,b)` / `div(a,b)` / `mul(a,b)` / `product(a,b)` | 加 / 减 / 除 / 乘 | `sub(1, div(div(ms(NOW,CV_ACTIVE_TIME_LAST_UTC),3600000),25))` |
| `ms(a,b)` | 两个时间毫秒差（`NOW` 与某时间字段） | `ms(NOW,CV_ACTIVE_TIME_LAST_UTC)` → 距今毫秒 |
| `max(...)` / `min(...)` | 取大 / 取小 | `max(cosineFloats(...),cosineFloats(...))` |
| `sqrt(x)` / `log(x)` / `floor(x)` / `abs(x)` / `pow(a,b)` | 数学 | — |
| `def(x, fallback)` | x 无值时取兜底 | `def(max(cosineFloats(...)), 0)` |
| `exists(field)` | 字段是否有值 | — |
| `payload(field, ...)` | 取 payload 值 | — |
| `query({!lucene ...})` | **把一个子查询的命中分当数值**用 | `query({!lucene df=CV_EDU_LEVEL_CODE v='...'})` |
| `vectorSimilarity(FLOAT32, COSINE, <向量字段>, <向量>)` | 向量相似度 | `vectorSimilarity(FLOAT32, COSINE, CV_VECTOR_WHOLE_I2I_V2, ...)` |
| `cosineFloats(<向量字段>, <向量>, n)` | 余弦相似 | `cosineFloats(CV_VECTOR_EXP1_V2, {{queryVectorStr}}, 1)` |
| `rand(n)` | 随机数 | `rand(10000)` |

**B. 比较/逻辑/区间映射**：`script` 的 `source` 是 **FunctionQuery**，用标准布尔函数（`if`/`and`/`or`/`exists`/`gt`…）和本仓自定义 `eq`/`gt`/`sub`/`cosineFloats`/`randomInt`/`isCollection`。**完整清单与签名见 [script-func-functionquery.md](script-func-functionquery.md)。**

> ⚠️ **别把 `Exp4jUtil` 的算子函数（`map`/`//`/`>:`/`&==` 等）写进 `script` 的 `source`**——那些是 `rerank.expression` 的 exp4j 语法，**不是** FunctionQuery，见 [rerank-exp4j-expression.md](rerank-exp4j-expression.md)。两层求值引擎不同，函数集只是名字偶有重叠。

**两种 source 写法**（都真实存在，58 纯函数 / 3 含 query 子查询）：
- 纯打分函数：`"sub(1, div(div(ms(NOW,CV_ACTIVE_TIME_LAST_UTC),3600000),25))"`（活跃时间衰减分）
- 嵌子查询命中：`"if(query({!lucene v=\"+({!match f='CV_EDU_PROJECT_TYPE_TAG' v='9'} AND {!match f='CV_EDU_UPGRADE_FLAG' v='0'})\"}),1,0)"`（命中专升本则 1）
- 配合 `$dynamic.context.*` 动态注入：`String.format("vectorSimilarity(FLOAT32, COSINE, CV_VECTOR_WHOLE_I2I_V2, %s)", StringUtils.toString($dynamic.context.i2iVectorTop10_9,"-"))`

`RerankLimitBO`：`min`(含)、`max`(不含)、`limit`(最大文档数)。

## group — 分组统计
| 字段 | JSON key | 说明 |
|---|---|---|
| fieldNameExpression | `field` | 分组字段表达式（`fieldName` 已废弃，用表达式版） |
| rows | `rows` | 每组最大文档数 |
| sort | `sort` | 组内排序（ListSortBO） |
| ngroups | `ngroups` | 是否返回桶总数 |
| flatten | - | 是否展平 |

```json
"group": { "fieldName": { "expression": "StringUtils.defaultIfEmpty($request.groupField,\"SOU_COMPANY_ID\")" }, "rows": 3, "sort": { "clauses": [ { "scoreSort": { "asc": false } } ] } }
```

## facet — 分面统计
`List<FacetBO>`，每项：

| 字段 | JSON key | 说明 |
|---|---|---|
| fieldName | `field` | 字段 |
| minDocCount | `min_doc_count` | 最小文档数 |
| size | `size` | 桶数量 |
| enabled | `enabled` | 是否启用 |

```json
"facet": [ { "field": "JD_CITY", "size": 50 } ]
```

## aggregate — 聚合
`AggregateBO.clauses: List<AggregateItemBO>` → JSON 对象，每项以 `name` 为 key。
`AggregateItemBO`：`name`、`type`、`fieldName`(→`field`)、`minDocCount`(→`min_doc_count`)、`size`。

```json
"aggs": { "byCity": { "field": "JD_CITY", "type": "terms", "size": 10 } }
```

---

# 四、辅助子结构速查

| 类 | 字段 | 用途 |
|---|---|---|
| SimilarityBO | name, arguments | match 的相似度打分模式 |
| HitScoreBO | indexes→hit, score, limit | hitsScore 的命中规则 |
| EntityBO | name, alias, limit, select, where | join 的实体 |
| NamedQueryBO | name, query | script 的 query 参数 |
| TermBO | term, payloads | solr term 基础结构 |
| PredefinedKeyBO | categoryId, name, version | 预定义引用键 |

---

# 五、下载形态 (BO) 速查 —— 改已下载策略时照这个写

`strategy get` 落到 `strategy.json` 的召回节点（`humanStrategy.nodes[].configuration.recallGraphNodeConfiguration.dslList[]`）用的是**完整 BO 形态**，与上面的紧凑形态不同。本地改/加节点时**照下载文件里的形态写**：

## dslList 命名铁律（写召回必须遵守）

- **`name`：大写字母、从 `A` 开始顺序排**。一个节点内第 1 条 dsl 的 `name=A`、第 2 条=`B`、第 3 条=`C`……不要用数字、不要用分区名。
- **`description`：必填**，写清这一路召回的意图（中文）。
- 注意区分：dsl 的 `name`（=`A`/`B`…）和分区的 `partitions[].name`（=`3A`/`4A` 等业务桶名）是**两个不同字段**，别混用。

```json
{ "name": "A", "description": "联想词-payload 精准召回", "query": { ... }, "partitions": [ { "name": "3A", ... } ] }
```

## select（fl 输出字段）

> **铁律：每条召回 dsl 的 select 必须默认包含 `score` 和 `ID` 两个字段**（在用户要的业务字段之外补上）。`score` = 召回打分（下游排序/分桶要用），`ID` = 文档主键。
> 例外：B 端（B_SEARCH/B_RECOMMEND）主键字段是 **`UID`** 而非 `ID`（现网 select 形态是 `["UID","score"]`）——这类业务用其主键字段名代替 `ID`。拿不准就照同 businessType 现网节点的 select。

```json
"select": { "clauses": [
  { "stringQuery": { "fieldName": "ID" } },
  { "stringQuery": { "fieldName": "HOT_TYPE" } },
  { "stringQuery": { "fieldName": "HOT_WORD" } },
  { "stringQuery": { "fieldName": "score" } }
] }
```

## filter（fq 过滤）

```json
"filter": { "clauses": [
  { "not": { "match": { "fieldName": "HOT_TYPE", "expression": { "expression": "8" } } } }
], "enableGlobal": true }
```
> 空 fq：`"filter": { "clauses": [], "enableGlobal": true }`。

## sort（排序，按数组顺序）

```json
"sort": { "clauses": [
  { "scoreSort": { "asc": false } },
  { "fieldSort": { "asc": false, "fieldName": "HOT_CLICK" } },
  { "fieldSort": { "asc": false, "fieldName": "_update_" } }
] }
```
> `asc:false` = 倒序(DESC)；`score`（相关性分）用 `scoreSort`，字段用 `fieldSort{fieldName}`。

## query（payloadScore 召回打分，BO 形态）

```json
"query": { "payloadScore": {
  "fieldName": "HOT_WORD_PAYLOADS",
  "expression": { "expression": "$request.keyword" },
  "operator": "and"
} }
```
> 注意下载形态字段名是 **`payloadScore`**（驼峰），紧凑形态文档里写的是 `payload_score`（下划线）；以下载文件实际形态为准。`expression` 是 `{expression:"..."}` 包一层。

## partitions（分区/得分桶，节点级，与 dsl 同层）

```json
"partitions": [ { "beginScore": 0, "endScore": 9999, "name": "3A", "title": "3A" } ]
```
> `beginScore~endScore` 是分数区间，`name`/`title` 是分区名。HOT_WORD 现网 3A/4A 桶用的是 `0~99999`，按需求确认上界。

## 内置/系统字段（不在 `vbstrat fields` 列表里，但可用于 select/sort）

`vbstrat fields` 只返回业务索引字段。以下系统字段不在其中，但现网策略 select/sort 里实际在用，**属合法内置字段**：

| 字段 | 用途 |
|---|---|
| `ID` | 文档主键（注意：HOT_WORD 业务主键字段名是 `HOT_ID`，二者含义不同，按现网策略写法择一，存疑问用户） |
| `_update_` | 文档更新时间，常用于 sort 兜底排序 |
| `score` / `_score` | 相关性打分（sort 用 `scoreSort`） |

> 规则：业务字段必须经 `vbstrat fields` 查证；上述内置字段查不到属正常，但**只允许用现网策略里出现过的内置字段，不臆造新内置字段**。

---

> 来源：`java-s-meta` `com.zhaopin.search.meta.bo.dsl`（67 个 BO 类）。
> 部分 JSON 形态由 `generateDsl` 实现推断，最终以源码为准；生成 meta dsl 前如对某语法的具体 JSON key 存疑，回查对应 `*QueryBO.java` 的 `generateDsl` 方法，或直接参照同 businessType 已下载策略的实际形态。
