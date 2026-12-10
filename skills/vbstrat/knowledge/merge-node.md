# 合并节点（merge-node）配置知识

> 合并节点 = 流程图中召回之后、排序之前的多路归并节点，配置体为节点 `configuration.mergeGraphNodeConfiguration`。
> 本文是 AI 生成/修改合并节点配置的查证依据。源码级细节见《merge功能配置与策略分析.md》。
> 注意与「合并回基线」（`vbstrat merge`，平台工作流）区分：本文说的是**策略内 nodeId=30 那个节点的配置**。

## 1. 节点定位

- 惯例 `nodeId=30`（实测 168 个策略中 155 个如此），但**不要写死**：以「configuration 里含 `mergeGraphNodeConfiguration` 的节点」为准；
- `policyType: "NULL"` = 节点被禁用（无配置体）；`dynamic: true` + 空 `items` = UU 动态合并（配置不在策略里，勿本地修改）。

## 2. 配置模型速查

```jsonc
// nodes[] 中的合并节点
{
  "nodeId": 30,
  "policyType": "CUSTOMIZED",
  "configuration": {
    "mergeGraphNodeConfiguration": {
      "uniqueKey": "ID",          // 按文档属性二次排重（收尾统一执行）；可缺省
      "dynamic": false,            // true=UU 动态合并（勿本地改）
      "items": [ { /* MergeConfigurationItem，见下 */ } ]
    }
  }
}
```

`items[]` 每项（`MergeConfigurationItem`）：

| 字段 | 类型 | 说明 |
|---|---|---|
| `condition` | `{expression}` | 生效条件（Human 表达式，可引用 `$request`/`$qu`）；**空条件 = 兜底项**，items 必须有且只有一个兜底项，条件不得重复 |
| `mergeType` | enum | 合并策略类型（见第 3 节，只允许 5 种） |
| `nodeDocumentWeights` | `[{nodeId, weight}]` | 仅 `WEIGHT_BASED` 必填（`SCORE_BASED` 可选配作同分优先级）；nodeId 应是召回节点（含业务流程图基础节点） |
| `nodePartitionRules` | `[{partitionNames[], limit, maxLimit, recallNodePartitionGroup, recommendGroup, backstopGroup}]` | `PARTITION_*` 三型必填；分区名须与召回节点 `partitions[].name` 对得上 |
| `nodePartitionGroupRules` | `[{condition, nodePartitionGroupRatios[]}]` | 分区组配比（GROUP/APPOINT 型可选）；每条 ratios 必须含保送组（RECOMMEND）比例 |
| `multiSourcePriority` | boolean | 仅 `PARTITION_BASED` 生效：多路同召的文档置顶 |
| `limit` | int | 合并后截断条数 |

分区组 `recallNodePartitionGroup` 取值：`RECOMMEND`（保送，主组，必须存在）/ `GENERAL`（泛化）/ `BACKSTOP`（兜底，仅 APPOINT 型用，尾部补位）。

**旧形态兼容**：早期配置把 `mergeType` 等字段直接放在 `mergeGraphNodeConfiguration` 顶层（无 items）——只读理解即可，**新写入一律用 items 单项形态**，不要产出顶层旧字段。

## 3. mergeType 选型决策树（只允许 5 种）

| 场景 | 选型 | 必配字段 |
|---|---|---|
| 各路召回分数可比、纯按分融合（**缺省选它**） | `SCORE_BASED` | 无（可选 weights 作同分优先级） |
| 明确某路整体优先于另一路（权重高的节点先输出，不按分排） | `WEIGHT_BASED` | `nodeDocumentWeights` |
| 按分区（渠道/时间窗）控配额与顺序 | `PARTITION_BASED` | `nodePartitionRules`（只需 partitionNames+limit） |
| 保送:泛化按比例蛇形混排（融合前全量按分去重） | `PARTITION_GROUP_BASED` | `nodePartitionRules`（含组、limit=每轮step、maxLimit=累计上限）+ 可选 `nodePartitionGroupRules` |
| 保送量硬约束 + 兜底补量（融合中按分区先后去重） | `PARTITION_APPOINT_BASED` | 同上 + 可配 `backstopGroup` 兜底组 |

**禁止**：`FUNCTION_BASED`（actuator 占位未实现，执行抛异常）、`CACHE_BASED`/`PARTITION_SCORE_BASED`（不在 merge 模块处理）。

两种蛇形融合的本质区别：GROUP 型**融合前**全量 ID 去重（重复归得分高者）；APPOINT 型**融合中**按分区先后去重（重复归先取到的分区，不占名额）且主组 limit 严格 = 各分区 step 之和。

> **🔴 PARTITION_* 型前置依赖：召回节点必须先配 `partitions`**。merge 侧的 `partitionNames` 只是引用，**分区定义在召回 DSL 里**（与 dsl 同层，`partitions: [{ beginScore, endScore, name, title }]`），详见 `knowledge/meta-dsl.md` 的 partitions 章节。没有召回侧的分区，merge 侧的 `nodePartitionRules` 无法生效。

## 4. 配置约束（写前自查，`strategy merge-node validate` 会校验）

1. items 非空时**有且只有一个**空条件兜底项；条件表达式不得重复；
2. mergeType 必须 ∈ 5 种可用值；
3. 字段依赖：WEIGHT_BASED→weights 非空；PARTITION_*→partitionRules 非空且每条 partitionNames 非空；
4. GROUP/APPOINT 型必须存在保送组规则（`recommendGroup=true` 或组=RECOMMEND）；配了 groupRules 则每条 ratios 必须含 RECOMMEND 比例；
5. weights 的 nodeId 应是召回节点；不在本策略补丁中时为 WARN（补丁未覆盖的节点可能定义在业务流程图基础节点中，如 4442 引用 nodeId=4，用 `vbstrat graph --business <bt>` 核实）；
6. **🔴 分区名必须与上游召回节点 `partitions[].name` 完全一致，且召回节点必须已配置 `partitions`**（merge 侧的 `partitionNames` 只是引用，分区本体在召回 DSL 里定义）。不一致或召回侧缺失分区时 merge 无法正确融合。

### 修改命令速查（`strategy merge-node set`，只写本地 + 写前强制校验）

- 参数化（只操作兜底单 item）：`--merge-type <5种之一>`、`--weights "1:100,2:1"`、`--partition-rule "组:分区1/分区2:limit[~maxLimit]"`（组 = RECOMMEND/GENERAL/BACKSTOP/NONE，可重复传、整体替换）、`--unique-key <k|none>`、`--limit <n|none>`、`--multi-source-priority <true|false>`；
- 文件整体替换：`--file merge.json`（`mergeGraphNodeConfiguration` 完整对象，复杂 items/分区组配比场景用）；可先 `validate --file` 预检；
- 类型切换时自动清理不相干字段（如切 WEIGHT_BASED 会删 partitionRules）；旧字段形态自动迁移为 items 单项；校验有 ERROR 不落盘；NULL/dynamic 节点、非合并节点拒绝写。

## 5. 实测业务惯例（168 个线上策略，2026-07）

| 业务 | mergeType 惯例 | uniqueKey 惯例 |
|---|---|---|
| B运营 / C运营 | SCORE_BASED | B系=`userId`，C系缺省 |
| C搜 | WEIGHT_BASED（如 `[1:10, 2:100, 3:1, 4:1]`） | 缺省 |
| B搜 | WEIGHT_BASED / SCORE_BASED | `userId` |
| B推 | SCORE_BASED+weights / PARTITION_BASED（时间窗分区） | `userId` |
| C推主链路 | PARTITION_APPOINT_BASED（RECOMMEND+GENERAL+BACKSTOP） | 缺省 |
| HOT_WORD / XC / C_SEO | PARTITION_GROUP_BASED / SCORE_BASED | `ID` |

## 6. 完整示例

**① SCORE_BASED 最简（最常见）**

```json
{ "uniqueKey": "userId", "items": [ { "mergeType": "SCORE_BASED" } ] }
```

**② WEIGHT_BASED 权重（C搜 4442 实例）**

```json
{ "items": [ {
  "mergeType": "WEIGHT_BASED",
  "nodeDocumentWeights": [
    { "nodeId": 1, "weight": 10 }, { "nodeId": 2, "weight": 100 },
    { "nodeId": 3, "weight": 1 },  { "nodeId": 4, "weight": 1 } ]
} ] }
```

**③ PARTITION_GROUP_BASED 双限（HOT_WORD 7746 实例）**

```json
{ "uniqueKey": "ID", "items": [ {
  "mergeType": "PARTITION_GROUP_BASED",
  "nodePartitionRules": [
    { "partitionNames": ["3A"], "limit": 3, "maxLimit": 10,
      "recallNodePartitionGroup": "RECOMMEND", "recommendGroup": true } ]
} ] }
```

**④ PARTITION_GROUP_BASED 多分区蛇形融合（如「新增分区A、分区B，按 30:20 蛇形融合」）**

> **前置步骤**：必须先在召回节点的 DSL 中配置 `partitions`（与 dsl 同层），定义分区名和分数区间。merge 侧的 `partitionNames` 只是引用这里的 `name`。

```json
// 召回 DSL 侧（与 dsl 同层，meta-dsl 的 partitions 节点）
"partitions": [
  { "beginScore": 0, "endScore": 9999, "name": "分区A", "title": "保送分区" },
  { "beginScore": 0, "endScore": 9999, "name": "分区B", "title": "泛化分区" }
]

// merge 侧（引用上述分区名，30:20 蛇形）
{ "uniqueKey": "ID", "items": [ {
  "mergeType": "PARTITION_GROUP_BASED",
  "nodePartitionRules": [
    { "partitionNames": ["分区A"], "limit": 30, "maxLimit": 200,
      "recallNodePartitionGroup": "RECOMMEND", "recommendGroup": true },
    { "partitionNames": ["分区B"], "limit": 20, "maxLimit": 200,
      "recallNodePartitionGroup": "GENERAL" }
  ]
} ] }
```

对应 CLI 参数化命令（不需要手写 JSON）：

```bash
vbstrat strategy merge-node set --id <策略id> --merge-type PARTITION_GROUP_BASED \
  --partition-rule "RECOMMEND:分区A:30~200" --partition-rule "GENERAL:分区B:20~200"
```

> 语法 `组:分区名:limit[~maxLimit]`，组 = RECOMMEND（保送）/ GENERAL（泛化）/ BACKSTOP（兜底）/ NONE（不分组）。分区名必须与上游召回节点 `partitions[].name` 一致。
