# 搜推策略 DSL 三层体系

搜推策略里的 DSL 有三层，自上而下逐层转换。**本 agent 只负责生成、保存、上传第一层（meta-dsl）**；后两层是平台/执行层自动派生，agent 不直接产出，但需理解其关系。

层级命名全局统一：`meta-dsl` / `query-dsl` / `solr-dsl` / `nebula-dsl`（后两者是 index-dsl 的具体实现）。每层在 `knowledge/<layer>/` 下有同名 `<layer>.md` 规范，meta-dsl 与 query-dsl 另有 `examples/` demo 子目录。

```
┌─────────────────────────────────────────────────────────────┐
│  a. meta-dsl   ← agent 生成 / 保存 / 上传的语法（本框架产物）  │
│     源码：java-s-meta  com.zhaopin.search.meta.bo.dsl         │
│     规范：knowledge/meta-dsl/meta-dsl.md (+ examples/*.json)  │
│     上传：meta 服务 createHumanStrategyPatch（见 api/strategy-create-patch.md）│
└───────────────────────────┬─────────────────────────────────┘
                            │ meta 服务 generateDsl 拼装
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  b. query-dsl  ← 由 meta-dsl 拼装生成的中间查询语法           │
│     规范：knowledge/query-dsl/query-dsl.md (+ examples/*.yaml)│
│     说明：当前阶段不直接生成，仅保留知识参考                  │
└───────────────────────────┬─────────────────────────────────┘
                            │ actuator 执行时调 dsl-api 转换
                            ▼
┌─────────────────────────────────────────────────────────────┐
│  c. index-dsl  ← 各 index server 的真实查询语法              │
│     solr-dsl：knowledge/solr-dsl/solr-dsl.md                 │
│     nebula-dsl：knowledge/nebula-dsl/nebula-dsl.md           │
│     执行层：actuator 项目运行时，dsl-api 把 query-dsl 翻译过来│
│     说明：当前阶段不涉及，仅保留知识                          │
└─────────────────────────────────────────────────────────────┘
```

## 三层职责对照

| 层 | 名称 | 谁产出 | 形态 | 本框架是否生成 |
|---|---|---|---|---|
| a | **meta-dsl** | **本 agent** | meta BO 结构（见 meta-dsl/meta-dsl.md），最终序列化为 JSON 上传 | ✅ **是，核心产物** |
| b | query-dsl | meta 服务的 `generateDsl` | 召回查询 JSON（select/filter/query/sort/rank/rerank...） | ❌ 否，由 a 拼装派生 |
| c | index-dsl（solr-dsl / nebula-dsl / ...） | actuator + dsl-api | solr / nebula / es 原生查询语法 | ❌ 否，执行期翻译 |

## 关键区别（避免混淆）

- **`knowledge/query-dsl/` 描述的是 b 层（query-dsl）**，是 meta-dsl 拼装后的中间产物形态。它对理解最终查询长什么样有帮助，但**不是 agent 直接编写的语法**。
- **agent 要写的是 a 层（meta-dsl）**，语法规范见 `knowledge/meta-dsl/meta-dsl.md`，对应 Java 的 `RecallDslBO` 及其子结构。
- meta-dsl 的字段值大量使用 `HumanExpressionBO`（人类表达式），可引用 `$qu.xxx` 等 qu 入参；这些表达式在 b 层会被求值/替换。
- 当前 b、c 两层**不需要 agent 产出**，仅作知识保留，便于排查"我写的 meta-dsl 最终会变成什么查询"。

## 相关知识文件

- `knowledge/meta-dsl/meta-dsl.md` — **a 层 meta-dsl 完整语法规范（agent 主要依据）**
- `knowledge/meta-dsl/examples/*.json` — a 层 meta-dsl 的 39 个 demo
- `knowledge/meta-service-api.md` — meta 后台接口索引（查询/创建/上传补丁、流程图、预定义、qu 字段、基线列表等；单接口详情在 `knowledge/api/`）
- `knowledge/query-dsl/query-dsl.md` — b 层 query-dsl 语法参考（拼装产物）
- `knowledge/query-dsl/examples/*.yaml` — b 层 query-dsl 的 26 个示例
- `knowledge/solr-dsl/solr-dsl.md` / `knowledge/nebula-dsl/nebula-dsl.md` — c 层 index-dsl 各实现（占位，待补充）
- `knowledge/business-types.md` / `knowledge/schema-types.md` — 业务分类与字段类型
