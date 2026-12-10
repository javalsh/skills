# nebula-dsl（c 层 / index-dsl 之 Nebula 实现）

> 三层 DSL 的 c 层之一（见 `knowledge/dsl-layers.md`）。query-dsl 在 actuator 执行时由 dsl-api 翻译成各 index server 的真实查询语法；面向 Nebula 图数据源时翻译为 **nebula-dsl（nGQL）**。
>
> **当前阶段 agent 不生成、不直接接触本层，仅保留知识占位与语法参考。** 本文只汇总 nGQL 的**查询语法**（不含 DDL/DML/DCL、索引维护、作业管理），源出 [NebulaGraph 3.8.0 官方手册 · 通用查询语句](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/7.general-query-statements/1.general-query-statements-overview/)。

## 定位

- 上游：`knowledge/query-dsl/query-dsl.md`（b 层，meta-dsl 拼装产物）
- 转换器：actuator 项目运行时调用 dsl-api，把 query-dsl 翻译成 nGQL 下发到 NebulaGraph
- 本层：Nebula 原生图查询语法（nGQL），本文只覆盖**查询**部分
- 相关：meta-dsl 顶层 `RecallDslBO` 有 `nebulaGrammarModel`（输出 `model` 字段）控制 Nebula 语法模式；`debugger-options.md` 的 `outputOriginalRequest: true` 可在响应里拿到最终下发的 nGQL 原文

## 约定

- **图空间**：所有查询前需 `USE <space_name>`；一个 space 内点由 Tag 定义、边由 Edge Type 定义，**强 Schema**。
- **点标识**：VID（vertex id），字符串或定长 int，`id(v)` 取当前点 VID。
- **边标识**：`src -> dst @ rank`（rank 缺省为 0），加上 Edge Type 才唯一。
- **两大语句族**：原生 nGQL（`GO`/`LOOKUP`/`FETCH`/`FIND PATH`/`GET SUBGRAPH`/`SHOW`）与 openCypher 兼容子集（`MATCH`/`UNWIND`/`WITH`/`OPTIONAL MATCH` 等）。**两族不能自由混用**：nGQL 用管道符 `|` 传结果，`MATCH` 用 `WITH` 传结果；`MATCH` 不能用管道，nGQL 不支持 `CREATE`/`MERGE` 等 openCypher 修改语句。
- **等值判断**：nGQL 用 `==`，不是 `=`（`=` 是赋值，如 `$var = ...`）。
- **求幂**：`pow(x, y)`，不用 `^`。
- **语句换行**：`\` + 换行；单条语句以 `;` 结尾。
- **属性访问**：`v.<TagName>.<prop>`（3.0+ 必须带 Tag）、`properties(v)`/`properties(edge)`；nGQL 里用引用符 `$^`（起点）/`$$`（终点），`$-` 引用管道上游列，`$var` 引用自定义变量。
- **YIELD 必带**：`GO`/`LOOKUP`/`FETCH`/`FIND PATH`/`GET SUBGRAPH` 都必须 `YIELD`；`MATCH` 用 `RETURN`。

## 查询语句一览

| 语句 | 用途 | 前置条件 | 是否原生 nGQL |
|---|---|---|---|
| `GO` | 从起点按边遍历，指定跳数/方向/边类型 | 无索引要求 | ✅ |
| `MATCH` | 图模式匹配（openCypher 语法） | 3.5+ 支持全表扫，但**强烈建议**先命中索引 | ❌（openCypher 子集） |
| `LOOKUP` | 走索引按属性查点/边、按 Tag/Edge Type 枚举 | **必须有索引** | ✅ |
| `FETCH` | 已知 VID/边端点，取属性 | 无索引要求 | ✅ |
| `FIND PATH` | 起点→终点的路径查找 | 无索引要求 | ✅ |
| `GET SUBGRAPH` | 从起点扩散 N 跳生成子图 | 无索引要求 | ✅ |
| `SHOW` | 查元数据（space/tag/edge/index/host…） | — | ✅ |

## GO — 图遍历

```text
GO [[<M> TO] <N> {STEP|STEPS}] FROM <vertex_list>
OVER <edge_type_list> [{REVERSELY | BIDIRECT}]
[ WHERE <conditions> ]
YIELD [DISTINCT] <return_list>
[{ SAMPLE <sample_list> | <limit_by_list_clause> }]
[| GROUP BY {<col_name> | <expression> | <position>} YIELD <col_name>]
[| ORDER BY <expression> [{ASC | DESC}]]
[| LIMIT [<offset>,] <number_rows>];
```

| 部分 | 说明 |
|---|---|
| `<N> STEPS` | 跳数，缺省 `1`；`0` 不检索任何边 |
| `<M> TO <N> STEPS` | 遍历 M~N 跳；`M=0` 等价 `M=1`（`0 TO 2` == `1 TO 2`） |
| `FROM <vertex_list>` | 一个或多个 VID，逗号分隔；也可 `$-.col` / `$var.col` 由上游传入 |
| `OVER <edge_type_list>` | 一个或多个 Edge Type，逗号分隔；`*` 表示所有 Edge Type |
| `REVERSELY` / `BIDIRECT` | 反向 / 双向；默认走出边。可用 `<edge_type>._type` 判方向：正=出，负=入 |
| `WHERE` | 起点/终点/边过滤，`AND/OR/NOT/XOR`；多 Edge Type 时不支持跨边对比 `WHERE e1.p > e2.p` |
| `YIELD` | **必填**；配合 `$^`/`$$`/`properties($^)`/`properties($$)`/`src(edge)`/`dst(edge)`/`type(edge)` 等取值 |
| `SAMPLE` / `<limit_by_list_clause>` | 每跳采样 / 逐跳限流 |
| `\| GROUP BY / ORDER BY / LIMIT` | 分组、排序、分页，必须放在管道之后 |

要点：

- 执行顺序是"先全跳遍历，再套 WHERE 过滤"；过滤条件写得再精细也不会剪枝到访问层。
- 属性无值返回 `NULL`。
- 复合查询用 `|` 传值到下一个子查询：`GO ... YIELD dst(edge) AS id | GO FROM $-.id OVER ...`；或者用 `$var = GO ...; GO FROM $var.id ...`。

典型例：

```text
# 直接邻居
GO FROM "player102" OVER serve YIELD dst(edge);

# 2 跳
GO 2 STEPS FROM "player102" OVER follow YIELD dst(edge);

# 1~2 跳
GO 1 TO 2 STEPS FROM "player100" OVER follow YIELD dst(edge) AS destination;

# 起点/终点属性 + 边属性过滤
GO FROM "player100", "player102" OVER serve
WHERE properties(edge).start_year > 1995
YIELD DISTINCT properties($$).name  AS team_name,
               properties(edge).start_year AS start_year,
               properties($^).name  AS player_name;

# 反向边
GO FROM "player100" OVER follow REVERSELY YIELD src(edge) AS destination;

# 所有边、双向
GO FROM "player102" OVER * BIDIRECT YIELD edge AS e;

# 子查询作起点
GO FROM "player100" OVER follow YIELD dst(edge) AS id |
GO FROM $-.id OVER serve WHERE properties($^).age > 20
YIELD properties($^).name AS Friend, properties($$).name AS Team;
```

## MATCH — 图模式匹配（openCypher 兼容子集）

```text
MATCH <pattern> [<clause_1>] RETURN <output> [<clause_2>];
```

- `<pattern>`：`(变量:Tag {prop:val})` 匹配点；`-[e:EdgeType {prop:val}]->` 匹配有向边；`--`/`<--`/`-->` 表示无向/入边/出边；多模式逗号分隔。
- `<clause_1>`：`WHERE` / `WITH` / `UNWIND` / `OPTIONAL MATCH` / 再嵌套 `MATCH`。
- `<output>`：返回列，`AS` 起别名。
- `<clause_2>`：`ORDER BY` / `LIMIT` / `SKIP`。
- 路径类型是 **trail**（点可重复，边不可重复）。

nGQL 相对 openCypher 的差异：

| 项 | openCypher | nGQL |
|---|---|---|
| 相等 | `=` | `==` |
| 属性引用 | `v.name` | `v.<Tag>.<prop>`（3.0+ 必须带 Tag） |
| 匹配点 ID | 无内建 | `WHERE id(v) == "..."` / `IN [ ... ]` |
| 边 rank | 无 | `@rank`（如 `[:serve@0 {...}]`） |
| 管道 | 无 | 仅 nGQL 有 `|`，`MATCH` 内改用 `WITH` |
| Label vs Tag | Label 是索引 | Tag 描述类型，非索引 |

常见模式：

```text
# 任意点前 3 条
MATCH (v) RETURN v LIMIT 3;

# Tag / 属性 / VID 过滤
MATCH (v:player) RETURN v;
MATCH (v:player {name:"Tim Duncan"}) RETURN v;
MATCH (v:player) WHERE v.player.name == "Tim Duncan" RETURN v;
MATCH (v) WHERE id(v) == 'player101' RETURN v;
MATCH (v) WHERE id(v) IN ["player100","player101"] RETURN v.player.name AS name;

# 多 Tag（AND）
MATCH (v:player:actor) RETURN v;

# 匹配连接：无向 / 有向
MATCH (v:player{name:"Tim Duncan"})--(v2:player) RETURN v2.player.name;
MATCH (v:player{name:"Tim Duncan"})-->(v2:player) RETURN v2.player.name;
MATCH (v:player{name:"Tim Duncan"})-->(v2)<--(v3) RETURN v3.player.name;

# 命名路径
MATCH p=(v:player{name:"Tim Duncan"})-->(v2) RETURN p;

# 匹配边 / 边 Type / 边属性
MATCH ()-[e:follow]->() RETURN e;
MATCH ()-[e:follow{degree:95}]->() RETURN e;
MATCH ()-[e:follow|:serve]->() RETURN e;   -- 多 Edge Type，首个冒号不可省

# 定长 / 变长路径
MATCH p=(v:player{name:"Tim Duncan"})-[e:follow*2]->(v2)   RETURN DISTINCT v2;
MATCH p=(v:player{name:"Tim Duncan"})-[e:follow*1..3]->(v2) RETURN DISTINCT v2;
MATCH p=(v:player{name:"Tim Duncan"})-[e:follow*]->(v2)     RETURN v2;   -- 默认 1..∞（有 OOM 风险）
# 变长时 e 是**边列表**，过滤要用 ALL(e_ IN e WHERE e_.degree > 0) 或 e[0].degree

# 最短路径
MATCH p = allShortestPaths((a:player{name:"Tim Duncan"})-[*..5]-(b:player{name:"Tony Parker"})) RETURN p;
MATCH p = shortestPath   ((a:player{name:"Tim Duncan"})-[*..5]-(b:player{name:"Tony Parker"})) RETURN p;

# 多 MATCH（AND 语义，各自 WHERE）
MATCH (m)-[]->(n) WHERE id(m)=="player100"
MATCH (n)-[]->(l) WHERE id(n)=="player125"
RETURN id(m), id(n), id(l);
```

约束/坑：

- 3.5.0 起支持全表扫，但**尽量走索引 + 过滤条件**，否则 OOM。
- 不能查悬挂边。
- 变长匹配里的 `e` 是列表，不能直接 `e.degree`。
- 定长/变长里的 `e` 别名**不能在其他模式里再引用**。
- 性能敏感场景优先用 `GO`/`LOOKUP`/`FETCH` + 管道。

## LOOKUP — 按索引查点/边

```text
LOOKUP ON {<tag_name> | <edge_type>}
[WHERE <expression> [AND <expression> ...]]
YIELD [DISTINCT] <return_list> [AS <alias>]
[<clause>];
```

前提：Tag / Edge Type 或其属性上**必须有可用索引**（新建索引后需 `REBUILD ... INDEX` 生效）。

`WHERE` 限制：

- 不支持 `$-` / `$^`；
- 关系式两侧不能都是字段名（`tagA.p1 > tagA.p2` ❌）；
- 不支持嵌套 AliasProp、`XOR`、除 `STARTS WITH` 外的字符串操作、过滤 `rank()`、图模式；
- 支持 `AND`/`OR` 拼接。

典型：

```text
# 属性等值 → 点 VID
LOOKUP ON player WHERE player.name == "Tony Parker" YIELD id(vertex);

# 组合过滤
LOOKUP ON player
WHERE player.name STARTS WITH "B" AND player.age IN [22,30]
YIELD properties(vertex).name, properties(vertex).age;

# 边索引
LOOKUP ON follow WHERE follow.degree == 90 YIELD edge AS e;

# 枚举 Tag / Edge Type 下的所有点 / 边（需要 Tag/Edge 上的索引）
LOOKUP ON player YIELD id(vertex);
LOOKUP ON follow YIELD edge AS e;

# 计数
LOOKUP ON player YIELD id(vertex) | YIELD COUNT(*) AS n;

# 与 GO 组合
LOOKUP ON player WHERE player.name == "Kobe Bryant"
YIELD id(vertex) AS VertexID, properties(vertex).name AS name |
GO FROM $-.VertexID OVER serve
YIELD $-.name, properties(edge).start_year, properties(edge).end_year, properties($$).name;
```

## FETCH — 按 ID 取属性

```text
# 取点
FETCH PROP ON {<tag_name>[, <tag_name> ...] | *}
<vid> [, <vid> ...]
YIELD [DISTINCT] <return_list> [AS <alias>];

# 取边
FETCH PROP ON <edge_type> <src_vid> -> <dst_vid>[@<rank>] [, <src_vid> -> <dst_vid> ...]
YIELD <output>;
```

| 项 | 说明 |
|---|---|
| `*` | 当前 space 下所有 Tag |
| `@rank` | 缺省 `0`；`(src, dst, edge_type, rank)` 四元组才唯一 |
| 多 Tag / 多点 | 逗号并列；`FETCH PROP ON player, t1 "player100", "player103" YIELD vertex AS v;` |
| 组合 | 常与 `GO` 用 `|` 或 `$var` 组合：`GO ... YIELD src(edge) AS s, dst(edge) AS d | FETCH PROP ON follow $-.s -> $-.d YIELD properties(edge).degree;` |

## FIND PATH — 路径查找

```text
FIND { SHORTEST | ALL | NOLOOP } PATH [WITH PROP]
FROM <vertex_id_list> TO <vertex_id_list>
OVER <edge_type_list> [REVERSELY | BIDIRECT]
[<WHERE clause>] [UPTO <N> STEPS]
YIELD path AS <alias>
[| ORDER BY $-.path] [| LIMIT <M>];
```

| 关键字 | 含义 |
|---|---|
| `SHORTEST` / `ALL` / `NOLOOP` | 最短 / 所有 / 无环 |
| `WITH PROP` | 附带点/边属性输出（否则只出 ID/类型） |
| `UPTO <N> STEPS` | 最大跳数，默认 `5` |
| `OVER *` | 所有 Edge Type |
| `WHERE` | **只能过滤边属性**，不支持点属性、不支持函数 |
| `FROM / TO` | 支持 `$-` 与 `$var` |

路径类型 = **trail**（点可重复，边不可重复）。多起点 × 多终点会返回所有组合。

```text
FIND SHORTEST PATH FROM "player102" TO "team204" OVER * YIELD path AS p;
FIND SHORTEST PATH WITH PROP FROM "team204" TO "player100" OVER * REVERSELY YIELD path AS p;
FIND ALL   PATH FROM "player100" TO "team204" OVER *
  WHERE follow.degree IS EMPTY OR follow.degree >= 0 YIELD path AS p;
FIND NOLOOP PATH FROM "player100" TO "team204" OVER * YIELD path AS p;
```

## GET SUBGRAPH — 子图抽取

```text
GET SUBGRAPH [WITH PROP] [<step_count> STEPS] FROM {<vid>, <vid> ...}
[{IN | OUT | BOTH} <edge_type>, <edge_type> ...]
[WHERE <expression> [AND <expression> ...]]
YIELD [VERTICES AS <vertex_alias>] [, EDGES AS <edge_alias>];
```

| 项 | 说明 |
|---|---|
| `<step_count>` | 从起点开始 `0~step_count` 跳，默认 `1`；必须非负整数 |
| `IN` / `OUT` / `BOTH` | 边方向，默认 `BOTH` |
| `WITH PROP` | 输出点/边属性 |
| `WHERE` 限制 | 仅 `AND`；只能过滤**目标点**（`$$.tag.prop`）与边属性（`edge_type.prop`）；不支持聚合/Schema/条件/谓词/geo/自定义函数 |
| `YIELD` | 至少一个，`VERTICES`/`EDGES` 必须起别名 |

要点：

- 检索路径类型 = **trail**（点可重复、边不可重复）。
- 结果会**多返回一跳**用来展示子图完整性（起点邻域外一层）；只要点/路径时改用 `MATCH` 或 `GO`。
- 如果扩不到更多点会**提前停止**、不会填空。

```text
GET SUBGRAPH 1 STEPS FROM "player101" YIELD VERTICES AS nodes, EDGES AS rels;
GET SUBGRAPH 1 STEPS FROM "player101" IN  follow YIELD VERTICES AS nodes, EDGES AS rels;
GET SUBGRAPH WITH PROP 1 STEPS FROM "player101" OUT serve
  YIELD VERTICES AS nodes, EDGES AS rels;
GET SUBGRAPH WITH PROP 2 STEPS FROM "player101"
  WHERE follow.degree > 90 AND $$.player.age > 30
  YIELD VERTICES AS nodes, EDGES AS rels;
```

## SHOW — 元数据查询

只列查询元数据用的常用形式（不含 DDL/权限/作业管理）：

| 语句 | 用途 |
|---|---|
| `SHOW SPACES` | 列所有 space |
| `SHOW CREATE SPACE <space>` | space 定义 |
| `SHOW TAGS` / `SHOW EDGES` | 当前 space 的 Tag / Edge Type 列表 |
| `SHOW CREATE {TAG <t> \| EDGE <e>}` | Tag/Edge Type 定义 |
| `SHOW {TAG \| EDGE} INDEXES` | 索引列表 |
| `SHOW {TAG \| EDGE} INDEX STATUS` | 重建索引作业状态 |
| `SHOW HOSTS [GRAPH \| STORAGE \| META]` | 主机与版本 |
| `SHOW PARTS [<part_id>]` | 分片信息 |
| `SHOW STATS` | 最近 `STATS` 作业统计（点/边计数等） |
| `SHOW SESSIONS` / `SHOW SESSION <id>` | 会话 |
| `SHOW [ALL] QUERIES` | 当前 session / 全局正在执行的查询 |
| `SHOW ROLES IN <space>` / `SHOW USERS` | 权限元数据 |
| `SHOW CHARSET` / `SHOW COLLATION` | 字符集 / 排序规则 |
| `SHOW META LEADER` | Meta 集群 leader |
| `SHOW SNAPSHOTS` | 快照 |

## 通用子句与操作符

| 子句 | 适用 | 用途 |
|---|---|---|
| `WHERE` | `GO`/`MATCH`/`LOOKUP`/`FIND PATH`/`GET SUBGRAPH` | 过滤，各语句有各自限制（见上） |
| `YIELD [DISTINCT] ... [AS ...]` | 除 `MATCH`/`SHOW` 外**必填** | 定义返回列 |
| `RETURN ... [AS ...]` | 仅 `MATCH` | 定义返回列 |
| `WITH ... [WHERE] [ORDER BY] [SKIP] [LIMIT]` | 仅 `MATCH` 内 | 中间投影 / 过滤 / 传值到下段 |
| `UNWIND <list> AS <var>` | 仅 `MATCH` 内 | 列表展开为多行 |
| `OPTIONAL MATCH` | 仅 `MATCH` 内 | 允许模式不命中（返回 `NULL`） |
| `GROUP BY ... YIELD ...` | `GO ...`` 之后 `\|` 之下 | 分组 |
| `ORDER BY <expr> [ASC\|DESC]` | 管道之后 或 `MATCH` 尾 | 排序（无 ORDER BY 时结果顺序不定） |
| `LIMIT [<offset>,] <n>` / `OFFSET <n> LIMIT <n>` | 管道之后 或 `MATCH` 尾 | 分页 |
| `SAMPLE <sample_list>` | `GO` | 每跳抽样 |

组合 / 变量：

| 语法 | 说明 |
|---|---|
| `\|` | nGQL 管道，把上游结果流到下一个语句 |
| `$-.col` | 引用管道**上一段**的列（在 `MATCH` 中不可用） |
| `$var = <stmt>; <stmt using $var.col>;` | 自定义变量（会话/语句级），跨段引用 |
| `$^` / `$$` | `GO` 里的起点 / 终点 |
| `$^.<Tag>.<prop>` / `$$.<Tag>.<prop>` | 起点/终点属性（旧写法，推荐用 `properties()`）|

常用函数（查询常用）：

| 函数 | 说明 |
|---|---|
| `id(v)` | 点 VID |
| `type(edge)` | 边类型名；`<edge_type>._type` 可判方向（负=反向） |
| `src(edge)` / `dst(edge)` / `rank(edge)` | 边端点 / rank |
| `properties(v)` / `properties(edge)` / `properties($^)` / `properties($$)` | 属性 map；可 `.<name>` 取单个 |
| `keys(properties(x))` | 属性名列表 |
| `tags(v)` / `labels(v)` | 点的 Tag 列表 |
| `count()` / `collect()` / `collect_set()` / `sum()` / `avg()` / `min()` / `max()` | 聚合 |
| `shortestPath()` / `allShortestPaths()` | `MATCH` 内的最短路径包装 |
| `pow(x,y)` | 幂运算（替代 `^`） |

## 与 query-dsl 的关系（待补充）

- 目前**尚未整理** query-dsl 各算子 → nGQL 的映射表；本框架 agent 也不生成 nGQL。
- `NebulaGrammarModelEnum`（meta-dsl `model` 字段）各模式的语义待补充。
- 若排查"某个 meta-dsl / query-dsl 节点最终跑什么 nGQL"，打开 `debugger-options.md` 中的 `outputOriginalRequest: true`，从 debug 响应里拿 `originalRequest` 原文对照本文语法定位。

## 参考

- [nGQL 概览](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/1.nGQL-overview/1.overview/)
- [通用查询语句](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/7.general-query-statements/1.general-query-statements-overview/)
- [GO](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/7.general-query-statements/3.go/) · [MATCH](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/7.general-query-statements/2.match/) · [LOOKUP](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/7.general-query-statements/5.lookup/) · [FETCH](https://docs.nebula-graph.com.cn/3.8.0/3.ngql-guide/7.general-query-statements/4.fetch/)
- FIND PATH / GET SUBGRAPH（3.8.0 页面偶有失效，可对照 3.3+ 版本文档）
