# debuggerOptions 配置规则

actuator 请求体中 `debuggerOptions` 字段控制调试输出的粒度。**不同分析场景需要开启不同配置**——发请求前 AI 必须核对、按需补全。

## 标准模板（按用途）

### 分析召回原生查询语法（analyze-recall / diff-recall）

需要 `outputOriginalRequest: true`，才能在响应里拿到 `debugger.nodes.RECALL[*].debuggerInfo.recallDebuggerInfos[*].originalRequest`（Solr q/fq 或 Nebula 原生语法）。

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

### 分析召回编译后 DSL（analyze-recall --mode dsl / diff-recall --mode dsl）

需要 `outputDsl: true`，才能拿到 `recallDebuggerInfos[*].dsl`（query-dsl 含 foreach + 绑定数据）。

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
          "outputDsl": true,
          "outputOriginalRequest": false
        }
      }
    ]
  }
}
```

### 同时分析 DSL 和原生语法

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
          "outputDsl": true,
          "outputOriginalRequest": true
        }
      }
    ]
  }
}
```

### 仅看召回结果（不看 DSL/原生语法，最轻量）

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
          "outputOriginalRequest": false
        }
      }
    ]
  }
}
```

## 字段说明

| 字段 | 类型 | 说明 |
|---|---|---|
| `enabled` | boolean | 全局开关；false 时整个 debugger 关闭 |
| `captionEnabled` | boolean | 是否输出 caption 信息（通常 false 够用） |
| `nodeOptions[]` | array | 按节点类型分别配置 |
| `nodeOptions[].nodeType` | string | 节点类型：`RECALL` / `RERANK` / `OUTPUT` 等 |
| `nodeOptions[].enabled` | boolean | 该节点类型的调试开关 |
| `nodeOptions[].trackingEnabled` | boolean | 追踪模式（通常 false） |
| `nodeOptions[].options.outputDsl` | boolean | 输出编译后 query-dsl（含 foreach + 绑定数据）|
| `nodeOptions[].options.outputOriginalRequest` | boolean | 输出发给索引引擎的原生语法（Solr q/fq 或 Nebula 语法）|

## AI 使用规则

1. **生成请求体时**：根据用户意图自动选择合适的模板（见上表），不要遗漏 debuggerOptions。
2. **分析前校验**：调用 `analyze-recall` 或 `diff-recall` 前，先检查响应文件里是否有对应字段（`originalRequest` 或 `dsl`）；若缺失，说明请求时未开启对应选项，提示用户重新发请求并加上对应配置。
3. **`vbstrat actuate`** 工具已默认注入 debuggerOptions 基础模板（`enabled: true`，不开 outputDsl / outputOriginalRequest）。如需分析 DSL/原生语法，要在请求体文件里手动加 `nodeOptions.options`，或由 AI 帮用户改好再存成文件。

## 待补充

- RERANK / OUTPUT 节点的 options 字段（后续丰富）
- trackingEnabled 的具体用途
