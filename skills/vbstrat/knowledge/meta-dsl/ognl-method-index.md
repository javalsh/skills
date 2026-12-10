# OGNL 可调方法全量索引（源码抽取）

> 本文件是 [query-expression-ognl.md](./query-expression-ognl.md) 的**完整方法索引**。
> 那份讲「怎么写、坑在哪」，这份只回答「**到底有哪些方法可调、签名是什么、有没有现成参照**」。

## 怎么读这份索引

**每个类一张表，收录该类全部 `public static` 方法，不按用量分组。**

「现网用量」和「现网写法示例」两列是**参照信息，不是准入门槛**：

- 用量为 `—` 只表示本地已下载的策略里没人这么写过，**不代表这个方法不能用、不该用**。
- 挑方法的依据只有两条：**语义是否匹配你的需求** + **签名 OGNL 能否写出来**。
- 有示例的照抄最省事；没示例的自己判断语义，拿不准就 `vbstrat debug` 跑一条看编译结果。

> 举个真实例子：`CollectionUtils.merge(List<T>...)` 变参重载现网 0 用例，但它是唯一
> 一步完成「多路合并 + 去重 + 保序」的方法。需要去重时它就是正确选择，跟有没有人用过无关。

**唯一的硬约束**是签名层面写不出来，这类在「说明」列里显式标注：

| 标注 | 含义 |
|---|---|
| 🚫 全部重载都要传函数式接口 / Class | OGNL 没有 lambda 语法、也没法 new 匿名类，`Predicate` / `Comparator` / `Supplier` / `Class` 这类参数填不进去，只能 Java 侧用 |
| ⚠️ 返回 void | 求值结果恒为 null，在 query 里无意义 |
| 部分重载要传函数式接口 | 有能写的重载也有写不出来的，挑参数全是普通类型的那个 |

变参 `T...` **不属于硬约束**：内联 OGNL（`library/client-ognl`）的 `OgnlRuntime` 按 `m.isVarArgs()` 匹配重载并拆参调用，且 `legacy wins over varargs`——同名定参重载优先，不会与变参版歧义；现网 `listOf(T...)` 的 1782 次调用即实证。变参实现内部常不判 null，入参自己兜底。

## 口径与生成方式

| 项 | 说明 |
|---|---|
| 签名来源 | 直接从 `java-s-loadbalancer` 源码抽取全部 `public static` 成员，**非文档转述** |
| 源码仓库 | 注册类（`CollectionUtils` 等）：`_search_new/java-s-loadbalancer`；`NumberUtils`：`_search_new/java-s-expression/expression-udf` |
| 用量 / 示例来源 | 本地已下载策略的 `strategy.json` + `predefined/*.json`（**排除 `zml_ranker*.json`**，那是排序配置不是 meta-dsl） |
| 扫描规模 | 8,337 个文件 / 48.6 MB（另跳过 137 个 `zml_ranker*.json`），命中 `标签.方法(` 调用 **50,692** 次 |
| 示例选取 | 同一方法的多条现网表达式里取**最短的一条**（可读性优先），过长则以调用点为中心开窗截断 |
| 说明列 | 只填现网已验证或语义已核实的；留空 = 仅抽出签名、语义未核实 |
| 规模 | **17** 个类 / **503** 个方法名 / **1570** 个重载；其中 **39** 个方法名有现网示例。另加一节 `NumberUtils`（业务侧工具类，源码已核实） |

---

## `CollectionUtils.` —— 集合工具

> 源码：`/loadbalancer-common/src/main/java/com/zhaopin/loadbalancer/common/util/CollectionUtils.java`
> **65 个方法名 / 127 个重载**，其中 13 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `limit(List<T>, Integer)` | **10** | `CollectionUtils.limit($request.workYearsList,100)` | 截断前 N 个 |
| `remove(T[], T)` | **980** | `…titleTypeList=CollectionUtils.listOf(CollectionUtils.remove(CollectionUtils.remove(CollectionUtils.merge(GetTitleNlpIntentWords.eval($qu.intentJobTitl…` | 从数组里删掉指定元素，返回新数组（**只有数组重载，没有 Collection / Map 版**） |
| `merge(Map<K,V>, Map<K,V>)` / `merge(Collection<T>, Collection<T>)` / `merge(Set<T>, Set<T>)` / `merge(List<T>, List<T>)` / `merge(T[], T[])` / `merge(T[], Collection<T>)` / `merge(boolean[], boolean[])` / `merge(char[], char[])` / `merge(byte[], byte[])` / `merge(short[], short[])` / `merge(int[], int[])` / `merge(long[], long[])` / `merge(float[], float[])` / `merge(double[], double[])` / `merge(List<T>...)` | **629** | `CollectionUtils.joinToString(CollectionUtils.distinct(CollectionUtils.merge(CollectionUtils.listOf(489),$request.workRegionIds)))` | 二元版**不去重**、单侧为 null 返回另一侧（两侧都 null 则返回 null）；变参版 `merge(a,b,c)` 用 `LinkedHashSet` 收集，**会去重且保序**。**要去重就直接用变参版**，它能省掉外层的 `distinct` 和一层 `merge` 嵌套（变参可调、二参调用仍命中定参版，见「怎么读这份索引」）。唯一差别是变参版 `addAll` 不判 null，把判空从可选变成强制：**每个入参都得三元兜底成 `listOf()`**（二元版漏兜不炸，变参版漏兜直接 NPE）。注意二参重载有 5 个（`Collection`/`List`/`Set`/`T[]`/`T[]+Collection`），入参可能为 null 时同样要先三元兜底成 `listOf()`，否则 OGNL 定位不到唯一重载会报歧义 |
| `concat(Collection<T>, Collection<T>)` / `concat(T[], T[]...)` | **19** | `CollectionUtils.joinToString(CollectionUtils.concat($qu.searchKeywordIntentExtendForC.mustWordCodes,$qu.searchKeywordIntentExtendForC.relatedM…` | 顺序连接，不去重 |
| `join(Collection<T>, Collection<T>)` / `join(Map<String,Object>)` | — |  |  |
| `mergeArrayAndCollection(T[], Collection<T>)` | — |  |  |
| `mergeCollectionAndArray(Collection<T>, T[])` | — |  |  |
| `putIfAbsent(Map<K,V>, Map<K,? super V>)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `copyOf(List<Map<String,Object>>)` / `copyOf(boolean[], int)` / `copyOf(char[], int)` / `copyOf(byte[], int)` / `copyOf(short[], int)` / `copyOf(int[], int)` / `copyOf(long[], int)` / `copyOf(float[], int)` / `copyOf(double[], int)` / `copyOf(T[], int)` | — |  | 浅拷贝 |
| `isIntegerArray(Object[])` | — |  |  |
| `toIntegerArray(Object[])` | — |  |  |
| `isEmpty(Object[])` / `isEmpty(Collection<?>)` / `isEmpty(Map<?,?>)` | **1627** | `CollectionUtils.isEmpty($request.regionIds)` | `Object[]` / `Collection` / `Map` 三种重载都有，`enabled` / `condition` 的主力写法 |
| `isNotEmpty(Object[])` / `isNotEmpty(Collection<?>)` / `isNotEmpty(Map<?,?>)` | **5200** | `CollectionUtils.isNotEmpty($request.majors)` | 同上，取反 |
| `containsAny(List<?>, Object[])` | **14** | `CollectionUtils.containsAny($qu.jobExtend.employmentTypes,CollectionUtils.listOf(4,5))` | 包含任意一个；第二参可写 OGNL List 字面量 `{1,2}` 或 `listOf(...)` |
| `contains(Collection<?>, Object)` | **39** | `CollectionUtils.contains($dynamic.context.jobNatures,1L)` | 包含单值 |
| `toMap(Collection<String>, Object[])` / `toMap(String[], Object[])` / `toMap(Entry<K,V>[])` | — |  | 名值数组配对成 Map |
| `listOf()` / `listOf(T...)` | **1782** | `$dynamic.context.u2iVector==null?CollectionUtils.listOf():$dynamic.context.u2iVector` | 构造 List。**返回的是不可变 List**（无参走 `Collections.emptyList()`，变参走 `unmodifiableList`），别指望往里加元素 |
| `setOf()` / `setOf(T...)` | — |  | 构造 Set（去重语义），同样不可变 |
| `mapEntry(K, V)` | — |  | 造单个键值对 |
| `mapOf()` / `mapOf(K, V)` / `mapOf(K, V, K, V)` / `mapOf(K, V, K, V, K, V)` / `mapOf(K, V, K, V, K, V, K, V)` / `mapOf(K, V, K, V, K, V, K, V, K, V)` / `mapOf(K, V, K, V, K, V, K, V, K, V, K, V)` / `mapOf(K, V, K, V, K, V, K, V, K, V, K, V, K, V)` | — |  | 最多 7 对键值直接建 Map |
| `allEqual(T[])` | — |  | 元素是否全相等 |
| `joinToString(Collection<T>)` / `joinToString(Collection<T>, String)` / `joinToString(Collection<T>, String, String)` | **8110** | `CollectionUtils.joinToString($request.majors,"*")` | 拼成串喂给 `match`。**默认分隔符就是空格**，一参 / 二参重载都转发 `" "`；二参的第二参是「空集合兜底值」不是分隔符，只有换分隔符才需要写三参 `(coll, 分隔符, 兜底值)` |
| `distinct(Collection<T>)` | **69** | `CollectionUtils.joinToString(CollectionUtils.distinct(GetJsonPathValue.eval($qu.resume, "$.purposes[*].industryIds")),"-")` | 去重，保持顺序 |
| `getFirstNotNullValue(Collection<T>)` | — |  | 取首个非 null 元素，多来源兜底顺手 |
| `replace(Collection<String>, String, String)` | — |  |  |
| `replaceIgnoreEmptyValue(Collection<String>, String, String)` | — |  |  |
| `quickSort(int[], int, int)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `bubbleSort(int[])` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `chunk(Map<k,v>, int)` / `chunk(List<T>, int)` | — |  | 按大小切块 |
| `partition(List<T>, int)` / `partition(List<T>, Predicate<T>)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个。`partition(list, n)` 按大小分组，**这个重载能写**；`partition(list, Predicate)` 写不出来，按条件过滤改用 SpEL 选择 `.{? ...}` |
| `emptyMap()` / `emptyMap(int)` / `emptyMap(boolean)` / `emptyMap(boolean, int)` | — |  | **可写的**空 Map，区别于 `Collections.emptyMap()`（不可写） |
| `getParamValue(Map<String,Object>, String)` / `getParamValue(Map<String,Object>, String, String)` / `getParamValue(Map<String,Object>, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String, String, String, String)` | — |  |  |
| `isAllNullValue(Map<String,Object>)` / `isAllNullValue(Collection<Object>)` | — |  | 是否全为空值 |
| `asc(Map<K,V>)` | — |  |  |
| `desc(Map<K,V>)` | — |  |  |
| `sort(Map<K,V>, boolean)` | — |  | 按 key 排序 Map，`boolean` 控升降序（**没有 List 重载**，排集合得靠 `sort` 节点或 `rerank`） |
| `pad(Collection<String>, String, String)` | — |  | 给集合里**每个元素加前后缀** `prefix + s + suffix`，顺手过滤空串 |
| `padLeft(Collection<String>, int, char)` | — |  | 给每个元素左侧补齐到指定长度（常用于补零对齐 ID） |
| `splitItem(Collection<String>, String, int)` | — |  | 每个元素按分隔符切开后取第 `index` 段（切不出来则原值返回） |
| `newIntList(int)` | — |  | 生成 `0..maxValue` 整数列表 |
| `newHashMapWithExpectedSize(int, float)` / `newHashMapWithExpectedSize(int)` | — |  |  |
| `newConcurrentHashMapWithExpectedSize(int, float)` / `newConcurrentHashMapWithExpectedSize(int)` | — |  |  |
| `size(Collection)` | **186** | `CollectionUtils.size($qu.cAiAssistantFlatDimTags.remainTags.tagUserPoi.distanceValues) > 1` | null 安全取长度 |
| `expectedMapCapacity(int)` / `expectedMapCapacity(int, float)` | — |  |  |
| `getElementByIndex(List, int)` | — |  | **越界返回 null 不抛异常** —— 取第 i 个元素一律用它，别写 `list.get(i)`（越界直接 500） |
| `getMapFieldValues(List<?>, String)` | — |  |  |
| `joinMapFieldValues(List<?>, String, String)` | — |  |  |
| `getMapFieldValuesDescByScoreField(List<?>, String, String)` | — |  |  |
| `joinMapFieldValuesDescByScoreField(List<?>, String, String, String)` | — |  |  |
| `getMapFieldValuesAscByScoreField(List<?>, String, String)` | — |  |  |
| `joinMapFieldValuesAscByScoreField(List<?>, String, String, String)` | — |  |  |
| `sortByScoreField(List<?>, String, boolean)` | — |  | 按对象里某个分值字段排序 |
| `getScore(Object, String)` | — |  | 取对象的分值字段 |
| `flatten(Collection<Collection<T>>)` | **94** | `(null!=$qu.resume&&null!=$qu.resume.purposes)?CollectionUtils.flatten($qu.resume.purposes.{industryIds}):null` | 拉平嵌套集合，常配 SpEL 投影用 |
| `jaccardSimilarity(Set<T>, Set<T>)` | — |  | Jaccard 相似度 |
| `getNestedMapValue(Map<String,Object>, String)` / `getNestedMapValue(Map<String,Object>, String...)` | — |  | 按路径取嵌套 Map 值（路径串或路径段两种重载） |
| `moveToFront(List<T>, Predicate<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `moveToFrontWithSort(List<T>, Predicate<T>, Comparator<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `moveToFrontInPlace(List<T>, Predicate<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `moveToBack(List<T>, Predicate<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `moveToBackWithSort(List<T>, Predicate<T>, Comparator<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `moveToBackInPlace(List<T>, Predicate<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `extractKeys(Map<K,V>, Collection<K>)` / `extractKeys(Map<K,V>, K...)` | — |  | 抽取 Map 的键集合 |
| `extractKeysByString(Map<String,V>, String)` | — |  |  |
| `joinToList(String...)` | — |  | 变长字符串 → List |

**公开常量（1 个）**：`MAX_POWER_OF_TWO`

---

## `StringUtils.` —— 字符串工具

> 源码：`/loadbalancer-common/src/main/java/com/zhaopin/loadbalancer/common/util/StringUtils.java`
> **102 个方法名 / 141 个重载**，其中 9 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `format(String, Object...)` | — |  | 按模板格式化 |
| `sigmoid(double)` | — |  |  |
| `isClassName(String)` | — |  |  |
| `isNumber(String)` / `isNumber(char[])` / `isNumber(byte[])` | — |  |  |
| `isEquals(String, String)` | **13** | `StringUtils.isEquals("WX",GetParamValue.eval($request,"source","null"))` | 安全比较（两边可为 null） |
| `isNamed(String)` | — |  |  |
| `isTyped(String)` | — |  |  |
| `isFunction(String)` | — |  |  |
| `isNoneEmpty(String...)` | — |  |  |
| `isAnyEmpty(String...)` | — |  |  |
| `isEmpty(String)` | **339** | `StringUtils.isEmpty($request.expectedSalary)` | 判空 |
| `isNotEmpty(String)` | **2761** | `StringUtils.isNotEmpty($request.userId)` | 判非空 |
| `isBlank(CharSequence)` | **47** | `!StringUtils.isBlank(GetJsonPathValue.eval($request,"keyword.jobTitle"))` | 判空白 |
| `isNotBlank(CharSequence)` | **128** | `StringUtils.isNotBlank($request.keyword)` | 判非空白（纯空格也算空） |
| `toString(Object, String)` / `toString(Object)` / `toString(byte[])` / `toString(char[])` | **4782** | `StringUtils.toString('4 5','999999')` | null 安全转串，可带默认值 |
| `escape(String)` | — |  |  |
| `escapeJson(Object)` | — |  |  |
| `unescape(String)` | — |  |  |
| `escapeXml(String)` | — |  | XML 转义 |
| `unescapeXml(String)` | — |  | XML 反转义 |
| `clearBlank(String)` | — |  | 清除空白字符 |
| `compressBlank(String)` | — |  |  |
| `trimBlankLine(String, boolean, boolean)` / `trimBlankLine(String)` | — |  | 去空行 |
| `trimLeftBlankLine(String)` | — |  |  |
| `trimRightBlankLine(String)` | — |  |  |
| `clearBlankLine(String)` | — |  |  |
| `toBytes(String, String)` | — |  | 转字节数组 |
| `endsWith(String, Collection<String>)` | — |  | 后缀判定 |
| `isInCollection(String, Collection<String>)` | — |  | 判断串是否在集合里 |
| `escapeSolrString(String)` | — |  | **转义 Solr 特殊字符** —— 用户输入拼进 query 前必须过一遍，否则语法错误或注入 |
| `removeSpecialChar(String)` | — |  | 去特殊字符 |
| `escapeHtml(String)` | — |  | HTML 转义 |
| `unescapeHtml(String)` | — |  |  |
| `split(String, String, boolean)` / `split(String, String)` / `split(String)` / `split(String, char)` / `split(String, String, int)` | — |  | 切分，多种重载 |
| `isNullOrEmpty(Object)` | — |  |  |
| `isNotNullOrEmpty(Object)` | **15** | `StringUtils.isNotNullOrEmpty(GetJsonPathValue.eval($qu,"resume.maxEducation"))` | 判非 null 且非空 |
| `isNullOrWhiteSpace(Object)` | — |  |  |
| `isNotNullOrWhiteSpace(Object)` | — |  |  |
| `join(Collection<String>, String, String, String)` / `join(Collection<String>, String)` / `join(Collection<String>)` / `join(String, Object...)` / `join(Object, String)` | — |  | 拼接（`joinToString` 底层就是它） |
| `subString(String, int, int)` | **2** | `…es[0].endTime).after(DateUtils.parse(StringUtils.subString(DateUtils.getYearMonth(),1,4) + '0301','yyyyMMdd')):false):false` | 安全截取，越界不抛 |
| `padLeft(String, int, char)` | — |  | 左补齐（常用于补零对齐 ID） |
| `padRight(String, int, char)` | — |  | 右补齐 |
| `urlEncode(String)` | — |  | URL 编码 |
| `urlDecode(String)` | — |  | URL 解码 |
| `uuid()` | — |  | 生成 UUID —— **每次求值都变，会让召回不可复现** |
| `removeHtml(String)` | — |  | 去 HTML 标签 |
| `getChinese(String)` | — |  | 只保留中文 |
| `removeNumber(String)` | — |  |  |
| `toDBC(String)` | — |  | 全角转半角 |
| `isChinese(char)` | — |  | 是否纯中文 |
| `isContainsChinese(String)` | — |  | 是否含中文 |
| `isPunctuation(char)` | — |  |  |
| `removeTrailingPunctuation(String)` | — |  | 去尾部标点 |
| `isMessy(String)` | — |  | 是否乱码 |
| `length(CharSequence)` | — |  |  |
| `repeat(String, int)` / `repeat(String, String, int)` / `repeat(char, int)` | — |  | 重复 N 次 |
| `removeEnd(String, String)` | — |  |  |
| `stripStart(String, String)` | — |  |  |
| `stripEnd(String, String)` | — |  |  |
| `strip(String)` / `strip(String, String)` | — |  |  |
| `stripToNull(String)` | — |  |  |
| `stripToEmpty(String)` | — |  |  |
| `stripAll(String...)` / `stripAll(String[], String)` | — |  |  |
| `toPair(String, String)` / `toPair(String, String, boolean)` | — |  |  |
| `getQueryValue(String, String)` | — |  |  |
| `parseQuery(String)` | — |  | 解析 query string 成 Map |
| `toQuery(Map<String,Object>)` | — |  |  |
| `getPercent(long, long, int)` / `getPercent(long, long)` | — |  | 算百分比 |
| `toUnicode(String)` | — |  |  |
| `fromUnicode(String)` | — |  |  |
| `reverse(String)` | — |  |  |
| `toTitleCase(String)` | — |  |  |
| `startsWith(String, String)` | — |  | 前缀判定 |
| `substringAfter(String, String)` | — |  |  |
| `replaceVar(String, Map<String,Object>)` / `replaceVar(String, String, Map<String,Object>)` | — |  | 模板变量替换 `${...}` |
| `chineseEncode(String)` | — |  |  |
| `chineseDecode(String)` | — |  |  |
| `indexOf(String[], String)` / `indexOf(Collection<String>, String)` | — |  | 查下标 |
| `replace(String, String, String)` / `replace(String, String, String, int)` / `replace(String, Map<String,Object>)` / `replace(String, Map<String,Object>, String)` / `replace(String, Pattern, Map<String,Object>, String)` | — |  | 替换 |
| `splitByCharacterTypeCamelCase(String)` | — |  |  |
| `splitByWholeSeparator(String, String)` / `splitByWholeSeparator(String, String, int)` | — |  |  |
| `splitByWholeSeparatorPreserveAllTokens(String, String)` / `splitByWholeSeparatorPreserveAllTokens(String, String, int)` | — |  |  |
| `splitPreserveAllTokens(String)` / `splitPreserveAllTokens(String, char)` / `splitPreserveAllTokens(String, String)` / `splitPreserveAllTokens(String, String, int)` | — |  |  |
| `replaceAll(String, String, String)` | — |  |  |
| `splitFirst(String, String)` | — |  |  |
| `splitToList(String, int)` / `splitToList(String, String)` | — |  | 切分成 List，直接喂 `containsAny` / `merge` |
| `toIntValues(String)` / `toIntValues(String, String)` | — |  | 批量转 int 数组 |
| `toFloatValues(String)` / `toFloatValues(String, String)` | — |  |  |
| `toDoubleValues(String)` / `toDoubleValues(String, String)` | — |  |  |
| `defaultIfEmpty(String, String)` | **6** | `StringUtils.defaultIfEmpty($request.groupField,"SOU_COMPANY_ID")` | 空则取默认值 —— 比三元表达式短 |
| `splitToCharacters(String)` | — |  |  |
| `splitAndJoinCharacters(String)` / `splitAndJoinCharacters(String, String)` | — |  |  |
| `generateRandomId(int)` / `generateRandomId(int, long)` | — |  |  |
| `generateUuidBasedId(int)` | — |  |  |
| `generateEndpointId()` / `generateEndpointId(long)` | — |  |  |
| `truncate(String, int)` | — |  | 截断到指定长度 |
| `removeHtmlTags(String)` | — |  |  |
| `getRandomString(String[])` | — |  | 随机串 —— **同上，别在 query 里用** |
| `getRandomFromString(String, String)` | — |  |  |
| `isValidJavaVariableName(String)` | — |  |  |
| `isJavaVariableNamePatternMatchOnly(String)` | — |  |  |
| `getSafeMessage(String)` / `getSafeMessage(String, int)` | — |  |  |

**公开常量（29 个）**：`BR`、`EMPTY`、`EMPTY_JSON`、`EMPTY_JSON_ARRAY`、`SPACE`、`CONTEXT_SEP`、`ALL`、`DEFAULT`、`NONE`、`TRUE`、`FALSE`、`NULL`、`EMPTY_STRING_ARRAY`、`INDEX_NOT_FOUND`、`PAD_LIMIT`、`NUMBER_PATTERN`、`SYMBOL_PATTERN`、`CLASS_NAME_PATTERN`、`NAMED_PATTERN`、`TYPED_PATTERN`、`FUNCTION_PATTERN`、`CHINESE_PATTERN`、`SCRIPT_PATTERN`、`STYLE_PATTERN`、`HTML_PATTERN`、`SPECIALCHAR_PATTERN`、`VALID_VARIABLE_NAME_PATTERN`、`KVP_PATTERN`、`TEMPLATE_PATTERN`

---

## `DateUtils.` —— 日期时间工具

> 源码：`/loadbalancer-common/src/main/java/com/zhaopin/loadbalancer/common/util/DateUtils.java`
> **36 个方法名 / 66 个重载**，其中 10 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `getDateFormat(String, TimeZone)` | — |  | 取格式器（**返回对象，表达式里一般不直接用**） |
| `format(Date)` / `format(Date, String)` / `format(Date, String, TimeZone)` / `format(Object)` / `format(Object, String)` / `format(Object, String, int)` / `format(Object, String, int, int)` / `format(Object, String, int, int, int)` / `format(Object, String, int, int, int, int)` / `format(Object, String, int, int, int, int, int)` / `format(Object, String, TimeZone, int, int, int, int, int)` | **52** | `DateUtils.format(DateUtils.parse(DateUtils.timeNow()), "yyMMdd")` | 格式化 |
| `parse(String)` / `parse(String, String)` / `parse(String, String, TimeZone)` / `parse(String, String, TimeZone, Date)` | **156** | `DateUtils.format(DateUtils.parse(DateUtils.timeNow()), "yyMMdd")` | 解析字符串 → 时间。**无默认值的重载解析失败抛异常**，脏数据用带默认值的重载 |
| `timeNow()` / `timeNow(String)` | **154** | `DateUtils.format(DateUtils.parse(DateUtils.timeNow()), "yyMMdd")` | 当前时间串 |
| `timeNowMillis()` | — |  | 当前时间戳（毫秒） |
| `plus(Date, int, int, int, int, int)` | **12** | `DateUtils.format(DateUtils.plus(new java.util.Date(),0,0,0,1,0),"yyyy-MM-dd'T'HH:00:00'Z'",@java.util.TimeZone@getTimeZone("UTC"))` | 通用偏移 |
| `plusYears(Date, int)` | — |  |  |
| `plusMonths(Date, int)` | — |  |  |
| `plusDays(Date, int)` | **72** | `DateUtils.format(DateUtils.plusDays(DateUtils.parse(DateUtils.timeNow()),-($request.publishDays)+1), "yyMMdd")` | 天偏移（负数往前） |
| `plusHours(Date, int)` | **8** | `DateUtils.format(DateUtils.plusHours(DateUtils.plusDays(DateUtils.parse(DateUtils.timeNow()),-1),8),"yyyy-MM-dd'T'HH:mm:ss.SSS'Z'")` | 小时偏移 |
| `plusMinutes(Date, int)` | — |  |  |
| `toTimestamp(Date)` / `toTimestamp(String)` / `toTimestamp(String, String)` / `toTimestamp(String, String, TimeZone)` / `toTimestamp(String, String, TimeZone, Date)` | — |  | 转时间戳 |
| `toTs(Date)` / `toTs(String)` / `toTs(String, String)` / `toTs(String, String, TimeZone)` / `toTs(String, String, TimeZone, Date)` | — |  |  |
| `reFormat(String, String)` / `reFormat(String, String, String)` / `reFormat(String, String, String, TimeZone)` / `reFormat(String, String, String, TimeZone, Date)` | — |  | 换格式（一步完成 parse + format） |
| `toEpochMilliWithUtcTime(String)` | — |  |  |
| `toEpochMilliWithUtcTimeFromNow(String)` | — |  |  |
| `fromTimestamp(long)` / `fromTimestamp(String)` | **2** | `…ducationExperiences[0].endTime!=null?DateUtils.fromTimestamp($qu.resume.educationExperiences[0].endTime).after(DateUtils.parse(StringUtils.subString(D…` | 时间戳 → 时间 |
| `formatFromTimestamp(long)` / `formatFromTimestamp(String, String)` / `formatFromTimestamp(long, String)` | — |  | 时间戳 → 直接格式化成串 |
| `getYearMonth()` / `getYearMonth(int)` | **271** | `DateUtils.getYearMonth()` | 取年月（现网最高频，常用于分区字段） |
| `getYearMonthIntValue()` | — |  |  |
| `toUtc(String)` / `toUtc(String, String)` | **104** | `DateUtils.toUtc( String.valueOf(DateUtils.parse(DateUtils.timeNow()).getTime()), "yyMMdd")` | 转 UTC |
| `isFormatMatch(String, String)` | — |  | 判断串是否符合某格式 |
| `getDuration(String, String, String)` | — |  |  |
| `getDurationWithNow(String, String)` | **6** | `$request.workYears!= null && DateUtils.getDurationWithNow($request.workYears.max,"yyyyMM").getSeconds() <0` | 与当前时间的间隔 |
| `getYear()` | — |  |  |
| `getYearIntValue()` | — |  | 取年（int） |
| `getMonth()` | — |  |  |
| `getMonthIntValue()` | — |  | 取月（int） |
| `getDay()` | — |  |  |
| `getDayIntValue()` | — |  | 取日（int） |
| `getHour()` | — |  |  |
| `getHourIntValue()` | — |  | 取小时（int） |
| `isBetweenYear(int, int)` | — |  |  |
| `isBetweenMonth(int, int)` | — |  |  |
| `isBetweenDay(int, int)` | — |  | 判定日期区间 |
| `isBetweenHour(int, int)` | — |  | 判定是否落在小时区间 —— 做时段策略用 |

**公开常量（3 个）**：`DEFAULT_FORMAT`、`DEFAULT_FORMAT_MILLIS`、`DEFAULT_UTC_FORMAT_MILLIS`

---

## `Cast.` / `Convert.` —— 类型转换（带默认值，两个标签同一个类）

> 源码：`/library/client-ognl/src/main/java/com/zhaopin/client/ognl/udf/Converter.java`
> **30 个方法名 / 49 个重载**，其中 3 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `toString(Object)` / `toString(Object, String)` | — |  | 转串 |
| `toStrings(Object...)` | — |  |  |
| `toNumber(Object)` / `toNumber(Object, Number)` | — |  |  |
| `toNumbers(Object...)` | — |  |  |
| `toBoolean(Object)` / `toBoolean(Object, Boolean)` | **152** | `Cast.toBoolean($request.unified,false)` | 转 Boolean 包装类型 |
| `toBooleanValue(Object)` / `toBooleanValue(Object, boolean)` | **66** | `Cast.toBooleanValue(GetJsonPathValue.eval($qu,"org.humanResourceCompany",false))` | 转 boolean 原始类型 |
| `toBooleans(Object...)` | — |  |  |
| `toByte(Object)` / `toByte(Object, Byte)` | — |  |  |
| `toByteValue(Object)` / `toByteValue(Object, byte)` | — |  |  |
| `toBytes(Object...)` | — |  |  |
| `toShort(Object)` / `toShort(Object, Short)` | — |  |  |
| `toShortValue(Object)` / `toShortValue(Object, short)` | — |  |  |
| `toShorts(Object...)` | — |  |  |
| `toInteger(Object)` / `toInteger(Object, Integer)` | — |  | 转 Integer，**带默认值，解析失败不抛异常**（对比 `Integer.valueOf` 会抛） |
| `toIntValue(Object)` / `toIntValue(Object, int)` | — |  | 转 int 原始类型 |
| `toIntegers(Object...)` | — |  | 批量转 Integer 数组 |
| `toLong(Object)` / `toLong(Object, Long)` | **504** | `$node.containsKey(5)?Cast.toLong($node[5].foundCount):0L` | 转 Long，可带默认值（现网最高频） |
| `toLongValue(Object)` / `toLongValue(Object, long)` | — |  |  |
| `toLongs(Object...)` | — |  | 批量转 Long 数组 |
| `toFloat(Object)` / `toFloat(Object, Float)` | — |  |  |
| `toFloatValue(Object)` / `toFloatValue(Object, float)` | — |  |  |
| `toFloats(Object...)` | — |  |  |
| `toDouble(Object)` / `toDouble(Object, Double)` | — |  | 转 Double |
| `toDoubleValue(Object)` / `toDoubleValue(Object, double)` | — |  | 转 double |
| `toDoubles(Object...)` | — |  |  |
| `toBigInteger(Object)` / `toBigInteger(Object, BigInteger)` | — |  |  |
| `toBigIntegers(Object...)` | — |  |  |
| `toBigDecimal(Object)` / `toBigDecimal(Object, BigDecimal)` | — |  |  |
| `toBigDecimals(Object...)` | — |  |  |
| `cast(Object, Class<R>)` / `cast(Object, R)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个。按目标类型转换 |

---

## `ConvertUtils.` —— 另一套类型转换

> 源码：`/loadbalancer-common/src/main/java/com/zhaopin/loadbalancer/common/util/ConvertUtils.java`
> **21 个方法名 / 41 个重载**，其中 3 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `toString(Object)` / `toString(Object, String)` | — |  |  |
| `toNumber(Object)` / `toNumber(Object, Number)` | — |  |  |
| `toBoolean(Object)` / `toBoolean(Object, Boolean)` | — |  |  |
| `toBooleanValue(Object)` / `toBooleanValue(Object, boolean)` | **48** | `ConvertUtils.toBooleanValue($request.onlyMatchLastJobType)` | 转 boolean |
| `toByte(Object)` / `toByte(Object, Byte)` | — |  |  |
| `toByteValue(Object)` / `toByteValue(Object, byte)` | — |  |  |
| `toShort(Object)` / `toShort(Object, Short)` | — |  |  |
| `toShortValue(Object)` / `toShortValue(Object, short)` | — |  |  |
| `toInteger(Object)` / `toInteger(Object, Integer)` | **235** | `ConvertUtils.toInteger($qu.job.minSalary*0.8,0)` | 转 Integer（现网最高频） |
| `toIntValue(Object)` / `toIntValue(Object, int)` | **14** | `ConvertUtils.toIntValue($qu.resume.workYears)` | 转 int |
| `toLong(Object)` / `toLong(Object, Long)` | — |  |  |
| `toLongValue(Object)` / `toLongValue(Object, long)` | — |  |  |
| `toFloat(Object)` / `toFloat(Object, Float)` | — |  |  |
| `toFloatValue(Object)` / `toFloatValue(Object, float)` | — |  |  |
| `toDouble(Object)` / `toDouble(Object, Double)` | — |  |  |
| `toDoubleValue(Object)` / `toDoubleValue(Object, double)` | — |  |  |
| `toBigInteger(Object)` / `toBigInteger(Object, BigInteger)` | — |  |  |
| `toBigDecimal(Object)` / `toBigDecimal(Object, BigDecimal)` | — |  |  |
| `cast(Object, Class<R>)` / `cast(Object, String)` / `cast(Object, R)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个。**独有** —— `cast(obj, "类型名")` 按类型名字符串转换 |
| `isDataNull(Object)` | — |  | **独有** —— 判定「数据意义上的空」（null / 空串 / 空集合统一判） |
| `populate(Object, Map<String,?>)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。填充对象 |

---

## `JsonParser.` —— fastjson 1.x 解析

> 源码：`/loadbalancer-config/loadbalancer-config-api/src/main/java/com/zhaopin/loadbalancer/config/api/parser/JsonParser.java`
> **23 个方法名 / 31 个重载**，其中 1 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `from(String)` / `from(String, Class<T>)` / `from(String, TypeReference<T>)` / `from(byte[], Type)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个。对象 → JSON 串 |
| `fromArray(String, Class<T>)` / `fromArray(String)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个 |
| `fromIntArray(String)` | — |  |  |
| `fromLongArray(String)` | — |  |  |
| `fromDoubleArray(String)` | — |  |  |
| `fromFloatArray(String)` | — |  |  |
| `fromBooleanArray(String)` | — |  |  |
| `fromStringArray(String)` | — |  |  |
| `fromList(String)` | — |  |  |
| `fromMap(String)` | **1** | `…ay)?GetMapKeysAfterFilterValues.eval(JsonParser.fromMap($qu.userFeature.userSingleDeliveryJobType3DistributeTop20Of7Day),2):'99999'` | Map → JSON 串 |
| `fromConcurrentMap(String)` | — |  |  |
| `toBytes(Object, boolean)` / `toBytes(Object)` | — |  |  |
| `toBytesWithMapNullValue(Object)` | — |  |  |
| `to(Object, boolean)` / `to(Object)` / `to(Object, String)` | — |  | JSON 串 → 对象 |
| `toWithMapNullValue(Object)` / `toWithMapNullValue(Object, String)` | — |  |  |
| `toArray(Object)` | — |  |  |
| `toArrayWithMapNullValue(Object)` | — |  |  |
| `toPretty(Object)` | — |  |  |
| `toPrettyWithMapNullValue(Object)` | — |  |  |
| `toMap(Object)` | — |  | JSON 串 → Map |
| `isValidArray(String)` | — |  | 判断是否合法 JSON 数组 |
| `isValidObject(String)` | — |  | 判断是否合法 JSON 对象 |
| `eval(Object, String)` | — |  | JSONPath 取值 |

**公开常量（1 个）**：`DEFAULT_PARSER_FEATURE`

---

## `Json2Parser.` —— fastjson 2.x 解析

> 源码：`/loadbalancer-config/loadbalancer-config-api/src/main/java/com/zhaopin/loadbalancer/config/api/parser/Json2Parser.java`
> **23 个方法名 / 31 个重载**，其中 0 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `from(String, Class<T>)` / `from(byte[], Class<T>)` / `from(String, TypeReference<T>)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个 |
| `fromArray(String, Class<T>)` / `fromArray(byte[], Class<T>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `fromIntArray(String)` | — |  |  |
| `fromLongArray(String)` | — |  |  |
| `fromDoubleArray(String)` | — |  |  |
| `fromFloatArray(String)` | — |  |  |
| `fromBooleanArray(String)` | — |  |  |
| `fromStringArray(String)` | — |  |  |
| `fromList(String)` / `fromList(byte[])` | — |  |  |
| `fromMap(String)` / `fromMap(byte[])` | — |  |  |
| `fromConcurrentMap(String)` | — |  |  |
| `toBytes(Object, boolean)` / `toBytes(Object)` | — |  |  |
| `toBytesWithMapNullValue(Object)` | — |  |  |
| `to(Object, boolean)` / `to(Object)` / `to(Object, String)` | — |  |  |
| `toWithMapNullValue(Object)` | — |  |  |
| `toArray(Object)` | — |  |  |
| `toArrayWithMapNullValue(Object)` | — |  |  |
| `toPretty(Object)` | — |  |  |
| `toPrettyWithMapNullValue(Object)` | — |  |  |
| `toMap(Object)` | — |  |  |
| `isValidArray(String)` | — |  |  |
| `isValidObject(String)` | — |  |  |
| `eval(Object, String)` | — |  |  |

**公开常量（1 个）**：`READER_FEATURE_DEFAULT`

---

## `F.` —— 引擎函数库（词权重 / 坐标 / 打分）

> 源码：`/library/client-ognl/src/main/java/com/zhaopin/client/ognl/udf/Func.java`
> **32 个方法名 / 59 个重载**，其中 0 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `echo(Object)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。打印 |
| `random()` | — |  | **随机数，会让召回不可复现** |
| `sigmoid(double)` | — |  | sigmoid 归一化 |
| `isBlank(CharSequence)` | — |  |  |
| `isNotBlank(CharSequence)` | — |  |  |
| `isEmpty(Collection<?>)` / `isEmpty(Map<?,?>)` | — |  |  |
| `isNotEmpty(Collection<?>)` / `isNotEmpty(Map<?,?>)` | — |  |  |
| `isNullOrEmpty(Object)` | — |  |  |
| `isNotNullOrEmpty(Object)` | — |  |  |
| `split(String)` | — |  |  |
| `splitCount(String)` | — |  |  |
| `sum(Collection<Integer>)` / `sum(Map<Object,Integer>)` | — |  |  |
| `isExists(String, String)` / `isExists(Collection<?>, Object)` | — |  |  |
| `sumTermWeight(String)` | — |  | 词权重求和 —— 引擎侧打分函数 |
| `toTermWeight(String)` | — |  | 转词权重 |
| `getTermWeight(String, Map<String,Double>)` | — |  | 取词权重 |
| `dateFormat()` / `dateFormat(String)` / `dateFormat(LocalDateTime, String)` | — |  |  |
| `matchScore(Collection<String>, Collection<String>)` | — |  | 匹配打分 |
| `toPayload(Map<?,?>)` | — |  |  |
| `length(String)` | — |  |  |
| `coordinate(String)` | — |  | 坐标 |
| `distance(double, double, double, double)` / `distance(List<Double>, List<Double>)` / `distance(String, String)` | — |  | 两点距离 |
| `coordinateInvert(String)` | — |  | 坐标反转 |
| `coordinateReverse(String)` | — |  |  |
| `toEpochMilliWithUtcTime(String)` | — |  |  |
| `toEpochMilliWithUtcTimeFromNow(String)` | — |  |  |
| `max(Collection<T>)` / `max(T, T)` / `max(T, T, T)` / `max(T, T, T, T)` / `max(T, T, T, T, T)` / `max(T, T, T, T, T, T)` | — |  |  |
| `min(Collection<T>)` / `min(T, T)` / `min(T, T, T)` / `min(T, T, T, T)` / `min(T, T, T, T, T)` / `min(T, T, T, T, T, T)` | — |  |  |
| `simHash(String, String)` | — |  | simHash 指纹 |
| `join(String, Object...)` | — |  |  |
| `getParamValue(Map<String,Object>, String)` / `getParamValue(Map<String,Object>, String, String)` / `getParamValue(Map<String,Object>, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String, String, String)` / `getParamValue(Map<String,Object>, String, String, String, String, String, String, String, String, String, String)` | — |  | 取参数值 |
| `defaultIfEmpty(String, String)` | — |  | 空则取默认值 |

---

## `DateTime.` —— 当前时间字段快取（全部无参）

> 源码：`/library/client-ognl/src/main/java/com/zhaopin/client/ognl/udf/DateTime.java`
> **9 个方法名 / 9 个重载**，其中 0 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `getDayOfYear()` | — |  | 当前年内天序 |
| `getDayOfMonth()` | — |  | 当前日 |
| `getDayOfWeek()` | — |  | 当前星期 |
| `getYear()` | — |  | 当前年 |
| `getMonth()` | — |  | 当前月 |
| `getHour()` | — |  | 当前小时 |
| `getMinute()` | — |  | 当前分 |
| `getSecond()` | — |  | 当前秒 |
| `getNano()` | — |  | 当前纳秒 |

---

## `Sys.` —— 运行时环境 / 主机信息

> 源码：`/loadbalancer-common/src/main/java/com/zhaopin/loadbalancer/common/Sys.java`
> **60 个方法名 / 101 个重载**，其中 0 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `getRuntimeInfo()` | — |  |  |
| `getProperties()` | — |  |  |
| `getJvmInfo()` | — |  |  |
| `safeRun(String, ThrowableAction)` / `safeRun(String, ThrowableSupplier<T>)` / `safeRun(String, ThrowableConsumer<T>, T)` / `safeRun(String, ThrowableFunction<T,R>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `safeRunReturnElapsed(String, ThrowableAction)` / `safeRunReturnElapsed(String, ThrowableConsumer<T>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `safeRunTimes(String, int, ThrowableAction)` / `safeRunTimes(String, int, ThrowableSupplier<T>)` / `safeRunTimes(String, int, ThrowableConsumer<T>, T)` / `safeRunTimes(String, int, ThrowableFunction<T,R>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `safeRunTimesReturnElapsed(String, int, ThrowableAction)` / `safeRunTimesReturnElapsed(String, int, ThrowableConsumer<T>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `runTimes(int, Action)` / `runTimes(int, Supplier<T>)` / `runTimes(int, Consumer<T>, T)` / `runTimes(int, Function<T,R>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `runTimesReturnElapsed(int, Action)` / `runTimesReturnElapsed(int, Consumer<T>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `sampling(double, Action)` / `sampling(double, Supplier<T>)` / `sampling(double, Consumer<T>, T)` / `sampling(double, Function<T,R>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `safeSampling(double, String, ThrowableAction)` / `safeSampling(double, String, ThrowableSupplier<T>)` / `safeSampling(double, String, ThrowableConsumer<T>, T)` / `safeSampling(double, String, ThrowableFunction<T,R>, T)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `now()` / `now(boolean)` | — |  | 当前毫秒 |
| `monotonicNow()` | — |  |  |
| `random()` | — |  | 随机（**不可复现**） |
| `addShutdownHook(String, Runnable)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来**。**注册 JVM 钩子，表达式里绝对不要用** |
| `getEnv(String)` / `getEnv(String, String)` / `getEnv(String, int)` / `getEnv(String, long)` / `getEnv(String, boolean)` | — |  | 读环境变量 |
| `getAssertEnabled()` | — |  |  |
| `sleep(long)` / `sleep(BooleanSupplier, long)` / `sleep(BooleanSupplier, long, String)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。**休眠，绝对不要在表达式里用** |
| `sleepWhile(BooleanSupplier, long)` / `sleepWhile(BooleanSupplier, long, String)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `getPid()` | — |  |  |
| `getSystemVariables()` | — |  |  |
| `getSystemInfo()` | — |  |  |
| `getHostIp()` | — |  | 本机 IP |
| `getHostName()` | — |  | 主机名 |
| `getHostDesc()` | — |  |  |
| `getCluster()` | — |  | 集群名 |
| `getProcessor()` | — |  |  |
| `getArchitecture()` | — |  |  |
| `getAppName()` / `getAppName(String)` | — |  | 应用名 |
| `getCompletionIp()` | — |  |  |
| `isDebug()` | — |  |  |
| `isWindows()` | — |  |  |
| `isOsx()` | — |  |  |
| `isAndroid()` | — |  |  |
| `isLinux()` | — |  |  |
| `getVersion()` / `getVersion(Class<?>)` / `getVersion(Class<?>, String)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个 |
| `availableProcessors()` | — |  |  |
| `getCoreThreadNumber(double)` / `getCoreThreadNumber()` | — |  |  |
| `totalMemory()` | — |  |  |
| `maxMemory()` | — |  |  |
| `freeMemory()` | — |  |  |
| `uuid()` | — |  | 生成 UUID（**不可复现**） |
| `run(Runnable, Runnable...)` / `run(Collection<Runnable>)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `percent(double, double)` / `percent(double, double, int)` | — |  |  |
| `getHostAndPort(String, int)` | — |  |  |
| `isQaRuntime()` | — |  | 是否测试环境 |
| `isPreRuntime()` | — |  | 是否预发环境 |
| `isOnlineRuntime()` | — |  | 是否线上环境 |
| `print(Object)` / `print(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。打印 |
| `println(Object)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。打印 |
| `printf(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `error(Object)` / `error(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。打印错误 |
| `green(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `blue(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `red(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `yellow(String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `contains(String)` | — |  |  |
| `get(String)` / `get(String, String)` / `get(String, boolean)` / `get(String, int)` / `get(String, long)` | — |  |  |
| `set(String, String)` / `set(String, String, String)` / `set(String, Object)` / `set(String, Object, String)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `getGPUVisibleDevices()` | — |  |  |

**公开常量（19 个）**：`VERSION`、`IS_WINDOWS`、`IS_OSX`、`IS_ANDROID`、`IS_LINUX`、`PID`、`APP_NAME`、`CLUSTER`、`IP`、`HOST_NAME`、`SYSTEM_INFO`、`ASSERT_ENABLED`、`IP_COMPLETION`、`DEFAULT_THREAD_FACTORY`、`IS_QA_RUNTIME`、`IS_PRE_RUNTIME`、`IS_ONLINE_RUNTIME`、`PROCESSOR`、`ARCHITECTURE`

---

## `Guard.` —— 参数断言（失败抛异常）

> 源码：`/loadbalancer-common/src/main/java/com/zhaopin/loadbalancer/common/Guard.java`
> **23 个方法名 / 50 个重载**，其中 0 个有现网示例。按源码声明顺序排列。

| 方法（全部重载） | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `notEmpty(Map, String, Object...)` / `notEmpty(Map, String)` / `notEmpty(Map, Supplier<X>)` / `notEmpty(Collection, String, Object...)` / `notEmpty(Collection, String)` / `notEmpty(Collection, Supplier<X>)` / `notEmpty(T[], String, Object...)` / `notEmpty(T[], Supplier<X>)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个。断言非空 —— **同上** |
| `notNull(T, String, Object...)` / `notNull(T, String)` / `notNull(T, Supplier<X>)` | — |  | 部分重载要传函数式接口，挑参数全是普通类型的那个。断言非 null —— **失败抛异常，整条策略 500**。挑 `(T, String)` 那个重载才写得出来 |
| `notEmptyString(Object, String, Object...)` / `notEmptyString(Object, String)` / `notEmptyString(CharSequence, String, Object...)` / `notEmptyString(CharSequence, String)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `notAllEmptyString(Collection<String>, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `notExistEmptyString(Collection<String>, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `mustTrue(boolean, String, Object...)` / `mustTrue(BooleanSupplier, String, Object...)` / `mustTrue(boolean, RuntimeException)` / `mustTrue(BooleanSupplier, RuntimeException)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。断言为真 —— **同上** |
| `checkArgument(boolean, String, Object...)` / `checkArgument(BooleanSupplier, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null。参数校验 —— **同上** |
| `checkState(boolean, String, Object...)` / `checkState(BooleanSupplier, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `check(boolean, RuntimeException)` / `check(BooleanSupplier, RuntimeException)` / `check(boolean, Throwable)` / `check(BooleanSupplier, Throwable)` / `check(boolean, Supplier<X>)` / `check(BooleanSupplier, Supplier<X>)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `mustFalse(boolean, String, Object...)` / `mustFalse(BooleanSupplier, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `isNull(Object, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `positive(int, String, Object...)` / `positive(long, String, Object...)` | — |  | 断言正数 —— **同上** |
| `notNegative(int, String, Object...)` / `notNegative(long, String, Object...)` | — |  |  |
| `inRange(int, int, int, String, Object...)` / `inRange(long, long, long, String, Object...)` | — |  | 断言落在区间 —— **同上** |
| `instanceOf(Class<T>, Object, String, Object...)` | — |  | 🚫 **全部重载都要传函数式接口 / Class，表达式写不出来** |
| `mustEqual(Object, Object, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `mustNotEqual(Object, Object, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `notContainsNull(Collection, String, Object...)` / `notContainsNull(T[], String, Object...)` | — |  |  |
| `hasLength(CharSequence, int, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `hasMinLength(CharSequence, int, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `hasMaxLength(CharSequence, int, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `hasMinSize(Collection, int, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |
| `hasMaxSize(Collection, int, String, Object...)` | — |  | ⚠️ **返回 void**，求值结果恒为 null |

---

## `Java.` `Groovy.` `Javascript.` `Python.` `Fast.` —— 脚本仓库入口

> 源码目录：`/library/client-ognl/src/main/java/com/zhaopin/client/ognl/udf/`
> 这 5 个类（加未注册的 `Lua`）结构完全一致，方法名同、只是脚本语言不同，所以合成一节。

| 类 | 标签 | 方法名 | 重载 | 现网用量 |
|---|---|---|---|---|
| `Java` | `Java.` | 14 | 140 | — |
| `Groovy` | `Groovy.` | 13 | 174 | — |
| `Javascript` | `Javascript.` | 13 | 139 | — |
| `Python` | `Python.` | 13 | 139 | — |
| `Fast` | `Fast.` | 13 | 134 | — |
| `Lua` | 未注册 | 13 | 139 | — |

重载多是因为 `evalXxx(脚本名, 参数...)` 按**参数个数 0–10 各做了一个重载**，不是真有那么多种用法。方法名就这几类：

| 方法 | 用途 |
|---|---|
| `evalBool` / `evalInt` / `evalLong` / `evalFloat` / `evalDouble` / `evalString` / `evalObject` | 按返回类型取脚本执行结果 |
| `eval` / `evalSafe` | 通用执行；`evalSafe` 异常不向上抛 |
| `register` / `getScripts` | 注册 / 列出脚本（管理类，表达式里不该用） |
| `invoke` / `invokeWithCallback` / `test` | 直接调用 / 带回调 / 测试（同上） |

> 要写脚本先想清楚：调用发生在 `generateDsl` **编译期**，而且脚本得先 `register` 进仓库。

---

## JDK 原生标签（直通，无本仓库源码）

`Math.` `Objects.` `Collections.` `Arrays.` 以及包装类 `String.` `Integer.` `Long.` `Double.` `Boolean.` `Character.` `Byte.` `Short.` `Float.`
直接映射到 JDK 类，**那些类的全部 `public static` 都能调**，此处不列举（查 JDK 文档即可）。下面只给**现网实测用到的**：

| 标签 | 合计 | 具体方法 | 现网写法示例 |
|---|---|---|---|
| `Math.` | 418 | `round`(397)、`min`(20)、`max`(1) | `Math.round($qu.jobFeatureFromFs.maxSalary * 2)` |
| `String.` | 592 | `format`(463)、`valueOf`(129) | `String.format("%d 100", (new java.util.Random()).nextInt(50))` |
| `Objects.` | 192 | `nonNull`(190)、`isNull`(2) | `Objects.nonNull($request.subway) && StringUtils.isNotEmpty($request.subway.lines)` |
| `Integer.` | 189 | `valueOf`(189) | `GetJsonPathValue.eval($request,"workYears.max",0)>=Integer.valueOf(DateUtils.getYearMonth()) ? 0 : -1` |
| `Long.` | 1 | `valueOf`(1) | `Long.valueOf(schoolFlg)` |
| `Float.` | 2 | `parseFloat`(2) | `StringUtils.toString(Math.round(Float.parseFloat($dynamic.context.filterSalary.min*0.9)),"0")` |
| `Collections.` | 72 | `emptyList`(72) | `CollectionUtils.isNotEmpty($qu.resumeExtend.purposes)? $qu.resumeExtend.purposes[0].jobSimilarJobType.similarJobTypesOf2:Collections.emptyList()` |

> `Integer.valueOf` / `Long.valueOf` **解析失败抛异常**，脏数据一律换 `Cast.toInteger(s, 默认值)`。
> 没出现在上表里的 JDK 方法一样能调，没人写过而已。

---

## `NumberUtils.` —— null-safe 数值判定（业务侧工具类）

> 源码：`/java-s-expression/expression-udf/src/main/java/com/zhaopin/search/expression/udf/NumberUtils.java`
> **4 个方法、各 1 个重载，已全部列齐。**

它存在的意义就是把 `(x != null ? x > 0 : false)` 这种重复写法收掉。入参类型是 `Object`，内部统一转 `Double`：

| 传进去的东西 | 行为 |
|---|---|
| `Number`（Integer/Long/Double…） | 取 `doubleValue()` 比较 |
| `String` | 先 `trim()` 再 `Double.parseDouble`；空串 / 解析失败 → **返回 false，不抛异常** |
| `null` 或其它类型（List/Map…） | **返回 false** |

| 方法 | 用量 | 现网写法示例 | 说明 |
|---|---|---|---|
| `isNumber(Object)` | — |  | 能不能解析成数值。内部就是 `toDouble(value) != null` |
| `isPositive(Object)` | **192** | `NumberUtils.isPositive($qu.userFeature.userCRecommendNegativeFeedbackJdOnSiteToday)\|\|NumberUtils.isPositive($qu.userFeature.userCRecommendNegativeFeedbackJdOnSite30d.count)` | `value > 0`，内部转调 `isGreaterThan(value, 0)`。现网 96 个预定义的 `when.condition.expression` 里全是这个形态：判负反馈计数是否 > 0 来开关一条 query |
| `isGreaterThan(Object, double)` | — |  | `value > min`，**下界不含**。`isPositive` 就是它的 `min=0` 特例 |
| `isLessThan(Object, double)` | — |  | `value < max`，**上界不含** |

**没现网用例的三个照样写（下面是自拟示例，不是现网抄的）：**

```text
# 与三元判空的等价对照
NumberUtils.isPositive($qu.userFeature.xxxToday)
  ≡ ($qu.userFeature.xxxToday != null && $qu.userFeature.xxxToday > 0)

# 阈值开关：计数 > 3 才开这条 query（第二参是 double，直接写整数字面量即可）
NumberUtils.isGreaterThan($qu.userFeature.xxx30d.count, 3)

# 上界判定；入参是 Object，取到的 null 也能直接丢进去
NumberUtils.isLessThan($qu.job.maxSalary, 8000)

# 字符串能不能当数字用（关键词是否纯数字）
NumberUtils.isNumber($request.keyword)
```

> ⚠️ **它只兜住“末端值”**：值为 null / 空串 / 非数值都安全返回 false。但**属性链中间节点为 null 仍然得自己判**
> （`$qu.userFeature.xxx30d` 本身为 null 时，`.count` 这一跳就已经出错了，轮不到 `isPositive` 接手）。

> 另外，属性链上可以**直接调 Java 实例方法**（`$dynamic.context.interestedCities.size()` / `.contains(...)` / `.get(i)`）——
> OGNL 对字段对象是全放行的，这类写法合法且现网在用，但它不是“标签”、也无法统计。
> 注意 `list.get(i)` **越界会 500**，取下标一律用 `CollectionUtils.getElementByIndex`。

---

## 参见

- [query-expression-ognl.md](./query-expression-ognl.md) —— 该怎么写、坑在哪、现网范式
- 标签注册表源码：`/library/client-ognl/src/main/java/com/zhaopin/client/ognl/ExpressionLabelFactory.java`
- 第 2 层注册点：`/loadbalancer-core/src/main/java/com/zhaopin/loadbalancer/core/LoadbalancerBootstrap.java`
