# 策略总结（生成 HTML 说明文档）

> 将智联策略平台中的策略（strategy.json）转换为可读性强的「总结.html」的完整流程与规范。
> **核心目标**：生成一份研发、产品、测试都能看懂的 HTML 文档，无需理解 meta-dsl 语法即可掌握策略实现逻辑。

---

## 〇、补丁策略：必须先融合基线再分析（⚠️ 最高优先级）

**判据**：strategy.json 顶层有 `"patch": true` 或有 `sourceHumanStrategyId` 字段 → 这是补丁策略。

补丁策略 **只存被改动的残缺节点**，直接分析会漏掉大量逻辑。

### 融合步骤

1. **定位基线**：策略顶层的 `versionIds` 是 `[{基线id, version}, {补丁id, version}]` 数组，第一项就是基线策略 ID
2. **下载基线**：`vbstrat strategy get --id <基线id>`
3. **调用融合**：`vbstrat strategy composite --id <补丁id>`（调 `debug/compositeHumanStrategy`，落盘 `compositeStrategy.json`）
4. **分析对象**：补丁策略 → `compositeStrategy.json` 的 `humanStrategy.nodes`；普通策略 → `strategy.json` 的 `humanStrategy.nodes`

### 分析时的关键差异

| 项目 | 普通策略 | 补丁策略 |
|------|---------|--------|
| 分析对象 | strategy.json 的 humanStrategy.nodes | **compositeStrategy.json** 的 humanStrategy.nodes |
| 节点来源 | 全部来自 strategy.json | 融合基线 + 补丁，补丁层覆盖同名节点 |
| layer 标记 | 无 | 融合后每条 dsl 节点带 `layer: 0`（基线）/ `layer: 1`（补丁） |

### 总结文档中的标注

- 「本策略为**补丁策略**，基于基线策略 [<基线id>](策略平台url) 叠加修改」
- 用 `layer: 1` 标记的召回路径／修改节点在表格中加 ⚡ 标识

---

## 一、触发词

用户说以下任一表述，即触发本能力：

- "总结一下策略 {ID}"
- "生成策略 {ID} 的说明文档"
- "帮我分析策略 {ID}"
- "把策略 {ID} 的实现逻辑整理出来"

---

## 二、执行流程（6 步）

```
Step 1: 下载策略
  └─ vbstrat strategy get --id <ID>
     判断：顶层有 patch:true 或 sourceHumanStrategyId？
       ├─ 是 → Step 2（补丁流程）
       └─ 否 → Step 3（直接分析 strategy.json）

Step 2: 补丁融合（仅补丁策略）
  └─ 读 versionIds[0] 取基线 id（若无 versionIds，strategy-summary.mjs 会自动注入）
  └─ vbstrat strategy get --id <基线id>
  └─ vbstrat strategy composite --id <补丁id>   ← 调 debug/compositeHumanStrategy 融合，落盘 compositeStrategy.json
  └─ 分析对象 = compositeStrategy.json 的 humanStrategy.nodes

Step 2.5: 🔴 运行预计算脚本（⚠️ 必做，不可跳过）
  └─ node scripts/strategy-summary.mjs <策略ID>
      脚本自动：注入 versionIds（补丁）→ 读策略（补丁优先 compositeStrategy.json）→ 遍历全部节点 →
      递归解析所有预定义提取 fieldName（含 distance/geo 等查询类型）→ 提取 fq/q/rerank/select/sort/partition →
      输出 summary.json 到策略目录
  └─ ⚠️ 此脚本把机械性工作（逐文件读预定义、递归解析 fieldName、解析 rerank.features 对象形式）前置完成

Step 3: 🔴 运行 HTML 生成脚本（⚠️ 必做，不可跳过）
  └─ node scripts/strategy-html.mjs <策略ID>
      脚本自动读取 summary.json + feature-report.json → 生成完整 HTML（含全部表格、Mermaid 图、CSS、侧边栏、特征列表）
      输出: {策略ID}-v{版本号}-{YYYYMMDD}-总结.html
  └─ ⚠️ 此脚本直接生成完整 HTML 文件，AI 无需手写 HTML，只需运行命令即可。
      跳过此步骤手写 HTML 会导致生成速度极慢（AI 逐行输出 500+ 行 HTML）。

Step 4: 提取特征列表（通过 getExpressionVariables 接口）
  └─ 运行 `node scripts/extract-features.mjs <策略ID> --schema <code1,code2,...>`
       接口：POST {metaServer}/humanStrategyDefinition/getExpressionVariables { "id": <策略ID> }
       返回 variableNames[] 含三类前缀：$qu. → QU 特征、$recall. → Solr 字段、$request. → 入参（不纳入特征）
  └─ QU 特征：按顶层 varId 去重
  └─ Solr 特征：解析 $recall. 条目提取字段名
  └─ 产出 `feature-report.json`

Step 5: 生成 HTML 并落盘
  └─ 🔴 **运行 HTML 生成脚本（⚠️ 必做，不可跳过）**：
     `node scripts/strategy-html.mjs <策略ID>`
     脚本自动读取 summary.json + feature-report.json → 生成完整 HTML 文件
  └─ 🔴 **文件名格式（硬性规则）**：`{策略ID}-v{版本号}-{YYYYMMDD}-总结.html`
       - 版本号取 strategy.json 的 `version` 字段（补丁也用补丁自身的 version）
       - 日期取生成当天的日期，格式 YYYYMMDD（如 20260811）
       - 示例：`7829-v8-20260811-总结.html`
  └─ ⚠️ 此脚本直接生成完整 HTML，AI 只需执行命令 + 告知文件路径即可。
      跳过此步骤手写 HTML 会导致生成速度极慢（AI 逐行输出 500+ 行 HTML）。
```

---

## 三、输出

1. 告知用户 HTML 已生成，给出文件路径
2. 展示策略平台链接（`strategyConsoleUrl`）
3. 如果是补丁，说明已基于 `compositeStrategy.json` 分析，标注 ⚡ 补丁覆盖节点
4. 提示："可在浏览器中打开 HTML 查看，支持侧边栏导航和 Mermaid 流程图"

---

## 四、关键规则

- **HTML 是唯一产物**，不单独产出 MD 文件。HTML 由 `strategy-html.mjs` 脚本自动生成
- **🔴 必须先跑预计算脚本**：生成 HTML 前必须执行 `node scripts/strategy-summary.mjs <策略ID>`。脚本会自动：注入 versionIds（补丁）、递归解析所有预定义提取 fieldName（含 distance/geo 等查询类型）、解析 rerank.features（对象形式）。跳过此步骤直接手写 HTML 会导致速度极慢且容易漏字段。
- **🔴 HTML 由脚本生成，禁止 AI 手写**：运行 `node scripts/strategy-html.mjs <策略ID>` 直接生成完整 HTML 文件。AI 只需执行命令 + 告知文件路径。手写 HTML 会消耗大量 token 且速度极慢。
- **HTML 顶部必含信息**：概述卡片必须包含**策略编号**（数字 ID）、**版本号**（来自 strategy.json 的 `version` 字段）、**生成日期时间**（格式 `YYYY-MM-DD HH:mm:ss`）、业务线、一句话总结。补丁策略额外标注基线信息
- **补丁策略绝不直接分析**：必须先 `strategy composite` 融合，否则漏掉基线大量逻辑
- **预定义必须全部解析**：fq/q 中的 predefined 引用要下载并展开分析
- **流程图按实际生成**：1 个召回节点就 1 张图，5 个召回节点就 5 张图 + 整体流程
- **HTML 单文件自包含**：CSS 内联、Mermaid 走 CDN，不需要装任何依赖就能在浏览器打开
- **术语用业务友好语言**：match→关键词模糊匹配、filter→硬性筛选条件、rerank→二次排序加分等（见本章第五节术语映射表）
- **补丁 layer 标记**：融合后 layer:1 的节点/召回路径在表格中加 ⚡ 标识
- **文件命名**：🔴 `{策略ID}-v{版本号}-{YYYYMMDD}-总结.html`（如 `7829-v8-20260811-总结.html`），放在策略目录下（`vbstrat/strategies/{bt}/{id}/`）。**版本号取自 strategy.json 的 `version` 字段，日期取生成当天的 YYYYMMDD。禁止生成不带版本号和日期的文件名（如 `7829-总结.html`）。**
- **表格自适应**：`table { table-layout: auto }` 让浏览器按内容自动分配列宽；`th,td { white-space: nowrap }` 防止短列（如 `#`、`筛选项`）内换行；仅 `th:last-child, td:last-child { white-space: normal }` 允许最后一列（备注/说明）自然换行。禁止用 `word-break: break-word` 否则会强制换行。主内容区 `max-width: 1200px` 给表格更多空间
- **fq/q 不画进 Mermaid**：召回节点内部流程图中，fq 和 q 各用一个概括节点（如 `"fq 筛选（22项）"`）表示即可，不要把每个 fq/q 项画成独立 Mermaid 节点。详细内容交给下方的 fq 表格 / q 表格展示
- **q 表格必须有**：即使节点无 q（关键词搜索），也要生成 q 表格并标注"本节点无 q"，不能跳过
- **rerank expression 必须有**：每个召回节点的 rerank 部分必须交代 expression 字段：
  - 有值 → 展示原始表达式并解释含义
  - 无值 → 明确写「未配置 expression」
  - 无值且 `dynamic: true` → 写「未配置 expression（`dynamic: true`，由 UU 动态配置下发）」
  - 表格加「expression / 动态配置」列
  - ⚠️ rerank 每个 feature 从 strategy.json 的 `rerank.features` 数组中读取，递归解析到 fieldName
- **特征列表章节必须有**：HTML 末尾必须包含「使用的特征列表」章节，分 QU / Solr / FS 三个小节。特征数据通过 `getExpressionVariables` 接口获取（无需扫描策略代码），使用 `scripts/extract-features.mjs <策略ID> --schema <code1,...>` + `scripts/inject-features.mjs` 两个脚本完成。必须带 `--schema` 参数补全 Solr 字段类型与描述，QU 自动从 `qu-var-knowledge.json` 补全标题/类型

---

## 五、HTML 内容结构速查

```
概述卡片（**必含**：策略编号、版本号、生成日期时间、业务线、一句话总结、补丁标注）
├── 一、策略概述
├── 二、QU 节点（QU 数据处理逻辑）
├── 三、整体流程（Mermaid 整体流程图 + 节点执行顺序总结表）
├── 四、召回逻辑（召回节点内部 Mermaid + fq 表格 + q 表格 + rerank 表格 + 打分图）
├── 五、输出节点（最终返回字段）
├── 六、排序节点（ranker 配置 + 打分公式）
├── 七、缓存节点（触发条件 + 缓存时长）
├── 八、过滤节点（黑名单过滤条件表）
├── 九、合并节点（mergeType 中文语义 + uniqueKey + weights）
├── N、使用的特征列表
│   ├── QU 特征表（变量名 / 标题 / 类型）
│   ├── Solr 特征表（字段名称 / 类型 / 标题 / 描述）
│   └── FS 特征表（暂标记为待支持）
```

> 章节顺序铁律：概述 → QU → 整体流程图 → 召回节点 → 其他节点（按流程图顺序）→ 特征列表。QU 必须放在第二章，特征列表必须放在最后一章。

### 表格规范

| 表格类型 | 列名 |
|---------|------|
| fq 表格 | 序号、筛选项、入参来源、匹配方式、索引字段、备注 |
| q 表格 | #、预定义名称、入参、搜索字段、关键词关系、最终得分 |
| rerank 表格 | Feature、判断逻辑、expression / 动态配置、使用字段、说明 |
| 合并节点 | 节点ID、合并类型、排重键、权重/分区规则 |
| 黑名单过滤 | 过滤类型、条件、说明 |

### 业务友好术语映射（部分）

| meta-dsl 术语 | 产品／测试语言 |
|-------------|------------|
| `match` | 关键词模糊匹配 |
| `filter` / `fq` | 硬性筛选条件（不满足直接排除） |
| `query` / `q` | 关键词搜索（满足程度影响得分） |
| `rerank` / `二排` | 二次排序加分 |
| `boost` | 权重系数（越高越优先） |
| `foreach` | 对每一个关键词分别打分 |
| `dis_max` | 取最高分 |
| `boolean` | AND关系（多条件都要满足） |
| `condition` / `when` | 生效条件（满足才执行） |
| `partition` | 分区（不同场景走不同路径） |
| `predefined` | 可复用的查询模板 |
| `select` / `fl` | 返回哪些字段 |
| `mergeType` | 多路结果合并方式 |
| `uniqueKey` | 去重依据字段 |
| `dynamic` | 配置由 UU 动态下发（非写死在策略 DSL 里），运行时从 UU 拉取 |
| `UU` | 动态配置平台，可在线调整 rerank 表达式 / fq 开关等，策略里用 `$dynamic.rule.*` 引用 |

完整术语表见 `策略总结规范.md` 第四章。