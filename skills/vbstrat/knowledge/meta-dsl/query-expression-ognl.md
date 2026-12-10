# meta-dsl query 里 expression 的 OGNL 用法参考

> **适用范围：meta-dsl 所有 query 里 `HumanExpressionBO` 的取值字符串。**
> 即 BO 形态里 `{"expression": "<这里>"}` 内层那段字符串——`match`/`range`/`payloadScore` 等的 `expression`/`lower`/`upper`/`key`/`value`，`when` 的 `condition`，`boost` 的 `boostExpression`，几乎每个 query 都有的 `enabled`，以及 `foreach` 的 `params[].expression`、`script` 的 `source` 等的**最外层取值**。
> 底层是 **OGNL 表达式**（Object-Graph Navigation Language），引擎为 `client-ognl`，由 meta 服务在 `generateDsl`（a→b 层编译）阶段提前编译求值，把结果替换进下游查询。
> 表达式里能直接写 `CollectionUtils.xxx()` 这类调用，是因为引擎维护了一张「标签 → Java 类」注册表（见第三节），**可用能力远比现网已用到的多**。

## ⚠️ 这是第 4 套表达式，与下面三套严禁混淆

搜推策略里**名字都叫 expression / function，但求值引擎完全不同**，能写的内容、变量、函数都不一样：

| # | 位置 | 引擎 | 变量/能写 | 规范 |
|---|---|---|---|---|
| **本文** | **meta-dsl query 的 `{"expression":"..."}`** | **OGNL** | `$qu`/`$request`/`$dynamic`/`$node` + `CollectionUtils`/`StringUtils`/`NumberUtils` 等 | 本文 |
| ① | `rerank.expression` | exp4j（`Exp4jUtil`） | 只能 features 的 key + `_score`，纯标量算术 | rerank-exp4j-expression.md |
| ② | `script`(lang=func) 的 `source` | Solr/Lucene FunctionQuery | 字段名/函数/`query(子查询)` | script-func-functionquery.md |
| ③ | `foreach` 的 `params.expression` 里的 **func 函数** | dsl-api `ValueSourceParser` | `getByKey`/`get`/`containsAny`/`equals`/`not`/`and`/`or`/`gt`/`isNull`/`contains` 等 | [../query-dsl/foreach-functions.md](../query-dsl/foreach-functions.md) |

> 注意：③ 是 foreach `params.expression` 里**可选**用到的 func 函数层；而 foreach 的 `params.expression` **整体也是一个 OGNL 表达式**（如 `$request.orgLabels`、`$qu.items.{#this.orgId}`），所以本文（OGNL）同样适用于 foreach 的 params。两者关系：OGNL 是外壳，`getByKey(...)` 等 func 函数是 OGNL 里可调用的一类辅助调用。

---

## 一、变量根（`$` 开头，运行期注入的上下文）

OGNL 表达式从这些根对象出发做属性导航。实测分布（vbstrat 现有策略）：

| 变量根 | 频次 | 含义 |
|---|---|---|
| `$qu` | 高 | **qu 上下文**：query understanding 产出的结构化理解结果（意图、画像、知识、特征等）。字段定义查 `vbstrat params --expr '$qu.xxx'` |
| `$request` | 高 | **请求入参**：C/B 端搜索/推荐的原始请求字段。字段定义查 `vbstrat params --expr '$request.xxx' --business <bt>` |
| `$dynamic` | 中 | **动态调参上下文**：`$dynamic.rule.filter.xxx.options.xxx`（开关/筛选项）、`$dynamic.context.xxx`（运行期注入的中间值，如向量、行业列表） |
| `$node` | 低 | **召回节点上下文**：如 `$node.containsKey(1)`、`$node[1].foundCount`（取其他节点的结果数，常见于 output 节点的 `foundCountExpression`） |
| `$source` / `$index` | 极低 | 数据源 / 索引相关，少见 |

> 引擎侧还会注入 `$strategy`（策略）、`$businessType`（业务类型）、`$id`（文档 ID）等变量，但这几个主要用在 **actuator 执行期 / ranker** 的表达式里，**现网 meta-dsl 的 query expression 里未见用例**——需要用先用 `vbstrat debug` 验证能不能取到值。

> 属性导航：`$qu.org.orgKgLink.kgId`、`$dynamic.rule.filter.filterAge.options.filterAge`。链路中任一段为 null 直接访问会 NPE（见第六节避坑）。

---

## 二、OGNL 标准语法（真实策略在用的子集）

| 语法 | 示例（均来自现网策略） | 说明 |
|---|---|---|
| 属性导航 | `$qu.job.employmentType`、`$dynamic.context.rerankIndustries` | 点号逐级取属性 |
| 字面量 | `1`、`0`、`'999999'`、`99999999`、`true`、`{}`（空集合） | 数字、单引号字符串、布尔、空集合字面量 |
| 比较 | `==` `!=` `>=` `<=` `>` `<` | `2 == (...)`、`$qu.x!=null`、`null!=$request.location` |
| 逻辑 | `&&` `\|\|` `!` | `CollectionUtils.isNotEmpty(a) && (isNotEmpty(b) \|\| isNotEmpty(c))`、`!(...)` |
| 三元 | `cond ? a : b`（可嵌套链） | `($qu.job!=null&&$qu.job.maxSalary!=null)?$qu.job.maxSalary:99999999` |
| 算术 | `+` `-` `*` `/` | `$qu.job.cityId + " " + $qu.job.provinceId`、`($qu.job.minSalary * 0.8).intValue()` |
| 方法调用 | `obj.method(args)` | `($qu.job.minSalary*0.8).intValue()`、`xxx.get(0)`、`list.contains(x)`、`str.startsWith("1_")` |
| 局部变量 | `#name = 表达式` （逗号分隔多语句，取最后值） | `(#titleTypeList=CollectionUtils.listOf(...), CollectionUtils.joinToString(#titleTypeList,...))` |
| `#this` | 集合投影/选择里的当前元素 | `list.{?#this.dim=='photo'}` |
| 索引/下标 | `arr[0]`、`map[key]` | `$node[1].foundCount`、`$qu.dynamic.recalls[key].context` |
| **List 字面量** | `{a, b, c}` —— 注意它是 **List，不是数组** | `CollectionUtils.containsAny($request.desiredIndustries,{1600000000,1600020000})` |
| **Map 字面量** | `#{"k": v, ...}` | `#{"order": $qu.exts.order}` |

> 局部变量的写法：meta-dsl 现网**统一用原生 `#var`（719 处）**。引擎还支持把 `T.x` 当作 `#x` 的语法糖（解析期把 `T.` 直接替换成 `#`），但 **meta-dsl 里 0 处在用**（那是 actuator/ranker 侧的习惯写法）——**写 meta-dsl 就用 `#var`**，不要引入 `T.`。

### SpEL 风格的集合投影 / 选择（OGNL 投影语法）

> 现网大量使用，是从对象列表抽字段、筛元素的核心。

| 写法 | 含义 | 示例 |
|---|---|---|
| `list.{属性}` | **投影**：抽每个元素的某属性成新列表 | `$qu.resumeFilter.residences.{cityId}`、`nlpJobTypes.{jobType}` |
| `list.{? 条件}` | **选择**：筛出满足条件的元素 | `recalls.keys.{?#this.startsWith("1_")}`、`tags.{?#this.dim=='photo' && #this.emotion==...}` |
| `list.{^ 条件}` / `list.{$ 条件}` | 取**第一个** / **最后一个**匹配元素 | `tags.{^#this.weight>0.5}` |
| `list.{?(表达式)}.{属性}` | 选择后再投影 | `$qu.jobTypeToMajor.majors.{?(score == 2.0)}.{name}` |
| `list.{#x=#this.f, #x}` | 投影中带局部变量计算 | `items.{#list=#this.orgId,#list}` |

---

## 三、可用标签总览（能调哪些 Java 工具类）

### 3.1 机制：为什么能直接写 `CollectionUtils.isNotEmpty(...)`

OGNL 原生调静态方法必须写 `@全限定类名@方法(...)`。引擎维护了一张「标签 → Java 类」注册表，**在解析期做前缀文本替换**：

```
CollectionUtils.  →  @com.zhaopin.loadbalancer.common.util.CollectionUtils@
```

注册是**类级别**的，方法走反射——工具类新增 `public static` 方法后表达式里**立即可用**，无需改注册代码。所以下面每个类的**全部 `public static` 成员都能调**，不只是现网用过的那几个。

### 3.2 标签注册表 + 现网 meta-dsl 验证情况

> 「meta-dsl 用量」统计口径：本地已下载策略的 `strategy.json` + `predefined/*.json`
>
> 下表只给标签级结论。**每个类到底有哪些方法、签名是什么**，见 [ognl-method-index.md](./ognl-method-index.md)（源码抽取，503 个方法名 / 1570 个重载）。

| 层 | 标签 | 目标类 | meta-dsl 现网用量 |
|---|---|---|---|
| 1 | `Math.` | `java.lang.Math` | ✅ 418 处：`round`(397)、`min`(20)、`max`(1)（`pow` / `sqrt` / `log` 只在 ranker 里出现） |
| 1 | `Objects.` | `java.util.Objects` | ✅ 192 处：`nonNull`(190)、`isNull`(2) |
| 1 | `Collections.` | `java.util.Collections` | ✅ `emptyList`(72) |
| 1 | `String.` `Integer.` `Long.` `Double.` `Boolean.` `Character.` `Byte.` `Short.` `Float.` | 包装类 | ✅ `String.format`(465)、`String.valueOf`(129)、`Integer.valueOf`(189)、`Float.parseFloat`(2)、`Long.valueOf`(1) |
| 1 | `Arrays.` | `java.util.Arrays` | 现网 0 处（命中全在 groovy ranker 里） |
| 1 | `Cast.` / `Convert.` | `client.ognl.udf.Converter`（**两个标签同一个类**） | ✅ `Cast.` 共 722 处；`Convert.` 0 处（用 `Cast.` 就行） |
| 1 | `F.` | `client.ognl.udf.Func` | 现网 0 处（ranker 配置里有 `F.sigmoid`） |
| 1 | `DateTime.` | `client.ognl.udf.DateTime`（当前时间字段快取） | ⚠️ 编译期求值（现网 0 处，时间处理走 `DateUtils.`） |
| 1 | `Java.` `Groovy.` `Javascript.` `Python.` `Fast.` | 脚本仓库入口 | 现网 0 处（ranking 配置里有 `Groovy.evalDouble`） |
| 1 | `T.` | 被直接替换成 `#`（变量语法糖） | ❌ meta-dsl **0 处**，统一用原生 `#var`（719 处） |
| 2 | `CollectionUtils.` | `loadbalancer.common.util.CollectionUtils` | ✅ **最高频** 18768 处（65 个方法名里只用到 13 个） |
| 2 | `StringUtils.` | `loadbalancer.common.util.StringUtils` | ✅ **高频** 8093 处（102 个方法名里只用到 9 个） |
| 2 | `DateUtils.` | `loadbalancer.common.util.DateUtils` | ✅ 837 处 |
| 2 | `ConvertUtils.` | `loadbalancer.common.util.ConvertUtils` | ✅ 297 处 |
| 2 | `JsonParser.` | `config.api.parser.JsonParser`（fastjson 1.x） | ✅ 1 处（`fromMap`） |
| 2 | `Json2Parser.` | `config.api.parser.Json2Parser`（fastjson 2.x） | 现网 0 处（同类需求走 `JsonParser.`） |
| 2 | `Sys.` | `loadbalancer.common.Sys`（环境/主机信息） | ⚠️ 编译期求值（现网 0 处） |
| 2 | `Guard.` | `loadbalancer.common.Guard`（参数断言） | ⚠️ **校验失败直接抛异常**（现网 0 处） |
| — | `NumberUtils.` | `search.expression.udf.NumberUtils`（业务侧工具类） | ✅ `isPositive`(192)；共 4 个方法，见 4.8 |

**怎么用这张表（符号是「标签级」的，对应整个类）：**

- **✅ = 现网 meta-dsl 已验证**，直接用，照现网写法抄。
- **无符号 = 引擎注册了、能用，只是本地策略里 0 处，没现成参照可抄。** 自己判断语义，拿不准 `vbstrat debug` 跑一条看编译结果。
- **⚠️ = 这个标签自带真实风险**，两类：
  - **编译期求值**（`DateTime.` / `Sys.`）：所有 expression 统一在 `generateDsl`（a→b 层）**编译期**求值，`DateTime.getDayOfWeek()` 拿到的是编译那一刻的日期而非请求当天，`Sys.*` 反映的是编译机器的环境而非实际执行机器。这类错**不报警，只会静默给个错值**，比直接 500 难查得多。
  - **失败抛异常**（`Guard.`）：断言不过 → 整条策略 500。
- **❌ = 别在 meta-dsl 里用。**

> 用量数字是**参照信息，不是准入门槛**。“现网 0 处”只说明没现成参照，**不等于不能用**；标 ⚠️ 的几个是因为求值时机 / 异常行为真有坑，跟有没有人用过无关。

> 这里的 ✅/⚠️/❌ 只回答「**这个标签**能不能用」。第四节各表里还有一套 ⭐/⚠️ 是**方法级**的，两者不是一回事。

---

## 四、各标签方法清单（调用形态 `Xxx.method(...)`）

读这一节前先明确三件事。

**① 下面是筛过的推荐清单，不是全集——全集在 [ognl-method-index.md](./ognl-method-index.md)。**
注册是**类级别**、方法走反射，所以每个类的全部 `public static` 方法**都调得到**：源码实测 **503 个方法名 / 1570 个重载**，而现网 meta-dsl 真正用到的只有 **39 个方法名（7.8%）**。这里只抄常用的那部分。

**没列在本节 ≠ 不该用。** 选方法的依据只有两条：**语义是不是匹配你的需求** + **签名 OGNL 能不能写出来**。现网用量只是「有没有现成参照可拄」，不是准入门槛。比如 `CollectionUtils.merge(List<T>...)` 变参重载现网 0 用例，但它是唯一一步完成「多路合并 + 去重 + 保序」的方法——需要去重时它就是正确选择。没现成参照就自己判断语义，拿不准 `vbstrat debug` 跑一条看编译结果。签名、现网用量与真实写法示例都在索引里逐个列了。

**② 返回值不是终点。**
`Xxx.method(...)` 的结果可以继续点属性、继续套函数、参与逻辑与算术运算：

```text
CollectionUtils.isNotEmpty($request.workRegionIds) && $request.pageIndex < 3
CollectionUtils.getFirstNotNullValue(list).cityId
CollectionUtils.joinToString(CollectionUtils.distinct(x), ' ', '999999')
```

**③ 本节符号是「方法级」，与 3.2 注册表的「标签级」符号不是一套。**

| | 粒度 | 符号 | 回答的问题 |
|---|---|---|---|
| 3.2 注册表 | 标签（类） | ✅ / ⚠️ / ❌ | `DateUtils.` 这个**标签**能不能用 |
| 本节各表 | 方法 | ⭐ / ⚠️ | `DateUtils.format` 这个**方法**要不要优先选 |

- ⭐ = 现网高频 / 写 DSL 必备，照着抄。
- ⚠️ = 这个**方法自带坑**：要么失败抛异常（`parse` 无默认值重载、`Guard.*`），要么结果不可复现（`uuid` / `random`），要么语义容易读错（`joinToString` 二参）。跟用量高低无关。
- 无标记 = 能用、不高频、也没坑。

**通用禁忌：需要传「一段行为」的重载，OGNL 里写不出来。**
表达式没有 lambda 语法、也没法 new 匿名类，这类参数根本填不进去：

```text
CollectionUtils.partition(list, x -> x > 0)          ✗ OGNL 没有 -> 语法
CollectionUtils.moveToFront(list, 某个 Predicate)      ✗ 造不出 Predicate 实例
Guard.notNull(obj, () -> "msg")                     ✗ 造不出 Supplier
```

所以 `CollectionUtils.moveToFront*`、`partition(List, Predicate)`、`Sys.safeRun*`、`Guard.xxx(Supplier)` 这类**一律当「只能 Java 侧用」，本节不收**。注意是**按重载**看不是按方法名看——`partition(list, 5)` 这个按大小分组的重载完全能写，只是传 `Predicate` 的那个不行。变参 `T...` 不在此列，`listOf(1,2,3)`、`merge(a,b,c)` 都调得通（运行时按变参匹配重载，同名有定参重载时定参优先），只是变参实现内部常不判 null，入参要自己兜底。哪个方法的哪些重载卡在这里，[ognl-method-index.md](./ognl-method-index.md) 逐个标了。要达到同样效果得换路子：

| 想做的事 | OGNL 里的替代 |
|---|---|
| 按条件过滤 | SpEL 选择 `.{? #this.cityId != null}` |
| 排序 | 交给 `sort` 节点或 `rerank`，别在 expression 里排（`CollectionUtils.sort` 只能排 Map，没有 List 重载） |
| 提字段 / 拉平嵌套 | SpEL 投影 `.{cityId}` + `CollectionUtils.flatten` |

### 4.1 `CollectionUtils.` ⭐ 集合工具（用量最高，万级）

**判空 / 大小**

| 方法 | 说明 |
|---|---|
| `isEmpty(x)` / `isNotEmpty(x)` ⭐ | `Object[]`、`Collection`、`Map` 三种重载都有；`enabled`/`condition` 的主力写法 |
| `size(Collection)` | null 安全取长度 |
| `isAllNullValue(Map)` / `isAllNullValue(Collection)` | 是否全为空值 |

**包含 / 取元素**

| 方法 | 说明 |
|---|---|
| `contains(coll, value)` | 包含单值 |
| `containsAny(list, values)` ⭐ | 包含任意一个；第二参写 OGNL List 字面量 `{1600000000,1600020000}` 或 `listOf(...)` |
| `getElementByIndex(list, i)` ⭐ | **越界返回 null，不抛异常**——取第 i 个元素优先用它，别写 `list.get(i)`（越界直接 500） |
| `getFirstNotNullValue(coll)` | 取首个非 null 元素，做多来源兜底很顺手 |
| `allEqual(arr)` | 数组元素是否全相等 |

**构造集合 / Map**

| 方法 | 说明 |
|---|---|
| `listOf()` / `listOf(a, b, ...)` ⭐ | 构造 List；`listOf()` 空列表常作兜底返回值 |
| `setOf()` / `setOf(...)` | 构造 Set（去重语义） |
| `mapOf(k1,v1)` … `mapOf(k1,v1,…,k7,v7)` | 最多 7 对键值直接建 Map（给 `#{...}` 之外的另一种写法） |
| `emptyMap([boolean ordered][, int cap])` | **可写的空 Map**，区别于 `Collections.emptyMap()`（不可写） |
| `joinToList(String...)` | 变长字符串 → List |
| `newIntList(int maxValue)` | `0..maxValue` 的整数列表 |
| `toMap(String[] names, Object[] values)` / `mapEntry(k,v)` | 名值配对成 Map |

**合并 / 拼接 / 裁剪**

| 方法 | 说明 |
|---|---|
| `merge(a, b)` ⭐ | 同类型合并，**不去重**，单侧为 null 返回另一侧；`Map`/`Collection`/`Set`/`List`/数组/8 种原始类型数组都有重载 |
| `merge(List<T>... lines)` | 多路合并，内部 `LinkedHashSet`，**一步完成合并 + 去重 + 保序**（省掉外面套一层 `distinct`）；但 `addAll` 不判 null，**每个入参必须先兜底成 `listOf()`** |
| `mergeArrayAndCollection(arr, coll)` / `mergeCollectionAndArray(coll, arr)` | 数组与集合混合合并，语义比 `merge` 明确 |
| `concat(a, b)` / `join(coll1, coll2)` | 顺序连接 |
| `flatten(Collection<Collection>)` | 嵌套列表展平（多路召回词表拉平常用） |
| `distinct(coll)` | 去重 |
| `limit(list, n)` | 截前 N 个（喂给 match 的多值控量常用） |
| `remove(arr, value)` | 移除元素返回新数组 |
| `chunk(list, size)` / `partition(list, size)` | 按大小分片（**注意**：`partition(List, Predicate)` 那个重载表达式里用不了） |
| `copyOf(List<Map>)` | 深拷贝 `List<Map>` |
| `putIfAbsent(from, to)` | 批量补齐缺失键 |

**字符串化 ⭐（喂 match/range 多值的关键，也是最容易读错的一处）**

| 方法 | 说明 |
|---|---|
| `joinToString(coll)` | **默认分隔符就是空格**，空集合返回空串 |
| `joinToString(coll, defaultValue)` ⭐ | **第二参是「空集合兜底值」，不是分隔符**；分隔符仍是空格 |
| `joinToString(coll, delimiter, defaultValue)` ⭐ | 三参才是「指定分隔符 + 兜底值」 |
| `join(Map)` | Map 拼成串 |

> ⚠️ **别把二参当分隔符读**。现网 `joinToString($request.majors,"*")`（112 处）、`joinToString($dynamic.context.rerankIndustries,"999999")`（366 处）里的 `"*"` / `"999999"` 都是**空集合时返回的兜底值**——`"*"` = 空则匹配全部，`"999999"` = 空则用哨兵不命中，两种业务意图。真要指定分隔符必须写三参，如现网 `joinToString($qu.keywordVector.vectors,",","999999")`。

**嵌套取值 / `List<Map>` 加工**

| 方法 | 说明 |
|---|---|
| `getParamValue(map, p1 … p10)` | 逐层下钻取嵌套值（1~10 层重载），任一层缺失返回 null —— **天然防 NPE**，替代长串 `a.b.c` |
| `getNestedMapValue(map, path)` / `getNestedMapValue(map, path...)` | 按路径串 / 路径段取值 |
| `extractKeys(map, k...)` / `extractKeysByString(map, "k1,k2")` | 抽子 Map |
| `getMapFieldValues(list, field)` | 从 `List<Map>` 抽某字段的值列表（等价于 OGNL 投影 `list.{field}`，对 Map 元素更稳） |
| `joinMapFieldValues(list, field, delimiter)` | 抽字段并拼串，一步到位 |
| `getMapFieldValuesDescByScoreField(list, field, scoreField)` / `...AscByScoreField(...)` | 按 score 字段排序后抽取（取 TopN 词/行业常用） |
| `joinMapFieldValuesDescByScoreField(list, field, scoreField, delimiter)` / `...Asc...` | 排序后抽取并拼串 |
| `sortByScoreField(list, scoreField, desc)` / `getScore(obj, scoreFieldName)` | 排序 / 取分值 |

**字符串集合批处理 / 其它**

| 方法 | 说明 |
|---|---|
| `replace(coll, regex, replacement)` / `replaceIgnoreEmptyValue(...)` | 批量正则替换 |
| `pad(coll, prefix, suffix)` ⭐ | 批量加前后缀（给每个词包 `field:` 或加引号时很省事） |
| `padLeft(coll, len, char)` | 批量左填充（补齐编码位数，如 city id 对齐） |
| `splitItem(coll, delimiter, index)` | 每项切分后取第 index 段（拆 `1_xxx` 这类复合 id 常用） |
| `asc(map)` / `desc(map)` / `sort(map, desc)` | 按 value 排序返回有序 Map |
| `jaccardSimilarity(setA, setB)` | 集合相似度 |
| `isIntegerArray(arr)` / `toIntegerArray(arr)` | 整数数组判定 / 转换 |

### 4.2 `StringUtils.` ⭐ 字符串工具（方法量最大）

**判空 / 判定 / 转换**

| 方法 | 说明 |
|---|---|
| `isEmpty` / `isNotEmpty` / `isBlank` / `isNotBlank` ⭐ | 基础判空 |
| `isNullOrEmpty(Object)` / `isNotNullOrEmpty(Object)` ⭐ | **泛化判空**，String/数组/Collection/Map 都吃——不确定类型时用这个最稳 |
| `isNullOrWhiteSpace(Object)` / `isNotNullOrWhiteSpace(Object)` | 泛化判空 + 空白 |
| `isNoneEmpty(s...)` / `isAnyEmpty(s...)` | 多个串同时判 |
| `defaultIfEmpty(s, default)` ⭐ | 空则取默认，比三元短 |
| `toString(obj)` / `toString(obj, default)` ⭐ | 安全 toString + 兜底（现网哨兵值主力） |
| `isEquals(a, b)` | null 安全等值比较 |
| `isNumber(s)` | 数字判定（支持 `+-`、小数、类型后缀） |
| `isInCollection(s, coll)` | 在集合中 |
| `startsWith(s, prefix)` / `endsWith(s, Collection<String>)` | 前后缀判定（后者可一次比多个后缀） |
| `isChinese(char)` / `isContainsChinese(s)` / `isPunctuation(char)` / `isMessy(s)` | 中文与乱码判定（关键词清洗常用） |
| `toIntValues(s[, delim])` / `toFloatValues(...)` / `toDoubleValues(...)` | 串 → 数字列表（向量/多值入参解析） |
| `length(CharSequence)` | null 安全长度 |

**切分 / 拼接 / 截取**

| 方法 | 说明 |
|---|---|
| `split(s, delimiter)` / `split(s, delimiter, ignoreEmptyEntries)` ⭐ | 返回 `List<String>`，**表达式里首选**（其它 `split` 重载返回数组，后续不好接投影） |
| `splitFirst(s, delim)` | 只取第一段 |
| `splitToList(s, len)` / `splitToList(s, delim)` | 定长切分 / 按分隔符切 |
| `splitToCharacters(s)` ⭐ | 逐字拆分（**中文分字**做 ngram/前缀匹配常用） |
| `splitAndJoinCharacters(s[, delimiter])` | 逐字拆分后重新拼接 |
| `splitByWholeSeparator(s, sep[, max])` / `splitPreserveAllTokens(...)` / `splitByCharacterTypeCamelCase(s)` | 整串分隔符 / 保留空段 / 驼峰切分（返回数组） |
| `join(coll)` / `join(coll, delimiter)` / `join(coll, delimiter, prefix, suffix)` / `join(delimiter, obj...)` | 拼接全家桶（`prefix/suffix` 版可直接产出 `(a OR b)` 这种片段） |
| `subString(s, begin, len)` ⭐ | **越界安全**截取 |
| `truncate(s, maxLength)` / `substringAfter(s, sep)` / `removeEnd(s, endChars)` | 截断 / 取分隔符之后 / 去尾 |
| `padLeft(s, len, char)` / `padRight(...)` / `repeat(s, n)` | 填充 / 重复 |
| `strip(s[, stripChars])` / `stripStart` / `stripEnd` / `stripToNull` / `stripToEmpty` / `stripAll(...)` | 修边全家桶 |
| `reverse(s)` / `toTitleCase(s)` | 反转 / 首字母大写 |

**替换 / 模板**

| 方法 | 说明 |
|---|---|
| `replace(text, search, replacement[, max])` / `replaceAll(src, search, replace)` | 字面量替换 |
| `replaceVar(s, Map)` | `${var}` 变量替换 |
| `replace(template, Map[, defaultValue])` | 模板渲染，缺失键给默认 |
| `clearBlank(s)` / `compressBlank(s)` | 去所有空白 / 多空白压成一个（关键词归一化常用） |

**转义 / 编码 ⚠️ 写召回 DSL 的安全阀**

| 方法 | 说明 |
|---|---|
| `escapeSolrString(s)` ⭐⚠️ | **Solr 查询串转义**。凡是把用户输入 / 外部文本拼进 `match` 的 `expression`，都该先过这一层，否则 `:`、`(`、`"`、`^`、`~` 等字符会破坏查询语法甚至整条 500 |
| `escapeJson(obj)` / `escape` / `unescape` | JSON / 通用转义 |
| `removeSpecialChar(s)` / `removeNumber(s)` / `removeTrailingPunctuation(s)` / `getChinese(s)` | 去特殊字符 / 数字 / 尾标点 / 只留中文 |
| `toDBC(s)` | 全角转半角（**关键词归一化必备**） |
| `removeHtml(s)` / `removeHtmlTags(s)` / `escapeHtml` / `escapeXml` / `urlEncode` / `urlDecode` | HTML/XML/URL 处理 |

**查找 / 格式化 / 随机**

| 方法 | 说明 |
|---|---|
| `indexOf(String[], s)` / `indexOf(Collection, s)` | 找下标，未找到返回 `INDEX_NOT_FOUND`(-1) |
| `format(message, args...)` | 占位格式化 |
| `getPercent(num, total[, digits])` / `sigmoid(x)` | 百分比串 / Sigmoid |
| `getRandomString(String[])` / `getRandomFromString(s, delimiter)` ⚠️ | 随机取一项——**每次求值结果不同**，会让同一请求的召回不可复现，做随机/打散前想清楚 |
| `uuid()` / `generateRandomId(len)` | ID 生成（同上，慎用） |

**可直接引用的常量**：`EMPTY`(`""`)、`SPACE`、`EMPTY_JSON`(`{}`)、`EMPTY_JSON_ARRAY`(`[]`)、`ALL`(`*`)、`TRUE`/`FALSE`/`NULL`/`DEFAULT`/`NONE`、`INDEX_NOT_FOUND`(-1)，写法 `StringUtils.ALL`。另有 `CHINESE_PATTERN`、`NUMBER_PATTERN`、`HTML_PATTERN` 等 `Pattern` 常量可传给需要 `Pattern` 的方法。

### 4.3 类型转换 `Cast.` ⭐ / `Convert.` / `ConvertUtils.`

`Cast.` 与 `Convert.` **是同一个类**（`client.ognl.udf.Converter`）的两个标签；`ConvertUtils.` 是 loadbalancer 的另一个类，单值转换方法名完全一致。现网统一用 `Cast.`（757 处）+ `ConvertUtils.`（297 处）。

**单值转换**——每个都有 `(obj)` 和 `(obj, defaultValue)` 两个重载，**永远用带默认值的那个**：

| 目标 | 包装类型 | 原始类型 |
|---|---|---|
| String / Number | `toString` / `toNumber` | — |
| Boolean | `toBoolean` ⭐ | `toBooleanValue` |
| Integer / Long | `toInteger` / `toLong` ⭐ | `toIntValue` / `toLongValue` |
| Float / Double | `toFloat` / `toDouble` | `toFloatValue` / `toDoubleValue` |
| Byte / Short | `toByte` / `toShort` | `toByteValue` / `toShortValue` |
| BigInteger / BigDecimal | `toBigInteger` / `toBigDecimal` | — |

**批量转换（仅 `Cast.`/`Convert.` 有）**：`toStrings(obj...)`、`toIntegers`、`toLongs`、`toDoubles`、`toBooleans`、`toBigDecimals` … 变长参数 → List。

**泛型强转**：

| 方法 | 说明 |
|---|---|
| `Cast.cast(obj, defaultValue)` | 按默认值类型推断，失败取默认——**表达式里更好用**，不用写 Class 字面量 |
| `ConvertUtils.cast(obj, "Integer")` | 按**类型名字符串**转换，`Cast.` 没有这个重载 |
| `ConvertUtils.isDataNull(obj)` | 泛化空值判定 |

> ⚠️ `Cast.toBytes(obj...)` 返回 `List<Byte>`，不是字节数组序列化，别和 `JsonParser.toBytes` 混。
>
> `NumberUtils.isPositive(n)` ⭐(192)——业务侧注册的标签（不在 client-ognl 两层注册表里），正数判断；现网常用于「有值且 > 0」的 `enabled` 判定。

### 4.4 `DateUtils.` ⭐ 日期时间（约 857 处）

| 方法 | 说明 |
|---|---|
| `timeNow()` / `timeNow(format)` / `timeNowMillis()` ⭐ | 当前时间串 / 毫秒 |
| `format(obj[, format])` ⭐ | Date / 时间串 / 时间戳 通吃的格式化 |
| `format(obj, format, addYears[, addMonths[, addDays[, addHours[, addMinutes]]]])` ⭐ | **格式化 + 偏移一步完成**，做「近 N 天/月」时间过滤最常用 |
| `plus(date, y,M,d,H,m)` / `plusDays` / `plusMonths` / `plusYears` / `plusHours` / `plusMinutes` | 纯偏移 |
| `parse(value[, format[, TimeZone[, Date defaultValue]]])` ⭐ | 解析；**四参重载失败不抛异常、返回默认值**，处理脏时间串用它 |
| `toTs(...)` → `long` / `toTimestamp(...)` → 串 | 转时间戳 |
| `fromTimestamp(long/String)` / `formatFromTimestamp(ts[, format])` | 时间戳 → Date / 直接格式化 |
| `reFormat(value[, format], newFormat[, TimeZone[, default]])` | 格式互转 |
| `toUtc(ts[, format])` / `toEpochMilliWithUtcTime(s)` / `toEpochMilliWithUtcTimeFromNow(s)` | UTC 互转（索引里存 UTC 串时用） |
| `getYearMonth([plusYears])` / `getYear()` / `getMonth()` / `getDay()` / `getHour()` ⭐ | **当前时间字段快取**（串形态）——拼**分区/分片字段名**的标准写法 |
| `getYearMonthIntValue()` / `getYearIntValue()` / `getMonthIntValue()` / `getDayIntValue()` / `getHourIntValue()` | 同上，整数形态，可直接进 `range` |
| `isBetweenHour(lower, upper)` / `isBetweenDay` / `isBetweenMonth` / `isBetweenYear` ⭐ | **按时段生效的策略开关**：`enabled` 里写 `DateUtils.isBetweenHour(9,18)` |
| `getDuration(start, end, format)` / `getDurationWithNow(start, format)` | 时长计算 |
| `isFormatMatch(value, format)` | 格式校验 |

**常量**：`DEFAULT_FORMAT`(`yyyy-MM-dd HH:mm:ss`)、`DEFAULT_FORMAT_MILLIS`、`DEFAULT_UTC_FORMAT_MILLIS`(`yyyy-MM-dd'T'HH:mm:ss.SSS'Z'`)。

> ⚠️ 时间类函数**每次求值都取当前时间**，`generateDsl` 阶段算出来的值会被固化进下游查询——跨时区/跨小时边界的语义要按「编译时刻」理解，不是「检索时刻」。

### 4.5 JDK 原生标签（`Math.` / `Objects.` / `Collections.` / 包装类）

| 方法 | 说明 |
|---|---|
| `Math.round(x)` ⭐(397) / `min` / `max` / `pow` / `sqrt` / `log` / `abs` / `floor` / `ceil` | 数学运算；`Math.round` 常配合 `($x*0.8)` 做区间缩放 |
| `Objects.nonNull(x)` ⭐(190) / `Objects.isNull(x)` | 判空（比 `!=null` 更清楚，语义一致） |
| `Collections.emptyList()` ⭐(72) | 空列表兜底（**不可写**，要可写空集合用 `CollectionUtils.listOf()` / `emptyMap()`） |
| `Integer.valueOf(s)` ⭐(189) / `Long.valueOf(s)` / `Double.valueOf(s)` | 串转数字——**解析失败抛异常**，脏数据优先用 `Cast.toInteger(s, 默认)` |
| `String.format(fmt, args...)` / `String.valueOf(x)` | 格式化 |
| `Integer.MAX_VALUE` / `Long.MAX_VALUE` | 上界常量（`range` 的 `upper` 兜底可用） |
| `Arrays.` | 现网 meta-dsl 0 处（命中全在 groovy ranker 里），但标签已注册，`Arrays.asList(…)` 这类照样能调 |

### 4.6 `JsonParser.` / `Json2Parser.` JSON 解析

`JsonParser.` = fastjson 1.x（现网 meta-dsl 仅 1 处 `fromMap`）；`Json2Parser.` = fastjson 2.x（现网 0 处，方法名与 1.x 基本对应，能用，只是没现成参照）。

| 方法 | 说明 |
|---|---|
| `fromMap(s)` → `Map<String,Object>` | 解析成 Map，接着用 `CollectionUtils.getParamValue(...)` 下钻 |
| `fromList(s)` → `List<Map>` / `fromArray(s, Class)` | 解析成列表 |
| `fromIntArray(s)` / `fromLongArray` / `fromDoubleArray` / `fromStringArray` | 解析成对应类型列表（向量串解析） |
| `eval(root, path)` ⭐ | **JSONPath 取值**，一步从嵌套结构里取值；路径不存在返回 null，**要兜底得自己套三元** |
| `to(obj)` / `toPretty(obj)` / `toMap(obj)` | 序列化（表达式里少用） |
| `isValidObject(s)` / `isValidArray(s)` | JSON 合法性校验 |

### 4.7 引擎函数库 `F.` / `DateTime.` / `Sys.` / `Guard.`（现网 0 处）

这四个标签引擎都注册了、都调得到，只是现网 meta-dsl 里 0 处（`F.`/`Groovy.` 只在 ranking 配置里出现）——**没现成参照，不等于不能用**。其中 `DateTime.` / `Sys.` 语义与编译期求值冲突、`Guard.` 失败抛异常，这两类是真风险（见下）；`F.` 就只是没人用。首次用先 `vbstrat debug` 跑一条，看 `generateDsl` 阶段能不能取到值。

**`F.`（`client.ognl.udf.Func`）—— 能力上和 `CollectionUtils`/`StringUtils` 大量重叠，meta-dsl 里优先用后两者。** 独有、值得知道的：

| 方法 | 说明 |
|---|---|
| `sumTermWeight(s)` / `toTermWeight(s)` / `getTermWeight(term, weightMap)` / `toPayload(map)` | **`词^权重` 串的解析与求和**，`payloadScore`/`payloadBoost` 场景里独一份的能力 |
| `matchScore(leftWords, rightWords)` / `simHash(s1, s2)` | 词集合匹配打分 / SimHash 相似度 |
| `coordinate("经度,纬度")` / `distance(lng1,lat1,lng2,lat2)` / `distance(strA, strB)` / `coordinateInvert(s)` | 坐标解析、两点距离、经纬度对调（`distance` query 之外自己算距离时用） |
| `sigmoid(x)` / `sum(coll)` / `max(coll)` / `min(coll)` / `max(a,b,…)` 最多 6 参 | 归一化 / 聚合 / 多值极值 |
| `getParamValue(ctx, p1 … p10)` / `isExists(source, tag)` | 嵌套取值 / 包含判定（同 `CollectionUtils.getParamValue`） |
| `isNullOrEmpty(obj)` / `defaultIfEmpty(s, default)` | 泛化判空 / 兜底 |
| `echo(obj)` | 打印，只用于调试 |

**`DateTime.`（当前时间字段快取，全部无参）**：`getYear()` `getMonth()` `getDayOfYear()` `getDayOfMonth()` `getDayOfWeek()` `getHour()` `getMinute()` `getSecond()`。meta-dsl 里同类需求走 `DateUtils.getYearMonth()` 一族（已验证）。

**`Sys.`（运行时环境）**——真正有策略价值的是环境判定常量：

| 成员 | 说明 |
|---|---|
| `Sys.IS_QA_RUNTIME` / `IS_PRE_RUNTIME` / `IS_ONLINE_RUNTIME` | **环境常量**，做「只在预发生效」的灰度开关可以写进 `enabled` |
| `Sys.isQaRuntime()` / `isPreRuntime()` / `isOnlineRuntime()` | 同上的方法形态 |
| `Sys.getEnv(name[, default])` | 读环境变量 |
| `Sys.CLUSTER` / `APP_NAME` / `HOST_NAME` / `IP` | 集群与实例标识 |
| `Sys.now()` / `random()` / `uuid()` / `percent(p1, p2[, digits])` | 时间 / 随机（随机同样破坏可复现性） |

> ⚠️ `Sys.console` / `Sys.out` / `Sys.err` / `Sys.property` 是嵌套类，**不在标签注册表里**，表达式里调不了。

**`Guard.`（参数断言）**：`notNull` / `notEmpty` / `mustTrue` / `checkArgument` / `positive` / `inRange` / `mustEqual` / `hasLength` 等。**校验失败直接抛异常 → 整条策略 500**。meta-dsl 的哲学是「判空 + 哨兵兜底」而不是「快速失败」，所以**基本不该在 query expression 里用 `Guard.`**。

**脚本入口 `Java.` / `Groovy.` / `Javascript.` / `Python.` / `Fast.`**：统一方法族 `evalBool` / `evalInt` / `evalLong` / `evalDouble` / `evalString` / `evalObject`（首参为脚本名，后接变长参数）。现网 meta-dsl 0 处，ranking 配置里有 `Groovy.evalDouble`——能调，只是得先在脚本仓库里有那个脚本。注意 `Groovy.` 没有 `eval`/`test`；`Lua` 类未注册、不可用。

### 4.8 `NumberUtils.` ⭐ null-safe 数值判定（业务侧工具类）

> `com.zhaopin.search.expression.udf.NumberUtils`。**全类就 4 个方法，下表就是全集。**

它专治本文反复强调的那件事——expression 必须自己判空。`(x != null ? x > 0 : false)` 直接换成一个调用：

| 方法 | 说明 |
|---|---|
| `isPositive(v)` ⭐(192) | `v > 0`；内部就是 `isGreaterThan(v, 0)`。现网 96 个负反馈预定义的 `when.condition` 全是它 |
| `isGreaterThan(v, min)` | `v > min`，下界不含（现网 0 处，做阈值开关就该用它） |
| `isLessThan(v, max)` | `v < max`，上界不含（现网 0 处） |
| `isNumber(v)` | v 能不能解析成数值（现网 0 处） |

四个方法首参都是 `Object`：`Number` 取 `doubleValue()`，`String` 先 `trim()` 再 `parseDouble`（空串 / 解析失败算 false），`null` 或其它类型算 false，**全程不抛异常**。所以它比 `Integer.valueOf(s) > 0` 安全，也比手写三元短。

```text
# 现网写法（C_RECOMMEND 负反馈开关，今日或 30 天内有负反馈就开过滤）
NumberUtils.isPositive($qu.userFeature.userCRecommendNegativeFeedbackJdOnSiteToday)||NumberUtils.isPositive($qu.userFeature.userCRecommendNegativeFeedbackJdOnSite30d.count)

# 阈值 / 上界（自拟示例，第二参是 double，直接写整数字面量即可）
NumberUtils.isGreaterThan($qu.userFeature.xxx30d.count, 3)
NumberUtils.isLessThan($qu.job.maxSalary, 8000)
```

> ⚠️ **只兜末端值**：`$qu.a.b` 里 `a` 为 null 时照旧得自己先判，`NumberUtils` 接不到手。

---

## 五、典型范式（均来自现网策略）

```text
# enabled / condition：判断某入参/开关是否存在（最常见）
$dynamic.rule.filter.filterAge.options.filterAge!=null
CollectionUtils.isNotEmpty($request.educations)
$qu.resumeFilter!=null && CollectionUtils.isNotEmpty($qu.resumeFilter.residences)

# 取值兜底：null 时给一个不可能命中的哨兵值，避免空查询
($qu.job!=null&&$qu.job.maxSalary!=null)?$qu.job.maxSalary:99999999
(null!=$qu.resumeFilter&&null!=$qu.resumeFilter.gender)?StringUtils.toString($qu.resumeFilter.gender,"999999"):'999999'
$qu.org!=null&&$qu.org.orgKgLink!=null&&$qu.org.orgKgLink.kgId!=null ? $qu.org.orgKgLink.kgId : '999999'

# 列表拼成多值喂给 match
CollectionUtils.joinToString($request.majors,"*")
CollectionUtils.isNotEmpty($qu.resumeFilter.majors)?CollectionUtils.joinToString($qu.resumeFilter.majors,"999999"):'999999'

# 投影 + 选择：从对象列表筛元素再抽字段
CollectionUtils.joinToString($qu.jobTypeToMajor.majors.{?(score == 2.0)}.{name},"999999")

# 局部变量 + 多步处理
(#titleTypeList=CollectionUtils.listOf(...), CollectionUtils.joinToString(#titleTypeList,"999999"))

# 取其他节点结果数（output 节点 foundCountExpression）
($node.containsKey(1)?Cast.toLong($node[1].foundCount):0L)
```

### 还没用起来、但应该用的几个写法

> 以下组合均为**✅ 已验证标签**（`CollectionUtils`/`StringUtils`/`DateUtils`）里现网还少用的方法，能直接替掉一堆手写三元。

```text
# 用户输入 / 外部文本拼进 match 前先转义，防掉 `:` `(` `"` `^` 打死查询
StringUtils.escapeSolrString(StringUtils.toString($request.keyword,''))
# 关键词归一化：全角转半角 + 去空白
StringUtils.clearBlank(StringUtils.toDBC(StringUtils.toString($request.keyword,'')))

# 安全取第一个元素（替代 list.get(0)，空列表/越界不会 500）
CollectionUtils.getElementByIndex($qu.jobTypeToMajor.majors,0)

# 多层嵌套取值，任一层缺失返回 null，不用写三元链
CollectionUtils.getParamValue($qu,'org','orgKgLink','kgId')

# 要指定分隔符就写三参（二参的那个参数是空集合兜底值！）
CollectionUtils.joinToString($qu.keywordVector.vectors,',','999999')

# 多路合并成一个 list 再拼成空格分隔串：变参 merge 自带去重保序，每路先三元兜底成 listOf()
# （下面为可读性换了行，实际写进 DSL 要汇成一行）
CollectionUtils.joinToString(CollectionUtils.merge(
  $request.desiredWorkRegionId==null?CollectionUtils.listOf():CollectionUtils.listOf($request.desiredWorkRegionId),
  $request.desiredOtherWorkRegionIds==null?CollectionUtils.listOf():$request.desiredOtherWorkRegionIds,
  ($qu.userFeature==null||$qu.userFeature.userDeliverJdCityDistribution14d==null)?CollectionUtils.listOf():$qu.userFeature.userDeliverJdCityDistribution14d.{cityId}
),'999999')

# 批量加前后缀再拼串（给每个词包上双引号做短语精确匹配；写进 JSON 时双引号还要再转义为 \\"）
CollectionUtils.joinToString(CollectionUtils.pad($request.majors,'"','"'),' ','999999')

# 按 score 字段取 TopN 词再拼串（替代投影+手写排序）
CollectionUtils.joinMapFieldValuesDescByScoreField($qu.intentJobTitle.words,'word','score',' ')

# 拆 `1_xxx` 这类复合 id，每项取第 1 段
CollectionUtils.joinToString(CollectionUtils.splitItem($qu.dynamic.recallKeys,'_',1),'999999')

# 时间过滤：格式化 + 偏移一步到位（近 90 天的下界）
DateUtils.format(DateUtils.timeNow(),'yyyy-MM-dd',0,0,-90)
# 分区/分片字段名（当前年月）
DateUtils.getYearMonth()
# 按时段生效的开关（写在 enabled 里，早 9 到晚 6 才走这路）
DateUtils.isBetweenHour(9,18)

# 中文逐字拆分（做 ngram / 前缀匹配）
CollectionUtils.joinToString(StringUtils.splitToCharacters($request.keyword),' ','999999')

# 类型不确定时的泛化判空（String/数组/Collection/Map 通吃）
StringUtils.isNotNullOrEmpty($dynamic.context.rerankIndustries)

# 只在预发/测试环境生效的灰度开关（⚠️ `Sys.` 在编译期求值，取的是编译机器的环境，用前 debug 验一条）
Sys.IS_PRE_RUNTIME
```

---

## 六、⚠️ 避坑（重点：提前编译 + 必须判空）

**核心机制：整个 meta-dsl 里所有 query 的 expression 是在 `generateDsl` 阶段提前编译、统一求值的，不是"用到才算"。** 这导致两个必须注意的点：

1. **`when` 的 condition 为 false，其 query 下的 expression 仍会被求值。**
   OGNL 表达式不是惰性的——即使 `when.condition` 算出 `false`（这一路不生效），平台**仍会编译并求值 `when.query` 里用到的所有 expression**。所以 query 里的 expression **不能假设 condition 成立**：
   - ❌ 错：condition 是 `$qu.org!=null`，then 的 query 里直接写 `$qu.org.orgId`。当 `$qu.org` 为 null 时 condition=false，但 `$qu.org.orgId` 仍被求值 → **NPE 报错，整条策略 500**。
   - ✅ 对：query 里的 expression **自己也要判空/给兜底**：`$qu.org!=null?$qu.org.orgId:'999999'`。

2. **任何属性导航都要防 NPE**——链路中间可能为 null。
   `$qu.job.maxSalary` 若 `$qu.job` 为 null 会直接报错。务必：
   - 三元逐级判空：`($qu.job!=null&&$qu.job.maxSalary!=null)?$qu.job.maxSalary:默认值`
   - 或用 `StringUtils.toString(x, "999999")` / `Cast.toXxx(x, 默认)` / `NumberUtils.isPositive(x)` 这类**自带兜底**的函数。

> 一句话铁律：**写 query 的 expression 时，不要依赖外层 condition/enabled 帮你拦住空值——每个 expression 都按"可能被求值、入参可能为空"来写，逐级判空 + 给哨兵兜底值（常用 `'999999'` / `99999999`）。**

3. **标签替换是纯文本、不认词边界**。
   解析期把 `CollectionUtils.` 这类前缀直接文本替换成 `@全限定类名@`，**字符串字面量也不例外**。所以常量里尽量避开 `T.`、`F.`、`Sys.`、`Math.` 这类短标签形态的子串（尤其 `T.` / `F.` 只有两个字符，极容易误伤）。

4. **几个高频误用**：
   - `CollectionUtils.joinToString(coll, "x")` 的第二参是**空集合兜底值**，不是分隔符；要分隔符写三参。
   - `Integer.valueOf(s)` / `DateUtils.parse(s)`（无默认值重载）**解析失败抛异常**，脏数据一律换成 `Cast.toInteger(s, 默认)` / `DateUtils.parse(s, fmt, tz, 默认)`。
   - `list.get(i)` 越界直接 500，换 `CollectionUtils.getElementByIndex(list, i)`。
   - `Guard.*` 校验失败抛异常 → 整条策略 500，query expression 里不要用。
   - 需要传 lambda / `Predicate` / `Comparator` / `Supplier` 的重载（`moveToFront`、`partition(List,Predicate)`、`Sys.safeRun` …）OGNL 里写不出来，不要尝试。
   - `StringUtils.getRandomString` / `Sys.random()` / `uuid()` 每次求值结果不同，会让召回**不可复现**，排查问题时很痛苦。

5. 其它：
   - 字符串字面量用**单引号** `'999999'`，不是双引号。
   - 哨兵值约定：字符串类常用 `'999999'`、数值类常用 `99999999`/`0`——用一个业务上不可能命中的值，让"无输入"时该路召回查不到东西而不是报错或全量命中；想让"无输入 = 不限制"时兜底值给 `'*'`。
   - 把用户输入 / 外部文本拼进 `match` 之前，先过 `StringUtils.escapeSolrString(...)`。
   - 生成前：业务字段经 `vbstrat fields` 查证；`$qu.*`/`$request.*` 入参经 `vbstrat params` 解析确认类型；拿不准就照同 businessType 现网策略的写法。

> 来源：vbstrat 现有策略（B_RECOMMEND/B_OPERATION_OFFLINE 等）里 query expression 的真实提炼（2200 条去重）+ OGNL 标准语法 + client-ognl 标签注册表与各工具类方法清单。标注“现网 0 处”的部分仅根据引擎注册情况与源码签名推得，**能用，但没现成写法可抄**，首次使用先 `vbstrat debug` 验一条。
