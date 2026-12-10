# foreach 中 func 函数参数约束（ValueSourceParser 源码）

> 源码位置：`java-s-dsl/dsl-api/src/main/java/com/zhaopin/dsl/util/lang/func/`
>
> foreach 的 `query` 里用 `"lang": "func"` 时（以及 `params.expression` 里的 func 表达式），表达式由 `ValueSourceParser` 解析执行。各函数**可任意嵌套**（如 `not(equals(...))`、`equals(get('职位,技能',0),'职位')`）。
> **所有要求字符串的参数必须加单引号**，否则整数/小数字面量会被解析为 `ConstLongValueSource` / `ConstDoubleValueSource`，强转 `String` 时抛 `ClassCastException`，包装为 `Evaluate as String error: <表达式>`。

> **参数顺序统一“主语在前、条件在后”**：`contains`/`startsWith`/`endsWith` 与 `org.apache.commons.lang.StringUtils` 一致（第 1 参=被操作的字符串，第 2 参=子串/前缀/后缀），`matches` 与 Java `String.matches` 一致（第 1 参=主语，第 2 参=正则）；与 `gt`/`lt`/`equals` 等的参数风格一致。

> ⚠️ 这套 func 函数属于 **dsl-api 的 `ValueSourceParser`**，与 rerank 的两套引擎（`Exp4jUtil` 的 exp4j、Solr FunctionQuery）以及 meta-dsl 里 `HumanExpressionBO` 的 OGNL **都不是同一套**，别混用。a 层 foreach 的 BO 形态（`params` 数组、`{{name}}` 占位、嵌套 foreach 写法）见 **[../meta-dsl/meta-dsl.md](../meta-dsl/meta-dsl.md)** 的 `foreach` 章节。

---

## 类型系统与执行模型

### 执行流程

1. **解析期**（FunctionQParser）：字面量 → ValueSource 对象
2. **求值期**：`.evaluate()` → Object
3. **类型转换**：
   - 强转场景（`(String) evaluate()`）：要求运行时必须是 String，否则 ClassCastException
   - 松散转换（`.toString()`）：任意类型转字符串，整数/浮点数可用

### 参数解析规则（FunctionQParser.parseValueSource）

| 首字符/模式 | 解析为 | evaluate() 返回类型 | 示例 |
|------------|--------|-------------------|------|
| `0-9` / `+` / `-` / `.` | 数值字面量 | `Long` 或 `Double` | `30` → ConstLongValueSource |
| `'` 或 `"` | 字符串字面量 | `String` | `'AI'` → LiteralValueSource |
| `true` / `false` | 布尔常量 | `Boolean` | `true` → ConstBoolValueSource |
| `funcName(` | 函数调用 | 函数返回值类型 | `gt(...)` → Boolean |
| `{{name}}` | **运行时绑定变量** | `String`（模板替换后） | `{{orTag}}` → 替换为实际值 |
| 其他标识符 | FieldName（字段引用） | `String` 或 `null` | `min` → 字段值或null |

**关键规则：参数用 `(String) evaluate()` 强转的函数，必须保证运行时结果是 String。整数/小数字面量不是 String，会抛 ClassCastException。**

---

## 函数注册表（11 个核心函数）

| 函数 | 源文件 | 用途 | 返回类型 |
|------|--------|------|---------|
| `getByKey` | GetByKeyValueSource.java | JSON key 路径取值 | String |
| `getListByKey` | GetListByKeyValueSource.java | JSON key 路径取列表 | String (JSONArray) |
| `getByIndex` / `get` | GetByIndexValueSource.java | 按下标取列表元素 | String |
| `equals` | EqualsValueSource.java | 字符串相等判断 | Boolean |
| `containsAny` | ContainsAnyValueSource.java | 列表交集判断 | Boolean |
| `contains` / `startsWith` / `endsWith` / `matches` | StringMatchValueSource.java | 字符串匹配（包含/前缀/后缀/正则） | Boolean |
| `gt` / `gte` / `lt` / `lte` / `eq` / `neq` | CompareValueSource.java | 数值/字符串比较 | Boolean |
| `and` | AndValueSource.java | 逻辑与 | Boolean |
| `or` | OrValueSource.java | 逻辑或 | Boolean |
| `not` | NotValueSource.java | 逻辑非 | Boolean |
| `isNull` / `isNotNull` | IsNullValueSource.java | 空值判断 | Boolean |

---

## 函数详解（按参数约束分类）

### 1. `getByKey(json, keyPath, defaultValue?)`

**源文件：** `GetByKeyValueSource.java`  
**用途：** 从 JSON 字符串按 key 路径取值  
**返回：** String (`.toString()` 转换后的值)

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `json` | 1 | **字符串（强转）** | `(String) evaluate()` | JSON 字符串，如 `{{orTag}}` 或 `'{"a":1}'`；**必须是有效 JSON** |
| `keyPath` | 2 | **字符串字面量（强转）** | `(String) evaluate()` | key 路径，逗号分隔多级，如 `'min'` / `'jobType,value'` |
| `defaultValue` | 3 | **字符串字面量（强转）** | `(String) evaluate()` | 可选；取不到时的兜底值；**不写引号 = ClassCastException** |

**实现细节：**
- JSON 解析：使用 `JSONObject.parse()` (alibaba fastjson)
- key 导航：支持嵌套访问，逗号分隔 (如 `"obj,nested,key"`)
- 错误处理：
  - key 不存在 + 无 defaultValue → `IllegalArgumentException("get by key error: ")`
  - key 不存在 + 有 defaultValue → 返回 defaultValue
  - JSON 解析失败 → fastjson 抛异常

**正确示例：**
```
✅ getByKey({{orTag}},'min','18')           // 完整三参数
✅ getByKey({{orTag}},'jobType,value','0')  // 嵌套 key
✅ getByKey('{"age":30}','age','0')         // 字面量 JSON
```

**错误示例：**
```
❌ getByKey({{orTag}},'min',18)      // 18 是整数 Long，强转 String 失败
❌ getByKey({{orTag}},min,'18')      // min 无引号，被解析为 FieldName
❌ getByKey({{orTag}},'missing')     // key 不存在且无默认值 → IllegalArgumentException
```

**典型报错：**
```
Evaluate as String error: getByKey({"min":30,"max":40},'min',18)
  → ClassCastException: java.lang.Long cannot be cast to java.lang.String
```

**修复：** 把数字默认值加单引号：`18` → `'18'`，`99.5` → `'99.5'`

---

### 2. `getListByKey(json, keyPath, topN?)`

**源文件：** `GetListByKeyValueSource.java`  
**用途：** 从 JSON 字符串按 key 路径取列表  
**返回：** String (`JSONArray.toJSONString()`)

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `json` | 1 | **字符串（强转）** | `(String) evaluate()` | JSON 字符串，必须包含数组/列表 |
| `keyPath` | 2 | **字符串字面量（强转）** | `(String) evaluate()` | key 路径，如 `'values'` / `'data,items'` |
| `topN` | 3 | **整数（严格）** | `parseInt()` | 可选；-1=全部，>=0=取前N条；**必须不带引号** |

**实现细节：**
- JSON 解析：使用 `JSONObject.parse()` 取 key 后的值
- 类型检查：返回值必须是 `JSONArray` / `List` / `Object[]`，否则 `IllegalArgumentException`
- topN 行为：
  - `-1`：返回全部元素
  - `>= 0`：返回前 N 个元素（超出长度时返回全部）
- 错误处理：
  - key 对应值不是列表 → `IllegalArgumentException("value is not a list")`
  - topN 带引号 → `SyntaxError("Expected integer instead of quoted string")`

**正确示例：**
```
✅ getListByKey({{tag}},'values',5)          // 取前5个
✅ getListByKey({{tag}},'values')            // 取全部
✅ getListByKey({{tag}},'data,items',-1)     // 嵌套key，取全部
```

**错误示例：**
```
❌ getListByKey({{tag}},values,5)     // values 无引号
❌ getListByKey({{tag}},'values','5') // topN 带引号 → SyntaxError
❌ getListByKey({{tag}},'scalar')     // key 对应非列表值 → IllegalArgumentException
```

---

### 3. `get(list, index, delimiter?)` / `getByIndex(list, index, delimiter?)`

**源文件：** `GetByIndexValueSource.java`  
**用途：** 按下标取列表元素（两个名称等价，同一实现）  
**返回：** String（下标对应的元素）

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `list` | 1 | **字符串（强转）** | `(String) evaluate()` | 分隔符分隔的字符串，如 `{{items}}` 或 `'a,b,c'` |
| `index` | 2 | **整数（严格）** | `parseInt()` | 0-based；**带引号会报 SyntaxError** |
| `delimiter` | 3 | **字符串字面量（强转）** | `(String) evaluate()` | 可选；默认 `","` ；自定义如 `'\|'`（注意正则转义）|

**实现细节：**
- 分割逻辑：`String.split(regex)` — delimiter 作为正则使用
- 下标越界：`IllegalArgumentException("index out of range: N, size: M")`
- `parseInt()` 的特殊行为：检查 `argWasQuoted == false`，带引号直接 SyntaxError

**正确示例：**
```
✅ get({{items}},0)              // 逗号分隔，取第一个
✅ getByIndex({{items}},2)       // 同 get，取第三个
✅ get({{items}},0,'\|')         // 管道符分隔
✅ get({{items}},0,'\t')         // tab 分隔
```

**错误示例：**
```
❌ get({{items}},'0')    // index 带引号 → SyntaxError: Expected integer instead of quoted string
❌ get({{items}},5)      // 列表只有3个元素 → IllegalArgumentException: index out of range: 5, size: 3
❌ getByIndex(list,0)    // list 无引号 → 被解析为 FieldName，运行时可能为 null
```

---

### 4. `containsAny(listA, listB, ignoreCase?)`

**源文件：** `ContainsAnyValueSource.java`  
**用途：** 判断两个逗号分隔列表是否有交集  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `listA` | 1 | **字符串（强转）** | `(String) evaluate()` | 逗号分隔，如 `'a,b,c'` 或 `{{codes}}` |
| `listB` | 2 | **字符串（强转）** | `(String) evaluate()` | 逗号分隔，如 `'10,20,30'` |
| `ignoreCase` | 3 | 布尔值（松散） | `.toString()` + `equalsIgnoreCase("true")` | 可选；无需引号 |

**实现细节：**
- 分割行为：`split(",")` + trim + 过滤空元素
- Null 处理：任一列表为 null → `RuntimeException("containsAny error: null list a/b!")`
- ignoreCase 逻辑：`true` 时两列表先全小写再比交集
- 交集判断：使用 `Set.retainAll()`，任一元素匹配即返回 true

**正确示例：**
```
✅ containsAny({{jobTypes}},'10,20,30')           // 变量与字面量
✅ containsAny('a,b,c','b,d,e')                   // 有交集 b → true
✅ containsAny({{a}},{{b}},true)                  // 忽略大小写
✅ containsAny('Java,Python','python',true)      // 忽略大小写 → true
```

**错误示例：**
```
❌ containsAny({{a}},10,20,30)    // listB 裸数字 → 被解析为独立参数，非逗号列表字符串
❌ containsAny(10,20,30,'a,b')    // listA 裸数字 → ClassCastException
```

**典型报错：**
```
RuntimeException: containsAny error: null list a!
  → 第1参数 evaluate() 返回 null（如 {{变量}} 未绑定）
```

---

### 5. `equals(a, b, ignoreCase?)`

**源文件：** `EqualsValueSource.java`  
**用途：** 判断两个字符串是否相等  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `a` | 1 | **字符串（强转）** | `(String) evaluate()` | 字面量或 `{{变量}}` |
| `b` | 2 | **字符串（强转）** | `(String) evaluate()` | 字面量或 `{{变量}}` |
| `ignoreCase` | 3 | 布尔值（松散） | `.toString().equalsIgnoreCase("true")` | 可选 |

**实现细节：**
- Null 处理：任一参数为 null → `RuntimeException("equals error: null str a!")` / `"...null str b!"`
- ignoreCase=true 时：`a.equalsIgnoreCase(b)`
- ignoreCase=false（默认）：`a.equals(b)`
- 无引号标识符（如 `AI`）→ 被解析为 FieldName，查不到时返回 null → RuntimeException

**正确示例：**
```
✅ equals({{scene}},'AI')                 // 变量与字面量
✅ equals({{scene}},'ai',true)            // 忽略大小写
✅ equals('hello','HELLO',true)           // 字面量对比
```

**错误示例：**
```
❌ equals({{scene}},AI)          // AI 无引号 → FieldName → null → RuntimeException
❌ equals({{scene}},100)         // 100 是 Long → ClassCastException
❌ equals({{a}},{{b}})           // 任一变量绑定为 null → RuntimeException
```

**典型报错：**
```
RuntimeException: equals error: null str b!
  → 第2参数解析为 null（无引号标识符查不到字段）
```

---

### 6. `gt / gte / lt / lte / eq / neq(a, b)`

**源文件：** `CompareValueSource.java`  
**用途：** 数值/字符串比较（6 个比较运算符）  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `a` | 1 | 任意（松散） | `.toString()` | 字符串/数值/`{{变量}}` 均可 |
| `b` | 2 | 任意（松散） | `.toString()` | 字符串/数值/`{{变量}}` 均可 |

**实现细节（两步比较策略）：**
1. 先尝试 `BigDecimal.parse(value.trim())` 解析双方
2. 两者均成功 → 数值比较（精确，支持科学记数法 `1E3`、负数、前导零 `007`）
3. 任一失败 → 回退到 `String.compareTo()` 字典序比较
4. **不抛异常**，始终有结果（fallback 兜底）

**正确示例：**
```
✅ gt({{age}},30)          // 数值 30 可用，toString() 得 "30"
✅ gt({{age}},'30')        // 字符串 "30" 也可用
✅ lt('007','10')          // 007=7，数值比较 7 < 10 → true
✅ lt({{age}},1E3)         // 1000 数值比较
✅ gt('abc','abd')         // 字典序比较
```

**注意事项：**
- `eq` 在这里是比较函数（数值/字符串），而非 `equals` — 二者不同：`equals` 严格字符串相等（`equals('10','10.0')==false`），`eq` 支持数值比较（`eq('10','10.0')==true`）
- `neq` = not equal（不等于）
- 混合类型（一个能解析为数字，另一个不能）→ 回退字典序，结果可能不符合预期

---

### 7. `not(value)`

**源文件：** `NotValueSource.java`  
**用途：** 逻辑非  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `value` | 1 | 任意（松散） | `.toString()` | 通常是另一个函数的返回值 |

**实现细节：**
- `"true".equalsIgnoreCase(toString())` → true → 返回 false，否则返回 true

**正确示例：**
```
✅ not(true)                               // 直接布尔常量
✅ not(equals({{x}},'1'))                  // 包装其他函数
✅ not(containsAny({{a}},'x,y,z'))
✅ not(isNull({{name}}))                   // 等价于 isNotNull
```

---

### 8. `and(...) / or(...)`

**源文件：** `AndValueSource.java` / `OrValueSource.java`  
**用途：** 逻辑与/或（可变参数）  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `条件1..N` | 1..N | **布尔严格** | `.toString()` + bool 解析 | 每个参数必须能解析为 true/false |

**实现细节：**
- Boolean 解析：`"true".equalsIgnoreCase(val)` → true；`"false".equalsIgnoreCase(val)` → false；其他 → `IllegalArgumentException("not a bool value in and: X")`
- `and` 短路：第一个 false 立即返回 false（不继续求值）
- `or` 短路：第一个 true 立即返回 true（不继续求值）
- **注意：短路求值意味着后续参数在短路时不会被执行**

**正确示例：**
```
✅ and(gt({{age}},18),lt({{age}},60))
✅ or(equals({{type}},'1'),equals({{type}},'2'))
✅ and(isNotNull({{name}}),contains({{name}},'工程师'))
```

**错误示例：**
```
❌ and({{flag}},true)     // {{flag}} 绑定后若非 "true"/"false" → IllegalArgumentException
❌ and('yes','no')        // "yes" 不是布尔值 → IllegalArgumentException: not a bool value in and: yes
```

**典型报错：**
```
IllegalArgumentException: not a bool value in and: unknown_value
  → 参数 evaluate().toString() 不是 "true"/"false"（大小写不敏感）
```

---

### 9. `isNull(v) / isNotNull(v)`

**源文件：** `IsNullValueSource.java`  
**用途：** 判断是否为空值  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `v` | 1 | 任意（松散） | `.toString()` → null 保留 | 任意类型均可 |

**"空"的完整定义（以下全视为 null/empty）：**
1. Java `null`
2. 空字符串 `""`
3. 纯空白 `"   "`（trim 后为空）
4. 字面量 `"null"`（大小写不敏感，`"NULL"` / `"Null"` 也算）
5. 空数组 `"[]"`
6. 空对象 `"{}"`

**正确示例：**
```
✅ isNull({{x}})              // 变量未绑定时为 null
✅ isNotNull({{name}})        // 等价 not(isNull({{name}}))
✅ isNull(getByKey({{j}},'k','')) // 默认值为空串时，isNull 返回 true
```

---

### 10. `contains(a, b, ignoreCase?) / startsWith(a, b, ignoreCase?) / endsWith(a, b, ignoreCase?) / matches(a, pattern)`

**源文件：** `StringMatchValueSource.java`  
**用途：** 字符串包含/前缀/后缀/正则匹配  
**返回：** Boolean

| 参数 | 位置 | 类型约束 | 强转方式 | 说明 |
|------|------|----------|---------|------|
| `a` | 1 | **字符串（Objects.requireNonNull）** | `.toString()` | haystack 字符串；null → NullPointerException |
| `b` | 2 | **字符串（Objects.requireNonNull）** | `.toString()` | needle / prefix / pattern；null → NullPointerException |
| `ignoreCase` | 3 | 布尔值（松散） | `.toString()` | 仅 `contains/startsWith/endsWith` 支持 |

**实现细节：**
- `contains`: `StringUtils.contains()` 或 `containsIgnoreCase()`
- `startsWith`: `StringUtils.startsWith()` 或 `startsWithIgnoreCase()`
- `endsWith`: `StringUtils.endsWith()` 或 `endsWithIgnoreCase()`
- `matches`: `String.matches(pattern)` — 全量匹配（非局部匹配！），`pattern` 必须是合法 Java 正则
- Null 处理：`Objects.requireNonNull()` — 任一参数为 null 抛 `NullPointerException`
- 空串行为：`"".contains("")` → true；任意字符串 `startsWith("")` → true

**正确示例：**
```
✅ contains({{jobTitle}},'工程师')
✅ startsWith({{code}},'A',true)         // 忽略大小写
✅ matches({{phone}},'^1[3-9]\\d{9}$')  // 全量正则
✅ endsWith({{email}},'@qq.com',true)
```

**错误示例：**
```
❌ matches({{phone}},'^1[3-9]')         // 局部模式 → 匹配不到完整手机号（matches是全量匹配）
❌ contains({{a}},123)                  // 123 是 Long，toString() 得 "123" 实际能用（松散转换）
❌ matches({{x}},'[invalid')            // 非法正则 → PatternSyntaxException（未捕获）
```

**注意：** `matches` 是 Java `String.matches()` 全量正则（整个字符串匹配），不同于 `contains` 的子串查找。`^...$` 锚定通常可省略。

---

## 参数类型约束速查（强转 vs 松散）

**两种转换方式决定是否能传数值字面量：**

| 转换方式 | 行为 | 能否传整数字面量 | 涉及函数/参数 |
|---------|------|---------------|-------------|
| **强转** `(String) evaluate()` | 运行时必须是 String，否则 ClassCastException | **不能** | getByKey 全部参数、getListByKey json/key、getByIndex list/delimiter、containsAny listA/listB、equals a/b |
| **松散** `.toString()` | 任意类型转字符串，不报错 | **可以** | gt/gte/lt/lte/eq/neq、not、and/or 各条件、contains/startsWith/endsWith a/b |
| **parseInt()** 严格整数 | 读取时要求无引号整数；有引号直接 SyntaxError | **必须无引号** | getListByKey topN、getByIndex index |

---

## 报错类型与诊断矩阵

| 报错信息 | 根因 | 出现函数 | 修复方向 |
|---------|------|---------|---------|
| `Evaluate as String error: <expr>` | 整数/浮点字面量被强转 String 失败（ClassCastException Long/Double→String） | getByKey defaultValue、containsAny listB、equals b | 给对应参数加单引号 |
| `Expected integer instead of quoted string` | parseInt() 位置传了带引号的值 | getListByKey topN、getByIndex index | 去掉引号 |
| `RuntimeException: equals error: null str a/b!` | a 或 b 为 null（如无引号标识符查不到字段） | equals | 加引号或检查变量绑定 |
| `RuntimeException: containsAny error: null list a/b!` | listA 或 listB 为 null | containsAny | 检查变量绑定；裸数字加引号成字符串列表 |
| `IllegalArgumentException: get by key error: ` | getByKey key 不存在且无 defaultValue | getByKey | 加第3参数默认值 |
| `IllegalArgumentException: index out of range: N, size: M` | getByIndex 下标越界 | getByIndex/get | 检查列表长度或 index 值 |
| `IllegalArgumentException: value is not a list` | getListByKey key 对应的值不是数组 | getListByKey | 检查 JSON 结构，key 路径是否对应数组 |
| `IllegalArgumentException: not a bool value in and/or: X` | and/or 某参数求值后不是 "true"/"false" | and/or | 检查各参数是否真的返回 Boolean |
| `PatternSyntaxException` | matches 正则语法非法 | matches | 检查正则表达式语法 |
| `NullPointerException` | contains/startsWith/endsWith/matches 任一参数为 null | StringMatch 系列 | 加 isNotNull 前置检查 |

**报错完整链路（以 ClassCastException 为例）：**
```
ClassCastException: java.lang.Long cannot be cast to java.lang.String
  → RuntimeException: Evaluate as String error: getByKey({"min":30},'min',18)
    → FuncEvaluator.evaluateAsString()
      → SolrRecallAction 召回失败
        → ClientActionException: [SolrRecallAction] error(Recall error: Evaluate as String error: ...)
          → actuate 结果中 errorMsg 含 "Evaluate as String error:"
```

**识别特征：**
- 含 `Evaluate as String error:` + `com.zhaopin.dsl` → func 函数参数类型错误（强转失败）
- 含 `Expected integer instead of quoted string` → topN/index 位置误加引号
- 含 `not a bool value in and/or` → and/or 某条件分支返回了非布尔值

---

## 修复速查表

| 场景 | 错误写法 | 正确写法 |
|------|---------|---------|
| getByKey 默认值是数字 | `getByKey({{x}},'k',18)` | `getByKey({{x}},'k','18')` |
| getByKey key 无引号 | `getByKey({{x}},min,'18')` | `getByKey({{x}},'min','18')` |
| getByKey 无默认值 key 缺失 | `getByKey({{x}},'missing')` | `getByKey({{x}},'missing','')` |
| getListByKey topN 带引号 | `getListByKey({{x}},'k','5')` | `getListByKey({{x}},'k',5)` |
| getListByKey key 无引号 | `getListByKey({{x}},items)` | `getListByKey({{x}},'items')` |
| getByIndex/get index 带引号 | `get({{list}},'0')` | `get({{list}},0)` |
| containsAny 第2参数裸数字列表 | `containsAny({{a}},10,20,30)` | `containsAny({{a}},'10,20,30')` |
| containsAny 第1参数裸数字 | `containsAny(10,{{b}})` | `containsAny('10',{{b}})` |
| equals 参数无引号字符串 | `equals({{x}},AI)` | `equals({{x}},'AI')` |
| equals 参数是整数 | `equals({{x}},100)` | `equals({{x}},'100')` |
| and/or 参数不是布尔表达式 | `and({{flag}},'value')` | `and(equals({{flag}},'1'),equals({{x}},'v'))` |
| matches 局部匹配 | `matches({{phone}},'^1[3-9]')` | `matches({{phone}},'^1[3-9]\\d{9}$')` 或用 `contains` |
