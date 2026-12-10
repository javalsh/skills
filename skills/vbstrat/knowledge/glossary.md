# 领域术语表（Glossary）

> 目的：统一 vbstrat 领域内的中英术语，消除同义词漂移（如「合并节点」与「合并回基线」撞名歧义）。
> **双名规则：标识符一律使用英文原名（与代码/接口完全一致，不臆造）；文档与沟通使用「中文（English）」双名形式。**
> 生成/修改/沟通时凡本表已有的概念，必须用表内标识符；发现缺失或过时，更新本表（见文末维护建议）。

## 1. 顶层实体（Top-level Entities）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 显示策略 / 策略 | Human Strategy | `humanStrategy` / `HumanStrategyDefinitionDTO` | 一个业务的完整检索编排定义，含 `nodes[]`；`strategy get/upload` 的操作对象 |
| 策略补丁 | Strategy Patch | `patch=true` / `createHumanStrategyPatch` | 基于源策略派生的可编辑副本，带 `sourceHumanStrategyId/Version` 指回源；只存被改动的节点，**融合时按节点 + dsl `name` 整条覆盖**基线同名条目（不是字段级合并），所以改一路召回得先把基线那条 dsl 整条 copy 进来再改 |
| 融合策略 | Composite Strategy | `debug/compositeHumanStrategy` / `compositeStrategy.json` | 基线 + 补丁按 `layers` 叠出的完整策略（条目带 `layer`：0=基线、1=补丁）；编译/核对补丁搬得全不全都看它 |
| 基线 | Baseline | `BaselineDefinitionDTO` | 业务下的稳定线上版本入口；`humanStrategyVersionId.id` 即策略 id，可直接喂 `strategy get` |
| 业务类型 | Business Type | `businessType` | 如 `C_SEARCH`/`B_RECOMMEND`/`HOT_WORD`，全集见 business-types.md |
| 业务定义 | Business Definition | `businessDefinition` | 业务元信息，含关联 `graphId`；`graph --business` 内部先查它 |
| 流程图 | Graph | `graphDefinition` / `HumanGraphDTO` | 业务的节点拓扑（召回→合并→排序）；节点挂 `moduleId` |
| 模块 | Module | `moduleDefinition` | 流程图节点背后的执行单元定义（connection 连接串 / `idFieldNames` / configuration） |
| 预定义 | Predefined | `predefinedDefinition` | 可复用的 query 片段实体，三元组 `businessType+categoryId+name` 唯一定位 |
| 预定义分类 | Predefined Category | `predefinedCategory` / `categoryId` | 预定义的分组目录；创建预定义前先 `predefined categories` 选它 |

## 2. 策略节点与流程（Nodes & Flow）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 节点 | Graph Node | `nodes[].nodeId` | 策略里的执行步骤；补丁未覆盖的节点可能定义在业务流程图基础节点中 |
| 召回节点 | Recall Node | —（graph 中 module 类型区分） | 产出候选文档的节点，可带 `partitions[]` 分区 |
| 合并节点 | Merge Node | `mergeGraphNodeConfiguration`（惯例 `nodeId=30`，勿写死） | 召回后、排序前的多路归并节点；`strategy merge-node` 的操作对象 |
| 二次排序 / 二排 | Rerank | `rerank` | 合并后的重排序环节（exp4j 表达式，见 rerank-exp4j-expression.md） |
| 分区 | Partition | `partitions[].name` | 召回节点内按渠道/时间窗等切分的子集；合并侧按 `partitionNames` 引用，名称须对得上 |
| 空节点（完全禁用） | NULL Policy | `policyType: "NULL"` | 节点被禁用、无配置体；与「条件禁用」（加 condition）是两种方式 |
| 动态合并 | Dynamic Merge | `dynamic: true` | UU 动态合并，配置不在策略里，**勿本地修改** |
| 生效条件 | Condition | `condition.expression` | Human 表达式（可引用 `$request`/`$qu`），控制 item/节点是否生效 |

## 3. 合并配置（Merge Configuration）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 合并配置项 | Merge Configuration Item | `items[]`（`MergeConfigurationItem`） | 一条按条件生效的合并规则；新写入一律用 items 形态，不产出顶层旧字段 |
| 兜底项 | Fallback Item | items 中 `condition` 为空的那一项 | **有且只有一个**；参数化 `merge-node set` 只操作它。区分于 BACKSTOP 兜底组 |
| 合并策略类型 | Merge Type | `mergeType` | 可用仅 5 种：`SCORE_BASED` / `WEIGHT_BASED` / `PARTITION_BASED` / `PARTITION_GROUP_BASED` / `PARTITION_APPOINT_BASED`；禁用：`FUNCTION_BASED`（占位未实现，执行抛异常）、`CACHE_BASED`、`PARTITION_SCORE_BASED`（不在 merge 模块处理） |
| 节点权重 | Node Document Weights | `nodeDocumentWeights[{nodeId,weight}]` | `WEIGHT_BASED` 必填主排序依据；`SCORE_BASED` 下可选配作同分优先级 |
| 分区规则 | Partition Rules | `nodePartitionRules[]` | `PARTITION_*` 三型必填；含 `partitionNames`/`limit`/`maxLimit`/分区组归属 |
| 分区组 | Partition Group | `recallNodePartitionGroup` | 全集 3 值：`RECOMMEND`（保送组，主组必须存在）/ `GENERAL`（泛化组）/ `BACKSTOP`（兜底组，仅 APPOINT 型，尾部补位） |
| 保送组 | Recommend Group | `RECOMMEND` / `recommendGroup: true` | 蛇形混排的主组，配比必须含它 |
| 泛化组 | General Group | `GENERAL` | 与保送组按比例蛇形混排的补充组 |
| 兜底组 | Backstop Group | `BACKSTOP` / `backstopGroup` | 仅 `PARTITION_APPOINT_BASED`：主组量不足时尾部补位 |
| 分区组配比 | Partition Group Ratios | `nodePartitionGroupRules[{condition,nodePartitionGroupRatios[]}]` | GROUP/APPOINT 型可选；每条 ratios 必须含 RECOMMEND 比例 |
| 排重键 | Unique Key | `uniqueKey` | 按文档属性二次排重（收尾统一执行），如 `userId`/`ID`；可缺省 |
| 多路同召置顶 | Multi-source Priority | `multiSourcePriority` | 仅 `PARTITION_BASED` 生效 |
| 合并截断 | Merge Limit | item 顶层 `limit` | 合并后总条数截断；区分于分区规则里的 `limit`（GROUP/APPOINT 型 = 每轮 step）与 `maxLimit`（累计上限） |

## 4. DSL 三层与表达式引擎（DSL Layers & Expression Engines）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 元 DSL（a 层） | meta-dsl | `knowledge/meta-dsl/` | **agent 生成/保存/上传的语法**，JSON，塞进 `HumanStrategyDTO` 上传 |
| 查询 DSL（b 层） | query-dsl | `knowledge/query-dsl/` | meta 服务 `generateDsl` 拼装出的中间产物，YAML 示例 |
| 索引 DSL（c 层） | index-dsl | `solr-dsl` / `nebula-dsl` | 最终下发到引擎的原生语法（Solr / Nebula nGQL） |
| Human 表达式 | Human Expression | OGNL（见 query-expression-ognl.md） | `condition.expression` 用的引擎 |
| 二排表达式 | Rerank Expression | exp4j（见 rerank-exp4j-expression.md） | `rerank.expression` 用的引擎，与 OGNL 不是一套 |
| 函数查询 | Function Query | `script`(lang=func)（见 script-func-functionquery.md） | Solr FunctionQuery 函数，`getByKey` 第一参数必须单引号包裹模板变量 |
| 预定义引用语法 | predefined (syntax) | meta-dsl `predefined` 关键字 | 按 `categoryId+name+version` 引用预定义实体；语法关键字与实体是两个层面 |

## 5. 上下文参数与字段（Context & Fields）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 请求上下文 | Request Context | `$request.*` | 原始请求入参；`params` 解析时须带 `--business` |
| qu 变量 | QU Variable | `$qu.<varId>.*` | 查询理解产出的变量，来源 `@QuService`；`params --expr` 逐级下钻查证 |
| 类型定义 | Type Definition | `TypeDefinitionDTO` / `listTypeDefinition` | qu/request 字段类型的元数据来源，本地缓存于 `vbstrat/context/` |
| 召回 schema | Recall Schema | `fields --schema <name>` | 各召回源的字段结构，全集见 schema-types.md |
| 行为 / 用户行为 | User Behavior | `userView*` / `userDeliver*` / `userLike*` | 用户口语说「行为」时**就是指浏览 + 投递 + 正回这三类**，不含负反馈/收藏等其它交互；三类各有一组同构 qu 特征（城市分布、职类分布、二级标签、序列等），常按 7d/14d 成对出现 |
| 浏览 / 投递 / 正回 | View / Deliver / Like | `userView…` / `userDeliver…` / `userLike…` | 浏览 = C搜C推场景下浏览职位；投递 = **单投**（不含批投）；正回 = **正向回复**（沟通链路里「B发起+C正回」「C投B正回」的 C 侧动作），字段名用 `Like` 但语义不是收藏/点赞 |

## 6. 调试与执行（Debug & Actuation）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 策略调试执行 | Actuate | `vbstrat actuate` | 真实发请求看召回结果；数字策略 id 自动编译 |
| 预发 / 生产 | pre / prod | `--env pre|prod` | 两个执行环境；prod 有额外前置规则 |
| 线上请求取样 | Online Request | `vbstrat online-request` | 取线上真实请求写文件，免手编入参喂给 actuate |
| 召回语法分析 | Analyze Recall | `vbstrat analyze-recall` | 解读召回原生查询语法（结合 solr-dsl/nebula-dsl 知识库） |
| 召回差异对比 | Diff Recall | `vbstrat diff-recall` | 对比两次召回响应/编译 dsl 的差异 |

## 7. 身份与写操作（Identity & Write Guard）

| 中文名称 | 英文名称 | 标识符 | 说明 |
|----------|----------|--------|------|
| 操作身份 | Identity | `vbstrat/context/identity.json` | 登录后缓存的 `operatorId`/`username`/`erp` |
| 操作人 ID | Operator ID | `operatorId`（源 SSO `empId`） | 所有写接口必填，未登录写操作被硬拦截 |
| 统一登录 | SSO Login | `vbstrat login` / `INNER_AUTHENTICATION` | 主凭据来源；`loginName` 经 AES 加密成 `username` 头 |
| 两步上传协议 | Two-step Upload | 本地改 → 用户明确说"上传" → `--dry-run` → upload | 所有写操作的强制节奏；改完不自动上传 |
| 请求体回显 | Dry Run | `--dry-run` | 写操作先回显请求体给用户确认，不真发 |

## 8. 易混淆对照（Disambiguation）⚠️

| 术语 A | 术语 B | 一句话区分 |
|--------|--------|------------|
| 合并节点（merge-node） | 合并回基线（merge） | 前者是**策略内**多路召回的归并节点配置（`strategy merge-node`）；后者是把补丁改动合回基线的**平台工作流**（`vbstrat merge`，源码 merge-strategy.ts）。完全无关 |
| 策略（strategy） | 基线（baseline） | 基线是"哪个策略版本在线上作准"的指针实体；策略是内容本体。基线通过 `humanStrategyVersionId` 指向策略 |
| 补丁（patch） | 策略（strategy） | 补丁是策略的派生副本（`patch=true`），改动先落补丁，验证后合回 |
| 兜底项（fallback item） | 兜底组（BACKSTOP） | 兜底项 = items 里空条件的那一条规则（必有且唯一）；兜底组 = APPOINT 型里尾部补位的分区组。中文都叫"兜底"，层面不同 |
| item 顶层 `limit` | 分区规则 `limit` / `maxLimit` | 顶层 limit = 合并后总截断；分区 limit = 配额（GROUP/APPOINT 型语义变为每轮 step），maxLimit = 该分区累计上限 |
| `SCORE_BASED` + weights | `WEIGHT_BASED` | 前者按分排、weights 只做**同分**优先级；后者 weights 是主排序（权重高的节点整体先输出，不按分） |
| `PARTITION_GROUP_BASED` | `PARTITION_APPOINT_BASED` | GROUP 型**融合前**全量按分去重（重复归得分高者）；APPOINT 型**融合中**按分区先后去重（重复归先取到的分区），且主组 limit 严格 = 各分区 step 之和 |
| predefined（语法关键字） | predefined（平台实体） | meta-dsl 里的 `predefined` 是引用语法；`predefinedDefinition` 是被引用的平台实体 |
| `graph` 命令 | `listGraphDefinition` 接口 | CLI `graph` 走 `getBusinessDefinition→getGraphDefinition[→getModuleDefinition]` 链路；list 接口只是分页列全部流程图的备用查询 |
| `$request` | `$qu` | `$request` 是原始入参；`$qu` 是查询理解（QU 服务）加工后的变量 |
| 节点（node） | 模块（module） | 节点是流程图里的位置/编排单元；模块是节点背后的执行单元定义（连接串等），节点经 `moduleId` 关联模块 |
| 完全禁用（NULL） | 条件禁用（condition） | NULL 把节点整个置空；条件禁用保留配置、加 condition 控制何时不生效 |

## 9. 缩略语（Abbreviations）

| 缩写 | 全称 | 说明 |
|------|------|------|
| bt | businessType | 命令行参数里的业务类型简写 |
| qu | Query Understanding | 查询理解 |
| UU | —（动态合并来源系统） | `dynamic: true` 的合并配置托管方 |
| C推 / C搜 / B推 / B搜 | C_RECOMMEND / C_SEARCH / B_RECOMMEND / B_SEARCH | 中文口语 ↔ businessType 映射，识别不出就问用户 |
| 二排 | Rerank | 二次排序 |

## 维护建议

- **新增时机**：出现新领域实体/枚举值/易混淆命名（尤其中文同名英文不同名）时，随功能提交同步补表；
- **勘误时机**：发现代码标识符与表内不一致时，以代码为准修表；
- 英文名称/标识符必须与代码、接口实测一致，**禁止翻译发明**；可枚举集合（mergeType、分区组等）必须穷举不得用"等"省略。
