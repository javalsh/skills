# rerank.expression 的 Exp4jUtil 公式参考

> **适用范围：只用于 `rerank.expression`（二排最终打分表达式）。**
> 这一串是被本仓 Solr 插件 `Exp4jUtil`（`java-s-solr-plugin-9/solr-plugin-function`，源码 `com.zhaopin.solr.util.Exp4jUtil`）求值的，**底层是 exp4j 表达式引擎**（https://github.com/fasseg/exp4j），在其上注册了一批自定义算子/函数。
>
> ⚠️ **这不是 Solr/Lucene 的 FunctionQuery。** `features` 里 `script{"lang":"func"}` 的 `source` 才是 FunctionQuery，语法完全不同，见 [script-func-functionquery.md](script-func-functionquery.md)。两者**严禁混用**：
> - `rerank.expression`：变量是各 **feature 名**（纯标量算术），用本页函数。
> - `script.source`（lang=func）：作用于 doc/字段的 ValueSource，用 FunctionQuery 函数。

## 求值机制

`rerank.expression` 是一个字符串。运行时：
1. `features` map 里每个 key 先各自算出一个 float（预定义命中=1/0，script 算出数值……）。
2. 这些 **feature 名当作变量**代入 `expression`，由 `Exp4jUtil.eval(expression, 变量表)` 求出 **rerank 得分**。

### 总分模型（重点）

**最终得分 = q 的召回得分 + rerank 得分，自动相加。**

- 🔒 **命名铁律**：顶层 `expression` 里能出现的标识符**只有两类**——(1) `features` 里定义过的特征名；(2) 唯一内置变量 **`_score`**（系统自动注入的 q 得分），**没有任何其他内置变量**。名字必须一字不差是 `_score`（前后各一下划线）；写成 `score`、`_score_`、`Score`、`qscore` 等都会报错。
- 🚫 **错误示例 A（变量名写错 + 重复叠加 q 分）**：`"expression": "score + freshnessScore"` ——两处错：① 写了 `score`（应是 `_score`，且本就不该出现）；② q 分会自动叠加，不该再手动 + q 分。正确：`"expression": "freshnessScore"`，最终分 = `_score`(q分) + `freshnessScore` 由系统自动完成。
- **`_score`** = 上游 q（召回/粗排）得分。**rerank 表达式默认内嵌该变量，开箱即用**——可在 `expression` 里直接引用（常用于判断 q 分高低来决定其他特征怎么算），**但绝对禁止在 `features` 里再定义一个 `_score`**（它不是特征，是已有的 q 分）。
  - 🚫 **错误示例 B**——把 `_score` 当 feature、用 script 再取一遍：
    ```json
    // ❌ 错误：_score 是内置变量，features 里再造一个就是重复、且污染特征表
    "features": {
      "_score": { "script": { "lang": "func", "source": { "expression": "\"_score\"" }, "expressionArguments": [], "queryArguments": [] } }
    }
    ```
    ✅ 正确：features 里**不出现 `_score` 这个 key**，直接在 `expression` 里写 `_score`，如 `if(_score > 1000, is_superhot * 20000, 0)`。
- `expression` 求出的就是 **rerank 增量**，系统**自动叠加到 `_score`** 上。所以**不要**在 `expression` 里显式写 `_score + ...`——那会把 q 分重复计一次。正常只写增量特征：`is_supplement * 10000 + is_superhot * 20000`。
- 仅当要**改变 q 分参与方式**（缩放/封顶/替代，如 `min(_score, 50000) + ...`）时才显式引用 `_score`。
- **`firstCutoff`**：重排准入分，`_score` 低于它的文档不进入重排、直接丢弃。

```json
// 推荐写法：只写增量，q 分自动叠加
"rerank": { "expression": "is_supplement * 10000 + is_superhot * 20000", "firstCutoff": 1000, "features": { ... } }
```

```json
"rerank": {
  "expression": "randomScore + is_supplement * 10000 + is_superhot * 20000",
  "features": {
    "randomScore":  { "script": { "lang": "func", "source": { "expression": "\"rand(10000)\"" } } },
    "is_superhot":  { "predefined": { "categoryId": 67, "name": "【feature-jd-是超火】", "version": 6 } },
    "is_supplement":{ "predefined": { "categoryId": 67, "name": "【feature-jd-是加油包pro】", "version": 5 } }
  }
}
```
此处 `randomScore` / `is_supplement` / `is_superhot` 就是 features 的 key，作为 exp4j 变量。返回值是 `float`。

---

## 一、exp4j 原生内置（未被覆盖的部分仍可用）

> 来源：exp4j 官方内置函数集（`net.objecthunter.exp4j` 的 `Functions`/`Operators`）。GitHub 在本环境不可直连，以下为 exp4j 文档既定的内置集合；**凡与下方"二、自定义"重名的，以自定义实现为准（exp4j 中用户注册函数覆盖内置）**。

### 内置数学函数（单参，弧度制）
| 函数 | 含义 |
|---|---|
| `abs(x)` | 绝对值 ※被自定义覆盖（行为一致） |
| `sin/cos/tan(x)` | 三角 ※被自定义覆盖（行为一致） |
| `asin/acos/atan(x)` | 反三角 |
| `sinh/cosh/tanh(x)` | 双曲 |
| `exp(x)` | e^x |
| `log10(x)` | 以 10 为底对数 |
| `log2(x)` | 以 2 为底对数 |
| `sqrt(x)` | 平方根 ※被自定义覆盖（行为一致） |
| `cbrt(x)` | 立方根 |
| `ceil(x)` / `floor(x)` | 上/下取整 |
| `signum(x)` | 符号（-1/0/1） |

> ⚠️ **`log` 在本环境是 2 参自定义函数**（见下），**不是** exp4j 原生的 1 参自然对数。要自然对数请改写：`log(2.718281828, x)`，或用 `log10`/`log2`。

### 内置运算符与常量
| 符号 | 含义 |
|---|---|
| `+ - * /` | 加减乘除（`/` 为原生除，不带除零保护，除零得 ∞/NaN；要保护用 `//` 或 `div`） |
| `^` | 幂 |
| `%` | 取模 |
| 一元 `-` | 取负 |
| `pi` / `e` | 圆周率 / 自然常数 |

---

## 二、Exp4jUtil 自定义注册（**本仓扩展，重点**）

> 全部来自源码 `Exp4jUtil.java` 的 `.operator(...)` / `.function(...)` 注册，行为以源码与 `TestExp4j.java` 为准。返回值约定：布尔类结果用 `1d`(真)/`0d`(假)。

### 2.1 自定义运算符（operator）

| 运算符 | 元数 | 含义 | 备注 / 实测 |
|---|---|---|---|
| `//` | 2 | **带保护除法**：任一操作数为 0 → 返回 0，否则 `a/b` | `1//0 == 0` |
| `>` | 2 | 大于 → 1/0 | |
| `<` | 2 | 小于 → 1/0 | |
| `>=` | 2 | 大于等于 → 1/0 | |
| `<=` | 2 | 小于等于 → 1/0 | |
| `==` | 2 | 等于 → 1/0 | |
| `&&` | 2 | 逻辑与：两侧都"非 0"→1，否则 0 | `2 && 2 == 1`、`-0.34 && 1 == 1`（非 0 即真） |
| `\|\|` | 2 | 逻辑或：任一非 0 →1 | |
| `<:` | 2 | **取最小值**（中缀） | `1 <: 2 == 1`；优先级高于幂 |
| `>:` | 2 | **取最大值**（中缀） | `1 >: 2 >: 3 == 3`；常用于多分支择高分 |
| `!` | 1 | 逻辑非：`x>0` →0，否则 →1（前缀，优先级最高） | |
| `&` | 2 | **整数按位与**：`(int)a & (int)b` | `9 & 8 == 8` |
| `&==` | 2 | **位掩码包含判定**：`((int)a & (int)b)==(int)b` →1，否则 0 | `9 &== 8 == 1`；常配 `_score` 做位标记分流 |

**位标记分流真实用法**（来自 `TestExp4j`）：
```
if((_score &== 16),1000, 0) >: if((_score &== 8),100, 0) >: if((_score &== 4),10, 0)
```
语义：`_score` 含 16 位标记给 1000 分，含 8 位给 100，含 4 位给 10，`>:` 取其中最大。

### 2.2 自定义函数（function）

| 函数 | 元数 | 含义 | 实测 |
|---|---|---|---|
| `if(cond, a, b)` | 3 | `cond>0` 取 `a`，否则取 `b`（可嵌套） | `if(a==1,1,10)`；**最高频** |
| `div(a, b)` | 2 | 带保护除法：任一为 0 → 0 | `div(5,0)==0`、`div(10,2)==5` |
| `gt(a,b)` `gte(a,b)` `lt(a,b)` `lte(a,b)` | 2 | 比较 → 1/0（函数写法，等价于运算符 `> >= < <=`） | `gt(5,3)==1` |
| `eq(a, b)` | 2 | 相等 → 1/0 | `eq(1,1.0)==1`、`eq(1,1.001)==0`（精确比较） |
| `and(a, b)` | 2 | 逻辑与 → 1/0（非 0 即真） | `and(1,2)==1` |
| `or(a, b)` | 2 | 逻辑或 → 1/0 | `or(1,0)==1` |
| `max(a, b)` | 2 | 取大（**仅 2 参**） | `max(a,b)` |
| `min(a, b)` | 2 | 取小（**仅 2 参**） | `min(a,b)` |
| `map(x,min,max,target,def)` | 5 | `x∈[min,max]` →`target`，否则 →`def` | 区间映射 |
| `log(a, b)` | 2 | **换底对数 = ln(b)/ln(a) = log_a(b)** | `log(10,100)==2`、`log(2,8)==3` |
| `abs(x)` | 1 | 绝对值 | `abs(-5)==5` |
| `sqrt(x)` | 1 | 平方根 | `sqrt(9)==3` |
| `pow(a, b)` | 2 | 幂 a^b | `pow(2,3)==8`、`pow(4,0.5)==2` |
| `sin(x)` `cos(x)` `tan(x)` | 1 | 三角（弧度） | `sin(0)==0` |

> ⚠️ `max`/`min` 这里是**严格 2 参**。要对 3 个以上取极值，用嵌套或中缀算子：`a >: b >: c`（最大）/ `a <: b <: c`（最小）。

---

## 三、写法约定与避坑

- **变量名 = features 的 key**：`expression` 里的标识符必须在 `features` 里有同名定义，否则报错（`SolrException BAD_REQUEST`）。**唯一例外是 `_score`**——它是 q 的得分，由系统直接提供，**只能引用、不能也不必在 features 里定义**。
- **只产出标量**：`expression` 不能写字段名/doc 取值——那是 FunctionQuery 的事。要用某字段的值，先在 features 里用 `script`(lang=func) 把它算成一个数。
- **布尔即 0/1**：所有比较/逻辑结果是 0 或 1，可直接参与算术做"命中加权"，如 `is_superhot * 20000`。
- **除法选型**：要除零保护用 `//` 或 `div(a,b)`；原生 `/` 不保护。
- **取极值**：2 个用 `max/min` 或 `>:`/`<:`；3+ 个用中缀 `>:`/`<:` 链。
- **大小写**：函数名/运算符**区分大小写**，全用小写（`if`/`max`/`div`…）。
- **线程安全**：表达式按字符串缓存编译，每次求值 copy 后注入变量，多线程安全（`TestExp4j.testMultiThreads` 已验证）。

## 四、典型范式

```text
# 命中加权（最常见）——只写增量，q 分(_score)自动叠加
randomScore + is_supplement * 10000 + is_superhot * 20000

# 条件分流
if(is_vip == 1, base_score * 2, base_score)

# 多档择高（位标记，引用 q 分 _score）
if((_score &== 16),1000,0) >: if((_score &== 8),100,0) >: if((_score &== 4),10,0)

# 改变 q 分参与方式：先给 _score 封顶再加增量（这时才显式写 _score）
min(_score, 50000) + is_superhot * 20000

# 区间映射 + 兜底
map(active_day, 0, 7, 5000, 0) + relevance

# 换底对数缩放
log(10, click_cnt + 1) * 100
```

> 来源：`com.zhaopin.solr.util.Exp4jUtil`（注册清单 line 31-65）、`TestExp4j.java`（行为断言）。原生内置部分依据 exp4j 既定文档（本环境无法直连 GitHub 复核，重名一律以自定义实现为准）。
