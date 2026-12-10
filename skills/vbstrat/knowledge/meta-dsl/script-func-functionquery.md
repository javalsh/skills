# script (lang=func) 的 Solr/Lucene FunctionQuery 参考

> **适用范围：`features`/`rank` 里 `script` 且 `"lang": "func"` 时，`source.expression` 写的函数。**
> 这是 **Solr/Lucene 的 FunctionQuery（ValueSource）**，作用于**文档/字段**，求出每篇文档的一个数值。官方文档：https://solr.apache.org/guide/solr/latest/query-guide/function-queries.html
>
> ⚠️ **这不是 exp4j。** `rerank.expression`（变量是 feature 名的纯标量算术）才是 exp4j，见 [rerank-exp4j-expression.md](rerank-exp4j-expression.md)。两者函数名有重叠（`sum`/`max`/`if`…）但**语义与可写内容完全不同**，严禁混用：
> - **FunctionQuery（本页）**：参数可以是**字段名**、其他函数、常量、子查询。如 `ms(NOW,CV_ACTIVE_TIME_LAST_UTC)`、`sub(1, fieldX)`。
> - **exp4j**：参数只能是标量/feature 名，**不能**直接写字段名。

## 形态

`source.expression` 的值是**一段被引号包住的函数字符串**（常带一层转义双引号，因为它最终作为字符串字面量喂给 Solr 的 `func` 解析器）：

```json
{ "script": {
  "lang": "func",
  "source": { "expression": "\"sub(1, div(div(ms(NOW,CV_ACTIVE_TIME_LAST_UTC),3600000),25))\"" },
  "expressionArguments": [],
  "queryArguments": []
} }
```
含义：按 `CV_ACTIVE_TIME_LAST_UTC`（活跃时间）距今小时数做线性衰减分。`NOW`、`CV_ACTIVE_TIME_LAST_UTC` 都是 doc 维度的取值。

---

## 一、Solr 标准 FunctionQuery 函数

> 来源：Solr 官方 Function Queries 文档（本环境无法直连 solr.apache.org 复核，以下为该文档既定的标准函数集；标 ★ 的为本仓真实策略实测在用）。所有函数参数可为：常量、字段名、嵌套函数、或 `query(...)` 子查询分值。

### 1.1 算术

| 函数 | 签名 | 含义 |
|---|---|---|
| `sum` / `add` ★ | `sum(a,b,...)` | 求和（变参） |
| `sub` ★ | `sub(a,b)` | 相减 a-b（**注：本仓另有自定义 `sub` 解析器，支持字符串侧自动 parseFloat，见三**） |
| `product` / `mul` ★ | `product(a,b,...)` | 相乘（变参） |
| `div` ★ | `div(a,b)` | 相除 a/b |
| `pow` | `pow(a,b)` | a 的 b 次幂 |
| `abs` | `abs(x)` | 绝对值 |
| `log` | `log(x)` | 以 10 为底对数 |
| `ln` | `ln(x)` | 自然对数 |
| `sqrt` ★ | `sqrt(x)` | 平方根 |
| `cbrt` | `cbrt(x)` | 立方根 |
| `exp` | `exp(x)` | e^x |
| `floor` ★ | `floor(x)` | 下取整 |
| `ceil` | `ceil(x)` | 上取整 |
| `rint` | `rint(x)` | 四舍五入到整数 |
| `min` ★ | `min(a,b,...)` | 取小（变参） |
| `max` ★ | `max(a,b,...)` | 取大（变参） |
| `recip` | `recip(x,m,a,b)` | 倒数型 `a/(m*x+b)`，常用于时间/距离衰减 |
| `linear` | `linear(x,m,c)` | 线性 `m*x+c` |
| `scale` | `scale(x,minTarget,maxTarget)` | 把字段值线性缩放到目标区间（需全量扫描，慎用） |
| `map` | `map(x,min,max,target[,def])` | x∈[min,max] →target，否则保持 x 或取 def |
| `mod` | `mod(a,b)` | 取模 |

### 1.2 三角 / 角度

`rad(x)` `deg(x)` `sin/cos/tan(x)` `asin/acos/atan(x)` `sinh/cosh/tanh(x)` `atan2(y,x)` `hypot(x,y)`；常量 `pi()` `e()`。

### 1.3 时间

| 函数 | 签名 | 含义 |
|---|---|---|
| `ms` ★ | `ms(a,b)` / `ms(date)` | 毫秒差（`ms(NOW, 字段)` = 该字段距今毫秒）。★ `ms(NOW,CV_ACTIVE_TIME_LAST_UTC)` |
| `ms(NOW)` | | 当前时刻毫秒 |

> 时间衰减经典写法 ★：`sub(1, div(div(ms(NOW,CV_ACTIVE_TIME_LAST_UTC),3600000),25))` —— 距今毫秒 ÷ 3600000 = 小时，÷25 归一，`1-` 得衰减分。

### 1.4 字段取值 / 存在性

| 函数 | 签名 | 含义 |
|---|---|---|
| `field` | `field(name)` 或直接写字段名 | 取字段数值 |
| `def` ★ | `def(v, fallback)` | v 无值时取 fallback。★ `def(max(cosineFloats(...)),0)` |
| `exists` | `exists(field)` / `exists(query(...))` | 有值/有命中 →true |
| `ord` / `rord` | `ord(field)` | 字段值的字典序序号 / 逆序号 |
| `numdocs()` `maxdoc()` | | 索引文档数 |
| `docfreq(field,term)` `termfreq(field,term)` `tf` `idf` `norm` `totaltermfreq` `sumtotaltermfreq` | | 文本统计/打分原料 |
| `payload` ★ | `payload(field, term[, default[, func]])` | 取 payload 数值 |

### 1.5 布尔 / 条件 / 比较（标准）

| 函数 | 签名 | 含义 |
|---|---|---|
| `if` ★ | `if(test, a, b)` | test 为真取 a 否则 b |
| `and` `or` `xor` `not` | `and(a,b,...)` | 布尔逻辑（作用于布尔型 ValueSource，如 `exists`/比较结果） |
| `exists` | 见上 | |
| `gt gte lt lte eq` | `gt(a,b)` | **比较**：Solr 9 标准已含这些布尔函数（本仓也另注册了 `eq`/`gt`，见三） |

### 1.6 把子查询当数值用 ★

| 函数 | 签名 | 含义 |
|---|---|---|
| `query` ★ | `query(subquery[, default])` | 子查询的**相关性分**作为数值；不命中取 default |

真实用例 ★（命中专升本则得 1）：
```
if(query({!lucene v="+({!match f='CV_EDU_PROJECT_TYPE_TAG' v='9'} AND {!match f='CV_EDU_UPGRADE_FLAG' v='0'})"}),1,0)
```
另一形态：`query({!lucene df=CV_EDU_LEVEL_CODE v='...'})`。

### 1.7 向量 / 空间

| 函数 | 签名 | 含义 |
|---|---|---|
| `vectorSimilarity` ★ | `vectorSimilarity(encoding, similarity, vecA, vecB)` | 向量相似度。★ `vectorSimilarity(FLOAT32, COSINE, CV_VECTOR_WHOLE_I2I_V2, <向量>)` |
| `dist` | `dist(power, ...)` | 闵可夫斯基距离 |
| `sqedist` | `sqedist(...)` | 平方欧氏距离 |
| `geodist` `hsin` `ghhsin` | | 地理距离 |
| `strdist` | `strdist(s1,s2,alg)` | 字符串相似度 |

> 动态注入向量真实写法 ★：`String.format("vectorSimilarity(FLOAT32, COSINE, CV_VECTOR_WHOLE_I2I_V2, %s)", StringUtils.toString($dynamic.context.i2iVectorTop10_9,"-"))`。

---

## 二、本仓自定义 FunctionQuery（`java-s-solr-plugin-9` 注册，**重点，已验证**）

> 来源：`solrconfig.xml` 的 `<valueSourceParser>` 注册 + 各 `*SourceParser.java` 源码。**这些是现网真实可用、且标准 Solr 没有或行为不同的函数。**

| 函数 | 签名 | 含义 | 源码类 |
|---|---|---|---|
| `cosineFloats` ★ | `cosineFloats(vecField, vec[, def])` | 两个 float 向量的**余弦相似度**；第 3 参为缺值兜底分（默认 0） | `CosineFloatsSourceParser` |
| `randomInt` | `randomInt(scope)` | `[0, scope)` 随机整数 | `RandomIntSourceParser` |
| `eq` | `eq(a, b)` | 相等判定（`ComparisonBoolFunction`，返回布尔型 ValueSource） | `EqSourceParser` |
| `gt` | `gt(a, b)` | 大于判定；**某侧为字符串/BytesRef 时先 `Float.parseFloat` 再比较** | `GTSourceParser` |
| `sub` | `sub(a, b)` | 相减 a-b；**某侧为字符串/BytesRef 时先 `Float.parseFloat` 再减**（比标准 `sub` 多了字符串容错） | `SubSourceParser` |
| `isCollection` | `isCollection(name)` | 当前 collection 名是否等于（或经别名映射等于）`name` → 1/0。别名表在 solrconfig 的 `<lst name="aliases">` 配置 | `IsCollectionParser` |

> ⚠️ `cosineFloats` 真实用例 ★：`cosineFloats(CV_VECTOR_EXP1_V2, {{queryVectorStr}}, 1)`、`max(cosineFloats(...),cosineFloats(...))`。
> ⚠️ 随机：真实策略里既见 `rand(10000)`（Solr 标准 `rand`）也有自定义 `randomInt(scope)`；二者都可用，`rand` 是标准函数返回 [0,1) 或按实现，`randomInt` 明确返回 `[0,scope)` 整数。需要明确上界整数随机用 `randomInt`。

---

## 三、写法约定与避坑

- **参数可写字段名**：FunctionQuery 的核心区别——`sub(1, CV_XXX)`、`ms(NOW, 时间字段)` 直接拿字段值。exp4j 不行。
- **嵌子查询**：用 `query({!lucene ...})` / `query({!match ...})` 把子查询命中分变数值，常配 `if(query(...),1,0)` 做"命中即得分"。
- **缺值兜底**：字段可能无值时务必包 `def(x, 0)`，否则该文档该函数无定义可能影响打分。
- **字符串字段比较/相减**：用本仓 `gt`/`sub`（带 parseFloat 容错），避免标准函数对字符串字段报类型错。
- **转义**：`source.expression` 整体常写成 `"\"...\""`（外层 JSON 字符串 + 内层转义引号），保持这层转义。
- **动态注入**：`source.expression` 本身可由上游 SpEL/`String.format` 拼出（如注入 `$dynamic.context.*` 向量），最终结果仍须是合法 func 表达式字符串。
- **大小写**：函数名小写；`vectorSimilarity` 的枚举参数 `FLOAT32`/`COSINE` 大写。

## 四、典型范式

```text
# 活跃时间衰减（标准 ms+算术）★
sub(1, div(div(ms(NOW,CV_ACTIVE_TIME_LAST_UTC),3600000),25))

# 向量相似度取高 + 兜底 ★
def(max(cosineFloats(CV_VECTOR_EXP1_V2, {{vec}}, 0), cosineFloats(CV_VECTOR_EXP2_V2, {{vec}}, 0)), 0)

# 命中子查询即得分 ★
if(query({!lucene df=CV_EDU_LEVEL_CODE v='9'}), 1, 0)

# 随机打散
randomInt(10000)

# 按 collection 分流
if(isCollection(cv_search), base_a, base_b)
```

> 来源：Solr 官方 Function Queries 文档（标准函数，本环境无法直连复核）+ 本仓 `solrconfig.xml` 注册 + `com.zhaopin.solr.queries.function.*SourceParser`（自定义函数，已读源码验证）+ 真实策略提炼（★ 标记项）。生成前如对某标准函数签名存疑，回查官方文档或同 businessType 现网 script 实际写法。

