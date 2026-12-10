# solr-dsl（c 层 / index-dsl 之 Solr 实现）

> 三层 DSL 的 c 层之一（见 `knowledge/dsl-layers.md`）。query-dsl（b 层）在 actuator 执行时由 dsl-api 翻译成各 index server 的真实查询语法；面向 Solr 数据源时翻译为 **solr-dsl**。
>
> **agent 不直接生成本层**：agent 只写 meta-dsl（a 层），meta 服务的 `generateDsl` 拼装出 b 层 query-dsl，再由 actuator 调 dsl-api 编译到本层。本文档只用于排查"我写的 meta-dsl 最终会变成什么 Solr 查询"。
>
> 参考来源：
> - Solr 9.10 官方文档：<https://solr.apache.org/guide/solr/9_10/index.html>
> - Solr 官方源码：`/Volumes/Workspace/workspace_github/solr`
> - 招聘自研插件（QParserPlugin / ValueSourceParser / ReRank）：`/Volumes/Workspace/workspace_zhaopin/_solr/java-s-solr-plugin-9`

## 定位

- 上游：`knowledge/query-dsl/query-dsl.md`（b 层，meta-dsl 拼装产物）
- 转换器：actuator 项目运行时调用 dsl-api，把 b 层的 `match/range/span_near/…` 翻译成 Solr 的 `q/fq/sort/rows/start/fl` 加各种 local-params 形态
- 本层：Solr 原生查询（Solr `/select`、`/query` 或 JSON Request API 最终执行的形态）
- 承载：Solr Cloud，各 collection 的 `solrconfig.xml` 已注册招聘自研插件（见下"插件注册"）

## Solr 请求两种表达形态

Solr 9.x 支持两种等价形态，dsl-api 根据字段/算子选择更方便的那种；线上 debug 抓包时两种都可能见到。

### 1. Query String / Local Params 形态

传统 URL 参数或表单：

```text
q={!match f=CV_JOB_NAME_LAST v='高级 java 开发' operator=and boost=1.0}
fq={!match f=CV_PROTECTED_TYPE v='1' operator=or}
sort=score desc,CV_ACTIVE_TIME_LAST_UTC desc
fl=ID,score
start=0
rows=100
```

- `{!name k=v k2=v2}` 是 Solr 的 **local params**，`name` 就是 QParserPlugin 的 `NAME`（见下表），其余键值对由该 parser 消费（源码里 `localParams.get("k")` / `localParams.getInt(...)` / `localParams.getParams(...)`）。
- `v` 是当前值，值内包含空格/引号时用 `'...'` 或 `"..."` 包起来；嵌套 query 直接把 `{!...}` 塞到 `v='...'` 里，见 `constant_score` 示例。
- 同名参数可重复出现，代表数组：`hits_score` 的 `v/hit/score/limit`、`boolean` 的 `must/should/filter/must_not`、`span_score` 的 `ranges/scores`、`knn_function` 的 `knn` 都是这种。

### 2. JSON Request API 形态

Solr 9.x 推荐的写法，POST body 是 JSON（官方文档 [JSON Request API](https://solr.apache.org/guide/solr/9_10/query-guide/json-request-api.html)）：

```json
{
  "query": "{!match f=CV_JOB_NAME_LAST v='高级 java 开发' operator=and}",
  "filter": [
    "{!match f=CV_PROTECTED_TYPE v='1' operator=or}"
  ],
  "fields": ["ID", "score"],
  "sort": "score desc",
  "offset": 0,
  "limit": 100
}
```

`query` / `filter` 的值仍然是 local-params 字符串。也可以用嵌套 JSON 对象形态（`{"bool": {"must": [...], "filter": [...]}}`），但招聘线用得少，主流是"JSON 骨架 + local-params 字符串"混合。

## 顶层参数速查（原生 Solr）

| Solr 参数 | 作用 | 对应 query-dsl / meta-dsl |
|---|---|---|
| `q` | 主查询（打分） | `query` |
| `fq` | 过滤（不打分，可缓存） | `filter` |
| `fl` | 返回字段列表，逗号分隔；`score` 显式带出打分 | `select` |
| `sort` | `field asc/desc`，多字段逗号分隔 | `sort` |
| `start` / `rows` | 偏移与条数（JSON API 是 `offset`/`limit`） | `start` / `rows` |
| `defType` | 主查询 parser，招聘线常用 `lucene`（默认），也会显式切到自定义 parser | — |
| `group.*` / `json.facet` | 分组 / facet | `group` / `facet` |
| `rq` | rerank query，招聘线走自研 `rerank_extend` | `rerank` |

## QParserPlugin 一览

Solr 通过 local params `{!name k=v}` 选择 QParser，`name` 就是各 `QParserPlugin.NAME`。下面把线上可能用到的 Solr 内置 + 招聘自研 parser 合并列出（自研在 `solr-plugin-query` / `solr-plugin-rerank` 模块，通过 `solrconfig.xml` 的 `<queryParser name="X" class="..."/>` 注册；示例见 `solr-deploy/src/test/resources/docker/conf/solrconfig.xml`）。**⚠️ 表示与 Solr 内置同名冲突**，`solrconfig.xml` 里最后注册的那个覆盖前者。

### 原子 parser

一次生成一个 Lucene Query，不再组合子 query（`constant_score` 内嵌一条子 query 但语义仍属原子——只是给它换一个恒定打分）。

| NAME | Java 类 | 用途 | 关键 local params |
|---|---|---|---|
| `lucene` | `LuceneQParserPlugin` | Solr 默认 parser，`q=field:value AND ...` 的 Lucene 语法；`defType` 缺省值 | `df`（默认字段）, `q.op`(AND/OR) |
| `field` | `FieldQParserPlugin` | 单字段查询（走字段自己的 analyzer） | `f`, `v` |
| `term` | `TermQParserPlugin` | 单 term 严格匹配（不走 analyzer） | `f`, `v` |
| `terms` | `TermsQParserPlugin` | 多 term OR 匹配 | `f`, `separator`, `method`(termsFilter/booleanQuery/…) |
| `raw` | `RawQParserPlugin` | 原始 term，不做任何处理 | `f`, `v` |
| `prefix` | `PrefixQParserPlugin` | 前缀匹配 | `f`, `v` |
| `dismax` | `DisMaxQParserPlugin` | 多字段“最大分”匹配 | `qf`, `pf`, `tie`, `mm`, `bq`, `bf` |
| `edismax` | `ExtendedDismaxQParserPlugin` | dismax 增强版，支持 `boost` / 字段别名 / 停用词处理 | `qf`, `pf`/`pf2`/`pf3`, `mm`, `boost`, `stopwords`, `uf` |
| `func` | `FunctionQParserPlugin` | 把 function query 当主查询打分 | body 是 function |
| `frange` | `FunctionRangeQParserPlugin` | 函数范围过滤 | `l`, `u`, `incl`, `incu`；body 是 function |
| `boost` | `BoostQParserPlugin` | 给内嵌 query 乘一个函数打分 | `b`(函数)；body 是子 query |
| `switch` | `SwitchQParserPlugin` | 按值查表选择子 query | `case`, `default`, `case.X` |
| `complexphrase` | `ComplexPhraseQParserPlugin` | 短语内允许通配/前缀 | `f`, `inOrder` |
| `payload_check` | `PayloadCheckQParserPlugin` | 按 payload 值等值过滤（内置） | `f`, `v`, `payloads`（空格分隔） |
| `payload_score` | `PayloadScoreQParserPlugin` | payload 打分（min/max/average/sum） | `f`, `v`, `func`, `operator`, `includeSpanScore` |
| `knn` | `KnnQParserPlugin` | 单条向量 KNN | `f`, `topK`, `preFilter`；body 是向量 |
| `match_all` | `MatchAllQParserPlugin` | 匹配全部（可包 `BoostQuery`） | `boost` |
| `match_none` | `MatchNoneQParserPlugin` | 匹配空 | — |
| `match` | `MatchQParserPlugin` | 字段匹配 + 对 Point 字段自动转 range；相比内置 `field` 增加 `*`/`-` 语法与 `boost` | `f`(必), `v`(必；`*`=all，`-`=none), `operator`(and/or 默认 and), `analyzer`, `mm`, `boost` |
| `phrase` | `PhraseQParserPlugin` | 精确短语匹配 | `f`, `v`, `boost` |
| `qrange` | `RangeQParserPlugin` | 数值/日期区间 | `f`, `l`, `u`, `incl`(默认 true), `incu`(默认 true), `boost` |
| `span_near` | `SpanNearQParserPlugin` | 词距/顺序匹配（打分固定 1，用作召回） | `f`, `v`, `slop`(默认 0), `inOrder`(默认 true), `analyzer`, `boost`, `empty` |
| `span_score` | `SpanScoreQParserPlugin` | 按 slop 分段打分 | `f`, `v`, `slop`, `inOrder`(默认 false), `analyzer`, `boost`, `def`(默认 1), `ranges`(重复), `scores`(重复) |
| `bool` ⚠️ | `BoolMatchQParserPlugin`（自研）／`BoolQParserPlugin`（内置） | 名字冲突：**自研 `bool` 是原子**——字段 term 布尔匹配（跟 `match` 类似，用 whitespace / 字段 analyzer 显式二选一）；**内置 `bool` 是复合**——`must/should/filter/must_not` 组合。招聘线默认走自研原子版，复合语义走自研 `boolean` | 自研：`f`, `v`, `mm`, `boost`, `rate`, `empty`, `splitOnWhitespace` |
| `constant_score` | `ConstantScoreQParserPlugin` | 屏蔽内部打分并置为常数 | `v`（内嵌 query 字符串，必填）, `score`(默认 1) |
| `payload_check_range` | `PayloadCheckRangeQParserPlugin` | 按 payload 值范围/等值过滤；比内置 `payload_check` 支持上下界与多种 op | `f`, `v`, `payloads`(等值时必填), `op`(EQ/NE/GT/GTE/LT/LTE，默认 EQ), `gt`/`gte`/`lt`/`lte`(二选一互斥), `operator`(phrase/and/or), `boost` |
| `payload_score_boost` | `PayloadScoreBoostQParserPlugin` | payload × term-boost 打分（支持 `term^boost` 写法） | `f`, `v`, `func`(min/max/average/sum), `calc`(sum/add/mul/sub/div), `operator`(or/phrase/and) |
| `knn_function` | `KnnFunctionQParserPlugin` | 多路 KNN 组合（max/sum） | `func`(max\|sum), `knn`（重复，每个是一条 `{!knn ...}`） |

### 复合 parser

把多条子 query 或已有集合组合起来。

| NAME | Java 类 | 用途 | 关键 local params |
|---|---|---|---|
| `bool` ⚠️ | `BoolQParserPlugin`（Solr 内置） | 用 `must/should/filter/must_not` 组合子 query；⚠️ 招聘线该名字被自研原子版 `bool` 覆盖，实际用不到，需要复合请用下面的自研 `boolean` | `must`, `filter`, `should`, `must_not`, `excludeTags` |
| `filters` | `FiltersQParserPlugin` | 组合多个 `fq` 语义 filter | `param`, `excludeTags` |
| `join` | `JoinQParserPlugin` | 集合/索引间 join | `from`, `to`, `fromIndex`, `method` |
| `parent` | `BlockJoinParentQParserPlugin` | Block Join 子→父 | `which`, `filters`, `tag` |
| `child` | `BlockJoinChildQParserPlugin` | Block Join 父→子 | `of` |
| `nested` | `NestedQParserPlugin` | 命名嵌套 query（把子 query 结果当参数） | body 或 `v` |
| `graph` | `GraphQParserPlugin` | 图遍历（多跳） | `from`, `to`, `traversalFilter`, `maxDepth`, `returnRoot`, `returnOnlyLeaf` |
| `collapse` | `CollapsingQParserPlugin` | 按字段折叠（去重），配 `expand` 使用 | `field`, `sort`/`min`/`max`, `nullPolicy`, `hint` |
| `boolean` | `BooleanQParserPlugin`（自研） | 通用 bool 组合，语义等价内置 `bool`；招聘线复合默认走它 | `must`/`filter`/`should`/`must_not`（均为可重复参数，每个是一条子 query 字符串），`minimum_should_match`, `boost` |
| `hits_score` | `HitsScoreQParserPlugin`（自研） | 多子 query 命中集合按 DNF 表达式给分（见 `util/DNFUtil.java`） | `v`（重复，每个一条子 query），`hit`（重复，命中表达式，如 `1,2` 或 `1 AND 2`），`score`（重复，与 hit 等长），`limit`（重复，可选） |

### rerank parser

放在 `rq=` 位置，对一排 top-N 做二排。

| NAME | Java 类 | 用途 | 关键 local params |
|---|---|---|---|
| `rerank` | `ReRankQParserPlugin`（Solr 内置） | 内置二排，单个 `reRankQuery` 直接给分 | `reRankQuery`(必), `reRankDocs`, `reRankWeight`, `reRankOperator`(add/multiply/replace) |
| `rerank_extend` | `com.zhaopin.solr.rerank.search.ReRankQParserPlugin`（自研） | 支持多 feature + exp4j `calculate` 表达式；招聘线默认走它 | `reRankQuery` 或 `reRankJson`（二选一必填），`reRankDocs`, `reRankWeight`, `firstWeight`(默认 1), `firstMinimum`(默认 0), `timeout`(默认 100ms), `model`(默认 `NONE`) |

`rerank_extend` 详细说明见下面专节。

## rerank_extend 详解（`solr-plugin-rerank`）

招聘自研的二排，代码于 `/Volumes/Workspace/workspace_zhaopin/_solr/java-s-solr-plugin-9/solr-plugin-rerank/`。设计上参考 Solr 官方 LTR（`org.apache.solr.ltr.*`），但磨小了使用面：只留“feature = 任意子 query 得分”和“calculate = exp4j 表达式”两层，辜高低排的组合可在线上无修改部署。

### 与 Solr 内置 rerank 的关系

| 项 | Solr 内置 `{!rerank}` | 招聘 `{!rerank_extend}` |
|---|---|---|
| 二排评分来源 | 单个 `reRankQuery` 直接得分 | 多个 feature（每个自己是一条子 query）+ `calculate` 表达式聚合 |
| 一排分权重 | `reRankOperator=add/multiply/replace` | `firstWeight` 数值权重 |
| 一排分阈值 | 无 | `firstMinimum`：一排分低于它时直接用一排分，跳过二排计算 |
| 超时保护 | 无直接参数 | `timeout` 毫秒，内部包 `TimeLimitingCollector` |
| 并发 | 无 | `threadModule.*`：多 feature 并行 `createWeight` |
| 模型名 | 无 | `model`（埋到 log、metrics `/query_<model>.requestTimes` 里） |
| 下发位置 | `rq=` | 同样 `rq=`；同一个请求不能同时存在内置 `rerank` 和 `rerank_extend` |

两者基座都是 Lucene `QueryRescorer` + Solr `AbstractReRankQuery`，只会对一排 top-N 重排，不会改变候选集。

### local params 完整表

参数名就是 `ReRankQParserPlugin.java` 里的常量，大小写敏感。

| 参数 | 类型 | 默认 | 含义 |
|---|---|---|---|
| `reRankJson` | string（JSON） | — | 线性模型定义。**与 `reRankQuery` 二选一**；同时不空时 `reRankJson` 优先 |
| `reRankQuery` | string | — | 单个子 query（就是 Solr 内置 `{!rerank}` 那套用法），内部包成 `ReRankQueryModel`，仅 1 个 feature |
| `reRankDocs` | int | 200（继承 Solr `RERANK_DOCS_DEFAULT`） | 一排 top-N 内参与二排；必须 `> 0`，否则 400 |
| `reRankWeight` | double | 1.0 | 二排分权重 |
| `firstWeight` | float | 1.0 | 一排分权重 |
| `firstMinimum` | double | 0 | 一排分低于它直接返回一排分，**不走二排计算**（算力优化） |
| `timeout` | int（ms） | 100 | 包住二排 collect 过程；超时后 break 掉剩余文档，已计算的那部分保留；写 `0` 表示不限时（不包 `TimeLimitingCollector`） |
| `model` | string | `NONE` | 模型名，会写入 tracer log、metrics registry、debug info；不影响打分 |
| `rerank.debug` | “顶层”参数（不在 local params） | — | `rerank.debug=true` 時将中间数据放到 `SolrRequestInfo.ctx`，配合 `debugQuery=true` 能看到 |

### 两种模型形态

#### 形态 A：`reRankQuery`（`ReRankQueryModel`）

最小可行，行为跟官方 `{!rerank}` 接近。只注册一个名为 `query` 的 `SolrFeature`，`score` 直接返回它的 feature 值。

```text
rq={!rerank_extend reRankQuery=$rqq reRankDocs=1000 reRankWeight=100}
rqq={!func} sum(mul(query({!match f='text' v='架构师'}), 10), div(type, 10000))
```

#### 形态 B：`reRankJson`（`ReRankLinearModel`）

招聘线主流用法。JSON 两种等价字面都支持（`ReRankLinearModel.loading` 自动识别）：

**数组式**（名字字段支持 `name` 或 `n`；query 字段支持 `query` 或 `q`）：

```json
{
  "name": "lr_v1",
  "features": [
    { "name": "c1", "query": "{!func} div(1,2)" },
    { "name": "c2", "query": "{!func} query({!match f=text v=java})" }
  ],
  "calculate": "c1 + c2"
}
```

**对象式**（更短，feature 顺序按 map 插入顺序）：

```json
{
  "name": "lr_v1",
  "features": {
    "c1": "{!func} div(1,2)",
    "c2": "{!func} query({!match f=text v=java})"
  },
  "calculate": "c1 + c2"
}
```

约束（来自 `ReRankLinearModel.loading` 和单测 `ReRankLinearModelTest`）：

- `features` 中 **每项必须同时具备 name 和 query**，任一为空会抛 `SolrException(BAD_REQUEST)`。
- `calculate` 所有空格会被去掉 （`replaceAll("[ ]", "")`），因此变量名内部不能含空格。
- `name`（可选）会盖住 local params 里的 `model`；两处都不写时路回默认 `NONE`。
- Feature 个数上不限，但每个 feature 会映射为一次子 query 构建（`SolrFeatureWeight` 会调 `searcher.rewrite`），**开销 ≈ feature 数 × reRankDocs**。

### `calculate` 表达式

- 引擎：exp4j（`Exp4jUtil.eval`），支持 `+ - * / ^`、内置函数、自定义函数。**详细可用函数/运算符见** `knowledge/meta-dsl/rerank-exp4j-expression.md`。
- 变量：
  - 每个 feature name 都是变量（`c1`、`c2`、…）。
  - **预留变量 `_score`**：指当前文档的一排分（`firstScore`），代码 `ReRankLinearModel.score` 会把它作为最后一个 key 一并传给 exp4j。可用于“一排分也写到公式里”（见下面单测）。
- **安全边界**：存在“未命中的 feature”时，其 `value = 0f`（`FeatureInfo` 默认值），会参与计算；写 `calculate` 时需注意 `div(1, missingFeature)` 会产生无限大。

### 打分公式（`ReRankQueryRescorer.combine`）

三条分支（严格按此顺序）：

1. 二排命中 **且** `firstPassScore >= firstMinimum`：
   ```
   score = firstPassScore * firstWeight + reRankWeight * secondPassScore
   ```
2. 二排命中但 `firstPassScore < firstMinimum`：直接返回 `firstPassScore`（不走二排计算，省算力）。
3. 二排不命中：直接返回 `firstPassScore`。

> 这里的 `secondPassScore` 已经是 `ReRankLinearModel.score(firstScore, featureInfos)` 的输出，即 exp4j 表达式的计算结果。变量 `_score` 已在里面可用，因此“靠一排分占主导”的经典写法是 `firstWeight=0`、`reRankWeight=1`，把一排分完全放到 `calculate` 中自己处理（见单测 `SolrCloudReRankQueryTest.testReRankExtendByJsonUseFirstScore`）。

### 执行链路

以一次请求为例：

1. **QParserPlugin.parse**（`ReRankQParserPlugin`）
   - 校验 `reRankJson` / `reRankQuery`、`reRankDocs > 0`。
   - 根据传入选 `ReRankLinearModel` 或 `ReRankQueryModel`，调 `loading()` 把 JSON 解成 `Feature[]`。
   - 包成 `ReRankScoringQuery` → `ReRankQuery`（`extends AbstractReRankQuery`）返回。
2. **wrap**：Solr `QueryComponent` 会把 `mainQuery`（`q`）包进 `ReRankQuery`，同时 `scoringQuery.setOriginalQuery(mainQuery)`，feature 里的 `${...}` 参数可以用到 originalQuery。
3. **一排**：`ReRankCollector` 先拉 top-`len` （分页 `rows`+`start`），数内 top-`reRankDocs` 入栈二排。
4. **二排 `ReRankQueryRescorer.rescore`**：
   - 先把入栈文档按 `doc` 升序（能单调遍历各 leaf）。
   - `searcher.rewrite(scoringQuery)` → `createWeight(scoreMode=COMPLETE)` → `ModelWeight`。
   - 逐段 leaf：`ModelWeight.scorer(leaf)` → `ModelScorer`（内部 `DisiPriorityQueue` 聚合各 feature scorer），`RescoreCollector` 逐文档 `collect`。
   - 每个命中文档：`ModelScorer.setFirstScore(firstPassScore)` → `score()` → `featureScore()` 把各 feature scorer 的 `score()` 射入 `weight.featuresInfo[featureId]`，最后调 `reRankModel.score(firstScore, featuresInfo)` → exp4j eval。
   - 外层 `combine()` 合并一/二排分（见上面三条分支）。
5. **超时保护**：`timeout > 0` 时外层包 `TimeLimitingCollector`，内层又会捕获 `ExitableDirectoryReader.ExitingReaderException`；命中时 log warn、break 循环，**已处理部分保留**，未处理文档保持一排分。

### feature = 子 query

每个 feature 本质上是一条可以完整下发到 Solr 的 query 字符串（看 `SolrFeatureWeight`）：

```java
final SolrQueryRequest req = makeRequest(core, feature.getQ());
Query query = buildQuery(feature.getQ(), searcher, req);
this.solrQueryWeight = searcher.createWeight(searcher.rewrite(query), ScoreMode.COMPLETE, 1);
```

因此 feature `q` 支持一切 Solr Query 的写法：

- `{!func} ...` （单测中最常见）
- `{!match f=... v=...}` / `{!span_score ...}` / `{!knn ...}` 等各种 QParser
- 内嵌 `query()`：`{!func} query({!match f=title v=java})`
- `${...}` 参数引用（会在新创建的 `LocalSolrQueryRequest` 里解引用）。

若 feature 的 scorer 为 null（子 query 没命中），则回退到 `ValueFeatureScorer(0f)`，不会抛错；但在 `featureScore()` 里，未命中的 feature `value` 保持为 0（内部 `featuresInfo[i].used=false`）。

### 并发：`threadModule.*`

多 feature 时可以开启并行 `createWeight`（先跑一遍 rewrite + createWeight，不包含打分阶段）。需在 `solrconfig.xml` 里给 `queryParser` 注入参数：

```xml
<queryParser name="rerank_extend" class="com.zhaopin.solr.rerank.search.ReRankQParserPlugin">
  <int name="threadModule.totalPoolThreads">10</int>
  <int name="threadModule.numThreadsPerRequest">4</int>
</queryParser>
```

规则（`ReRankThreadModule.validate`）：

- `totalPoolThreads >= numThreadsPerRequest`，不满足时 `init` 无法启动。
- `totalPoolThreads <= 1` 时则 `ltrSemaphore=null`，降回同步创建。
- 任何一个参数不写（或前缀不是 `threadModule.`），**本模块不启用**，完全同步。
- 线程池复用 core 的 `UpdateShardHandler#getUpdateExecutor()`（`ReRankQParserPlugin.parse` 里推送 executor）。

并发只影响“创建 feature weight”阶段；Lucene scoring 本身仍然在单线程里。

### debug 与 metrics

- **rerank.debug=true**：会记录 `ReRankDebugInfo` 到请求上下文，配 `debugQuery=true` 可在返回体里拿到。
- **timing**：`debug.timing=true` 时会上报 `process.query.first` / `process.query.rerank` 两段子计时到 `RTimerTree`。
- **metrics**：自动注册到 Solr Metric Manager，名字为 `/query_<model>.requestTimes` 和 `/rerank_<model>.requestTimes`（每个 `model` 名字一个，`ConcurrentHashMap` 缓存）。
- **每次请求都会打 INFO**（在 `ReRankQuery.topDocs`），包含 `requestTime`、`queryTime`、`rerankTime`、`modelName`、`totalHits`、完整 `toString()`，方便排查。

### explain

`ModelWeight.explain` 会逐个 feature 拉出 `explain`，包成 `Explanation.match(finalScore, "ReRankLinearModel(modelName=...) model applied to features, sum of:", featureExplanations)`；未命中的 feature 名后面追加 `(unused)`。配 `fl=[explain]` 或 `debugQuery=true` 可以在返回体看到。

### 典型下发样例（来自 `SolrCloudReRankQueryTest` / `SolrCloudReRankJsonTest` / `SolrCloudReRankQueryVectorTest`）

**形态 A：单 query**

```text
q={!match f=text v='java'}
rq={!rerank_extend reRankQuery=$rqq reRankDocs=1000 reRankWeight=100}
rqq={!func} sum(mul(query({!match f='text' v='架构师'}), 10), div(type, 10000))
```

**形态 B：多 feature + calculate**

```text
q={!match f=text v='java'}
rq={!rerank_extend reRankJson=$rqq reRankDocs=1000 reRankWeight=100}
rqq={"features":{"c1":"{!func} query({!match f='text' v='架构师'})",
                 "c2":"{!func} field(type)"},
     "calculate":"c1*10 + (c2/10000)"}
```

**形态 C：把一排分写入公式（`_score` 预留变量 + firstWeight=0）**

```text
rq={!rerank_extend reRankJson=$rqq reRankDocs=1000 firstWeight=0 reRankWeight=1}
rqq={"features":{"c1":"{!func} query({!match f='text' v='架构师'})",
                 "c2":"{!func} field(type)"},
     "calculate":"_score + (c1*10 + (c2/10000)) * 100"}
```

**形态 D：向量相似度二排**

```text
q=*:*^=0
rq={!rerank_extend reRankJson=$rqq reRankDocs=1000 reRankWeight=1}
rqq={"features":{
       "v1":"{!func} vectorSimilarity(FLOAT32, COSINE, vector, [0.1,0.2,...])",
       "v2":"{!func} vectorSimilarity(FLOAT32, COSINE, vector, [0.3,0.4,...])"},
     "calculate":"v1 + v2"}
```

### 常见坑

- **不能与 Solr 内置 `{!rerank}` 同时存在**（同一个 `rq` 位置只能一个），需要二选一。
- **`reRankJson` 优先**：同时下发 `reRankJson` 和 `reRankQuery` 时，后者被忽略。
- **feature 名字不能包含 `空格`**：`calculate` 会把所有空格去掉，会把 `foo bar` 当成 `foobar` 去匹配变量名。
- **feature 名不能叫 `_score`**：会被一排分覆盖。
- **未命中 feature = 0**：避免写 `1 / c1` 这类式子，至少写 `1 / max(c1, 1e-6)`（靠 exp4j `max`）。
- **timeout=0 不是不走二排**，而是不包 `TimeLimitingCollector`（无限时）；真想关二排使用 Solr 内置 `{!rerank}` 或不下 `rq`。
- **`reRankDocs` 与分页**：Lucene rescore 就只看前 `reRankDocs` 个文档，后面分页段依然保持一排顺序；需要确保 `reRankDocs >= start+rows`。
- **开并发后线程池复用 UpdateExecutor**：与写入链路共享，大流量下需要与 SRE 确认容量。

### 相关源文件

- 入口与参数：`solr-plugin-rerank/src/main/java/com/zhaopin/solr/rerank/search/ReRankQParserPlugin.java`
- 模型 JSON 解析：`.../rerank/model/ReRankLinearModel.java`、`ReRankQueryModel.java`
- 打分合并：`.../rerank/ReRankQueryRescorer.java`
- Weight/Scorer：`.../rerank/ModelWeight.java`、`ModelScorer.java`、`query/ReRankScoringQuery.java`
- 子 query 包装：`.../rerank/feature/SolrFeature*.java`、`ValueFeature*.java`
- 并发：`.../rerank/ReRankThreadModule.java`
- debug/metrics：`.../rerank/util/ReRankContextUtils.java`、`ReRankTracerUtil.java`
- exp4j 表达式语法：`knowledge/meta-dsl/rerank-exp4j-expression.md`
- 单测（样例丰富，推荐）：`solr-plugin-rerank/src/test/java/com/zhaopin/solr/rerank/**`

## Function query 一览

以下函数可直接用在 `{!func}` / `{!frange}` / `sort=` / `fl=` / eDisMax `boost` / DisMax `bf` / Lucene `_val_:` 里。**函数必须以 `f(a,b,...)` 形式书写**，禁止用 `a+b` 这类算子写法（Solr 官方限制）。清单合并了 Solr 9.10 内置 + 招聘自研 6 个 ValueSourceParser（自研在 `solr-plugin-function` 模块，`solrconfig.xml` 通过 `<valueSourceParser name="X" class="..."/>` 注册）。**⚠️ 表示与 Solr 内置同名冲突**，自研版对字符串/BytesRef 做了 `Float.parseFloat` 容错（见 `knowledge/meta-dsl/script-func-functionquery.md`）。

参考：

- Solr 9.10 官方：<https://solr.apache.org/guide/solr/9_10/query-guide/function-queries.html>
- 自研：`/Volumes/Workspace/workspace_zhaopin/_solr/java-s-solr-plugin-9/solr-plugin-function`

### 用法入口

| 用法 | 写法示例 |
|---|---|
| 主查询用函数打分 | `q={!func}div(popularity,price)` |
| 函数范围过滤 | `fq={!frange l=1000}customer_ratings` |
| 排序 | `sort=div(popularity,price) desc, score desc` |
| 伪字段（返回列） | `fl=id,sum(x,y),score` |
| eDisMax boost | `boost=recip(ms(NOW,mydate),3.16e-11,1,1)` |
| DisMax `bf`（多函数空格分隔，每个可加 `^boost`） | `bf=ord(popularity)^0.5 recip(rord(price),1,1000,1000)^0.3` |
| Lucene parser 内联 | `q=_val_:mynumericfield _val_:"recip(rord(myfield),1,2,3)"` |

> 注：只支持随机访问快的函数；参数支持字面量、字段名、`$var` 参数解引用、其他函数嵌套。

### 数学 / 数值

| 函数 | 语义 | 示例 |
|---|---|---|
| `abs(x)` | 绝对值 | `abs(-5)` |
| `sum(x,y,…)` / `add(x,y,…)` | 求和 | `sum(sqrt(x),log(y),z,0.5)` |
| `sub(x,y)` ⚠️ | 相减 x-y；自研 `SubSourceParser` 覆盖内置（字符串容错） | `sub(100, sqrt(myfield))` |
| `product(x,y,…)` / `mul(x,y,…)` | 乘积 | `product(x,2)` |
| `div(x,y)` | 相除 x/y | `div(sum(x,100),max(y,1))` |
| `pow(x,y)` | x 的 y 次方（`pow(x,0.5)` 等价 sqrt） | `pow(x,log(y))` |
| `sqrt(x)` | 开平方 | `sqrt(sum(x,100))` |
| `log(x)` | 以 10 为底的对数 | `log(sum(x,100))` |
| `linear(x,m,c)` | `m*x+c`，比 `sum(product(m,x),c)` 更省 | `linear(x,2,4)` |
| `recip(x,m,a,b)` | `a/(m*x+b)`；配合 `rord(dateField)` 是经典时间衰减 | `recip(rord(creationDate),1,1000,1000)` |
| `min(x,y,…)` / `max(x,y,…)` | 最小/最大值；也常用来给函数“兜底”（如 `max(x,0)`） | `max(myfield,myotherfield,0)` |
| `map(x,min,max,target[,default])` | 落在 `[min,max]` 内映射为 `target`，否则原值或 `default` | `map(x,0,0,1)` 把 0 改成 1 |
| `scale(x,minTarget,maxTarget)` | 全量归一化到目标区间（会扫全部值，代价高） | `scale(x,1,2)` |
| `randomInt()` | 自研，随机整数（`RandomIntSourceParser`），常用于打散 | `sort=randomInt() desc` |

### 字段 / 常量 / 字符串

| 函数 | 语义 |
|---|---|
| `field(name)` 或直接 `name` | 取字段的 docValues / indexed 值；单值字段常用 |
| `field(name,min)` / `field(name,max)` | 多值 docValues 字段取最小/最大 |
| `def(field, default)` | field 不存在时返回 default；等价 `if(exists(field),field,default)` |
| `constant`（直接写 `1.5`） | 浮点常量 |
| `concat(a," ",$p,def(o,"-"))` | 字符串拼接 |
| `childfield(field[,parentQuery])` | Block Join 场景下取子文档字段值，**仅可用于 `sort=`** |
| `strdist(s1,s2,measure)` | 字符串距离；`measure` = `jw` / `edit` / `ngram` / 全类名 |
| `isCollection(field)` | 自研，判断字段是否为集合（`IsCollectionParser`） |

### 距离 / 向量

| 函数 | 语义 |
|---|---|
| `dist(power, v1..., v2...)` | n 维距离；`power=1` 曼哈顿，`power=2` 欧氏；前一半是 v1，后一半是 v2 |
| `sqedist(v1..., v2...)` | 平方欧氏（省 sqrt） |
| `hsin(radius, convertToRadians, x1,y1,x2,y2)` | Haversine 球面距离，值需为弧度 |
| `vectorSimilarity(v1, v2)` | 两个 DenseVectorField 或常量向量的相似度（用字段配置的 encoding/similarity） |
| `vectorSimilarity(ENCODING, SIM, v1, v2)` | 显式指定；ENCODING=`BYTE`/`FLOAT32`，SIM=`EUCLIDEAN`/`COSINE`/`DOT_PRODUCT` |
| `cosineFloats(a, b)` | 自研（`CosineFloatsSourceParser`），两个 float[] 字段的余弦相似度；语义 ≈ `vectorSimilarity(FLOAT32,COSINE,a,b)`，招聘线常用 |

### 时间

| 函数 | 语义 |
|---|---|
| `ms()` / `ms(a)` / `ms(a,b)` | 毫秒差；参数可以是 DatePointField、`NOW`、date math；`ms(a,b)` 是 `a-b` |

示例：`ms(NOW/DAY)`、`ms(NOW,mydatefield)`、`ms(datefield1,datefield2)`。

### 索引 / term 统计

| 函数 | 语义（**全部为 term/index 常量或 per-doc term stat**） |
|---|---|
| `docfreq(field, term)` | 含该 term 的文档数（常量） |
| `termfreq(field, term)` | 该文档中该 term 出现次数 |
| `totaltermfreq(field, term)` / `ttf(...)` | 全库中该 term 的出现总次数（常量） |
| `sumtotaltermfreq(field)` / `sttf(...)` | 该字段全库 token 总数（常量） |
| `idf(field, term)` | 逆文档频率（按字段 Similarity） |
| `tf(field, term)` | 词频因子（按字段 Similarity） |
| `norm(field)` | 字段的 norm（长度归一 × index-time boost） |
| `maxdoc()` | 索引总文档数（含未清理的已删） |
| `numdocs()` | 索引有效文档数（不含已删） |
| `ord(field)` | 字段值在字典序中的位次（从 1 起）；仅单值；**位次随索引变化** |
| `rord(field)` | `ord` 的反序 |
| `top(f)` | 强制 f 在顶层 IndexReader 求值；`ord`/`rord` 已隐式 `top` |

### query 嵌套

| 函数 | 语义 |
|---|---|
| `query(subquery[, default])` | 返回子 query 的打分；子 query 可以是内联 `{!dismax v='...'}` 或 `$var` 解引用；不命中时返回 default |

示例：`product(popularity, query({!dismax v='solr rocks'}))`；或 `q=product(popularity,query($qq,0.1))&qq={!dismax}solr rocks`。

### payload

| 函数 | 语义 |
|---|---|
| `payload(field, term)` | 默认 average、default=0.0 |
| `payload(field, term, default)` | default 可为常量/字段/函数 |
| `payload(field, term, default, func)` | `func` ∈ `min` / `max` / `average` / `first`（`first` 会短路 term 枚举） |

> 字段必须启用 float/int payload（`DelimitedPayloadTokenFilter` 或 `NumericPayloadTokenFilter`）。招聘线更常用自研 `{!payload_score_boost}` / `{!payload_check_range}` QParser。

### 布尔 / 比较（多用作 `if` 的第一个参数）

| 函数 | 语义 |
|---|---|
| `if(test, v1, v2)` | test 为真返回 v1，否则 v2；数字 0 / 空字符串视为 false |
| `and(a,b,…)` / `or(a,b,…)` / `xor(a,b)` / `not(a)` | 逻辑运算 |
| `exists(x)` | 字段存在或子 query 命中时为真（`exists(query(price:5.00))` 也合法） |
| `gt(a,b)` ⚠️ | 大于比较；自研 `GTSourceParser` 覆盖内置（字符串容错） |
| `gte` / `lt` / `lte` | 内置比较 |
| `eq(a,b)` ⚠️ | 相等比较；自研 `EqSourceParser` 覆盖内置（字符串容错，也支持字符串字段） |
| `isnan(x)` | 是否 NaN（如 `isnan(div(0,0))=true`） |

典型：`if(lt(ms(mydatefield),315569259747), 0.8, 1)`。

### 常见组合样例

```text
# 按体积排序
sort=product(x,y,z) desc

# 时间衰减打分（越新分越高）
boost=recip(ms(NOW,createTime), 3.16e-11, 1, 1)

# 距离降序 + score 兜底
sort=dist(2, lat, lon, $userLat, $userLon) asc, score desc

# 字段缺省 + 条件加权
q={!func}if(exists(popularity), def(popularity,0), 0)

# 用 frange 把函数当过滤器
fq={!frange l=1 u=10}scale(map(rating,0,0,3),1,10)

# 向量相似度排序（招聘自研 cosineFloats）
sort=cosineFloats(vec, [0.1,0.2,0.3]) desc
```

## 插件注册（参考）

线上 `solrconfig.xml` 会显式声明使用的 parser，示例（来自 `solr-deploy/src/test/resources/docker/conf/solrconfig.xml`）：

```xml
<queryParser name="boolean"        class="com.zhaopin.solr.search.BooleanQParserPlugin"/>
<queryParser name="match_all"      class="com.zhaopin.solr.search.MatchAllQParserPlugin"/>
<queryParser name="match_none"     class="com.zhaopin.solr.search.MatchNoneQParserPlugin"/>
<queryParser name="match"          class="com.zhaopin.solr.search.MatchQParserPlugin"/>
<queryParser name="qrange"         class="com.zhaopin.solr.search.RangeQParserPlugin"/>
<queryParser name="phrase"         class="com.zhaopin.solr.search.PhraseQParserPlugin"/>
<queryParser name="span_near"      class="com.zhaopin.solr.search.SpanNearQParserPlugin"/>
<queryParser name="span_score"     class="com.zhaopin.solr.search.SpanScoreQParserPlugin"/>
<queryParser name="constant_score" class="com.zhaopin.solr.search.ConstantScoreQParserPlugin"/>
<queryParser name="rerank_extend"  class="com.zhaopin.solr.rerank.search.ReRankQParserPlugin"/>
<!-- bool / hits_score / knn_function / payload_check_range / payload_score_boost 视集群启用情况而定 -->
```

## 典型片段（来自各插件的 cloud/parser 单测）

以下是从 `solr-plugin-query/src/test/**` 里挑出来的、可以直接下发到 Solr 的字符串形态，便于反查。

**match**

```text
{!match f=CV_JOB_NAME_LAST v='高级 java 开发' operator=and boost=1.0}
{!match f=CV_PROTECTED_TYPE v='1' operator=or mm=1}
```

**bool（自研 boolean）**

```text
{!boolean
  must="{!match f=title v='java'}"
  must="{!match f=title v='开发'}"
  should="{!match f=title v='工程师'}"
  filter="{!match f=CITY v='530'}"
  must_not="{!match f=STATUS v='0'}"
  minimum_should_match=1
  boost=1.0}
```

**span_near / span_score**

```text
{!span_near f=JD_TITLE_SEG v='测试 开发 工程师' slop=0 inOrder=true}
{!span_score f=JD_TITLE_SEG v='高级 java 开发' slop=3 inOrder=true def=1.5
             scores=10 ranges='0,0' scores=5 ranges='1,2' scores=3 ranges='3,3' boost=1.0}
```

**hits_score**（DNF 命中表达式，见 `util/DNFUtil.java`；`1/2/3` 对应第 1/2/3 个 `v`）

```text
{!hits_score
   v='{!match f=title v=开发}'
   v='{!match f=title v=智联招聘}'
   v='{!match f=title v=高级}'
   hit='1,2'    score=1000 limit=2
   hit='2 AND 3' score=900  limit=1}
```

**constant_score**（嵌套内层 query）

```text
{!constant_score v='{!match f=title v=java}' score=5.0}
{!constant_score v='{!boolean must="{!match f=title v=java}" must="{!match f=title v=开发}"}' score=3.0}
```

**payload_check_range**

```text
{!payload_check_range f=term_payload v='java' payloads='2.0'}          # 等值
{!payload_check_range f=term_payload v='java' gt='3.0'}                # 单边界
{!payload_check_range f=term_payload v='java' gte='2.0' lte='4.0'}     # 双边界
{!payload_check_range f=term_payload v='java python' gt='3.0' lt='4.0' operator='or'}
```

**payload_score_boost**

```text
{!payload_score_boost f=term_payload v='java^10 rust^1000' operator=and func=sum calc=mul}
{!payload_score_boost f=term_payload v='java^10 rust^1000' operator=or  func=max calc=sum}
```

**qrange**

```text
{!qrange f=CV_ACTIVE_TIME_LAST_UTC l='2026-05-30T03:00:00Z' u='2026-06-28T04:00:00Z' incl=true incu=true}
```

**knn_function**（示意，`knn=...` 内层是 Solr 内置 `{!knn}`）

```text
{!knn_function func=max
   knn="{!knn f=vec topK=100}[0.1,0.2,...]"
   knn="{!knn f=vec topK=100}[0.3,0.4,...]"}
```

**rerank_extend**（放到 `rq=` 里）

```text
rq={!rerank_extend reRankQuery=$rrq reRankDocs=200 reRankWeight=1.0 firstWeight=1.0 firstMinimum=0 timeout=100 model=lr_v1}
rrq={!func}sum(product(query({!match f=title v=$q}),2), ...)
```

## b 层 → c 层 映射（速查）

以下是 dsl-api 的翻译方向，仅列常用算子。严格实现见 dsl-api 项目（本仓库不含），本表用于反查。

| query-dsl 算子（b 层） | solr-dsl 形态（c 层） |
|---|---|
| `match` | `{!match f=... v=... operator=... mm=... boost=...}` |
| `match_boolean` / `bool` | `{!bool f=... v=... mm=... boost=... rate=... empty=...}` |
| `range` | `{!qrange f=... l=... u=... incl=... incu=...}`；point 字段的等值走 `{!match}` 自转 |
| `span_near` | `{!span_near f=... v=... slop=... inOrder=...}` |
| `span_score` | `{!span_score f=... v=... slop=... inOrder=... def=... ranges=... scores=...}` |
| `ngram_match` | 通常展开为 `{!match analyzer=ngram ...}` 或 `{!phrase analyzer=ngram ...}` |
| `payload_check` | `{!payload_check_range ... op=EQ payloads=...}` |
| `payload_score` / `payload_boost` | `{!payload_score_boost ...}` |
| `and` / `or` / `not` / `bool`（复合） | `{!boolean must=... should=... must_not=... filter=... minimum_should_match=...}` |
| `dis_max` | Solr 内置 `{!dismax}` 或多 knn 时的 `{!knn_function func=max}` |
| `boost` | `{!constant_score}` 或外层 `BoostQuery`（由 `boost` local param） |
| `hits_score` | `{!hits_score v=... v=... hit=... score=... limit=...}` |
| `knn` | Solr 内置 `{!knn f=... topK=...}向量`；多路合并走 `{!knn_function}` |
| `if` / `foreach` / `condition_score` / `function_score` | 求值后展开为若干 `q`/`fq` 或 `{!func}` function query（依赖上下文 `$qu.xxx`） |
| `nested` / `join` | 内置 `{!parent}` / `{!child}` / `{!join}` |
| `rerank`（顶层） | `rq={!rerank_extend ...}` |
| `select` / `sort` / `rows` / `start` | 顶层 `fl` / `sort` / `rows` / `start`（或 JSON API 的 `fields`/`sort`/`limit`/`offset`） |

## 抓包与验证

- 平台 debug（推荐）：`vbstrat debug --business <type> --file <yaml>` 会经 `/api/solr/dsl` 下发 query-dsl，服务端翻译成 solr-dsl 并转发到目标 Solr Cloud；response 里通常带 `debug.parsedquery`、`debug.timing`。
- 直连 Solr：如果拿到目标 collection 与鉴权，可对 `POST http(s)://<solr>/solr/<collection>/select` 直接下发上面的字符串形态，加 `debugQuery=true` 观察 `parsedquery` / `parsedquery_toString` 反推 QParserPlugin 是否命中预期。
- 单测复现：`solr-plugin-query/src/test/java/com/zhaopin/solr/search/**` 里的 `*QueryTest`/`*QParserPluginTest` 是最完整的语义样例，比线上抓包更容易读。

## 相关知识文件

- `knowledge/dsl-layers.md` — 三层 DSL 关系
- `knowledge/meta-dsl/meta-dsl.md` — a 层规范（agent 主要产出）
- `knowledge/query-dsl/query-dsl.md` — b 层规范（本层的直接上游）
- `knowledge/meta-dsl/rerank-exp4j-expression.md` — rerank 表达式（喂给 `rerank_extend` 的模型 JSON 里）
- `knowledge/meta-dsl/script-func-functionquery.md` — function query / ValueSourceParser 引擎
