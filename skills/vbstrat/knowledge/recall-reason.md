# 召回理由分析（recall-reason）

分析某个文档为什么被召回。需要提供请求（request body）和文档 ID，skill 自动发起 actuator 请求 → 定位文档所在召回路 → 对 Solr 召回源做 debug explain 分析。

## 工作流程（4 步）

### 1. 开启召回 debug + 打印原生请求

请求 actuator 时自动带上 `outputOriginalRequest: true`，确保响应中包含每路召回的 Solr q/fq 原始语法。

```json
{
  "debuggerOptions": {
    "enabled": true,
    "captionEnabled": false,
    "nodeOptions": [
      {
        "enabled": true,
        "trackingEnabled": false,
        "nodeType": "RECALL",
        "options": {
          "outputDsl": false,
          "outputOriginalRequest": true
        }
      }
    ]
  }
}
```

### 2. 找到文档所在的召回路

扫描 actuator 响应中所有召回路：

- 路径：`data.debugger.nodes.RECALL[*].debuggerInfo.recallDebuggerInfos[*]`
- 遍历每条召回路（key 格式如 `A`、`B`、`3A`、`3B`）的 `documents` 数组
- 匹配规则：文档 ID 字段优先级 `doc.id` → `doc.properties.ID` → `doc.properties.UID`
- 匹配成功后返回：`nodeId`、`recallPath`、`partitionName`（分区属性，如 `3A` 表示节点 3 的 A 分区）、`engine`、`originalRequest`

### 3. Solr Debug Explain 分析

仅对 Solr 召回路执行（Nebula 召回跳过，告知用户但不做 explain）。

#### 3.1 获取 Solr source name

从 `config.json` 的 `recallNodeSources.<businessType>.<nodeId>` 中取 `solrServerSource`（fallback 到 `loadbalancerSource`）。

#### 3.2 构建 Solr debug 查询

从 `originalRequest` 中取原始 `q` 参数，**去掉所有 `fq` 过滤条件**，改为：

| 参数 | 值 | 说明 |
|---|---|---|
| `q` | 原值 | 保留原始查询条件 |
| `fq` | `{idField}:{docId}` | 精确过滤到目标文档，idField 取自 `recallNodeSources` 配置（默认 `ID`） |
| `debug` | `results` | 开启 debug 模式 |
| `debug.explain.structured` | `true` | 结构化 explain 输出 |
| `rows` | `1` | 只取 1 条 |
| `wt` | `json` | JSON 格式响应 |

#### 3.3 跳过条件

以下情况跳过 Solr debug 分析：
- `q` 为 `undefined` / `null` / 空字符串
- `q` 为 `*:*`（全量查询，无查询条件，explain 无意义）
- `recallNodeSources` 中未找到对应节点的 `solrServerSource`

#### 3.4 请求 Solr

通过网关 `GET /api/solr/query?sourceName={sourceName}&{params...}` 转发到对应 Solr 集群，获取 explain 数据。

响应结构：
```json
{
  "code": 200,
  "data": {
    "debug": {
      "explain": { "文档ID": "详细解释..." },
      "explainOther": { ... },
      "parsedquery": "解析后的查询字符串",
      "timing": { ... },
      "params": { ... }
    }
  }
}
```

### 4. 解释 explain 输出

explain 结果会详细说明：
- 文档被**哪些字段**匹配到
- 每个匹配字段的**得分权重**（boost）
- **总分**及各子句的贡献
- 匹配类型（match / range / dis_max 等）

## 引擎判定规则

从 `originalRequest` 结构推断引擎类型：

| 条件 | 引擎 |
|---|---|
| 有 `q` 或 `fq` 字段 | solr |
| 有 `nGql` / `nebulaQuery` / `statements` 字段 | nebula |
| 字符串以 `GO FROM` / `MATCH` / `LOOKUP ON` 开头 | nebula |
| 以上皆不满足 | unknown |

## recallNodeSources 配置

`config.json` 中按 businessType 和 nodeId 两级映射，结构：

```json
{
  "recallNodeSources": {
    "C_SEARCH": {
      "3": {
        "solrServerSource": "loadbalancer-platform-solr-position-search-cluster",
        "idField": "ID",
        "title": "职位搜索-节点3"
      }
    }
  }
}
```

- `solrServerSource`：优先使用；对应网关 `/api/solr/query` 的 `sourceName` 参数
- `loadbalancerSource`：fallback 选项
- `idField`：ID 字段名，默认 `ID`

## AI 使用规则

1. **触发场景**：用户说"分析文档 X 为什么被召回"、"查一下文档 X 的召回理由"、"debug 召回逻辑"、"召回理由分析"等。
2. **必填参数**：`--file`（请求文件）和 `--doc-id`（文档 ID）。`--business` 和 `--strategy` 可选。
3. **结果解读**：拿到 explain 输出后，AI 应帮用户解读：
   - 哪些字段匹配了文档（从 explain 中找 `match` / `weight` 等关键字）
   - 各字段的得分贡献
   - 如果文档未被任何召回路召回，提示可能原因（文档不在索引中、debugger 未开启等）
4. **Nebula 召回**：告知用户 Nebula 暂不支持 explain 分析，但会列出 Nebula 召回路的原始查询语句。
5. **限流保护**：多路 Solr 召回时，请求间自动加 1 秒间隔，避免触发网关限流（HTTP 429）。