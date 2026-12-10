# 召回索引 Schema（schema types）

查召回索引字段用 `vbstrat fields`（`grammar for-field <field>` 同理）。
字段接口：`GET {gatewayServerPre}/api/schema/indexField?schema=<code>`。

**schema 的 code（小写，如 `jd_search_rule`）是查字段的主键**，一个 businessType 通常对应多路召回、多个 schema（如职位搜索既有 `jd_search_rule` 规则召回，又有 `jd_vector` 向量召回）。获取 schema 名有两种方式：

## 两种获取方式

### 方式一：明确方式（优先，零推断）

召回节点的模块定义（`moduleDefinition`）的 configuration 里**直接带 `schemaName`**（与 `connection` 同一配置对象，如 `solrBasedRecallModuleConfiguration.schemaName = "jd_recommend_rule"`），取值与本文档 code 列完全一致。工具已封装成链式命令：

```bash
# 用户指定了业务 + 哪路召回（如「C推的通用规则召回」）：直接查
vbstrat fields --business C_RECOMMEND --node 1            # 链式：graph→节点1模块定义→schemaName→查字段
vbstrat fields --business C_RECOMMEND                      # 不指定节点：单 schema 业务直接查；多 schema 列候选清单（含 nodeId/title/schemaName）让你选 --node
vbstrat grammar for-field WORK_YEARS --business B_SEARCH --node <nodeId>   # 同理
```

- 候选清单里按节点 `title`/`description`（如「SOLR-通用-C推」「SOLR-向量-C推」）对上用户说的那路召回，再带 `--node` 重查即可；不确定选哪个节点时用 AskUserQuestion 问用户。
- `graph --business <bt> --with-module` / `module get --id <moduleId>` 的输出也已直接透出 `schemaName`。

### 方式二：模糊推断（兜底）

用户只口头提问（如「C推的召回字段列表」「B搜的工作经历字段叫啥」）、没指定具体节点时：优先转成方式一（先 `fields --business <bt>` 列候选，结合节点 title 挑选）；接口不可用或需要人工对照时，才按下面的 schema 全集表「域+召回类型」推断 code 后 `fields --schema <code>` 直查。全集表同时可用作对方式一结果的交叉校验。

## Schema 全集表

列说明：**code** = 查字段用的 schema 名（字段接口入参、模块定义里的 `schemaName`）；**schemaNameList 过滤值** = 字段接口返回结果中每个字段的 `schemaNameList` 里的中文名（它不是请求参数，用于本地判断某字段属于哪类召回：保留 `schemaNameList` 包含目标中文名的字段即可）；**用户常说** = 口语别名，帮助把用户提问对到 schema。

### 职位 Solr 相关

| code | 描述 | schemaNameList 过滤值 | 用户常说 |
|------|------|-----------------------|----------|
| jd_search_rule | 职位搜索-规则召回 | 搜索规则 | C搜规则召回（C_SEARCH） |
| jd_recommend_rule | 职位推荐-规则召回 | 推荐规则 | C推规则召回（C_RECOMMEND） |
| jd_operation | 职位-运营召回 | 运营 | |
| jd_vector | 职位-向量召回 | 向量 | C搜/C推向量召回 ⚠ |
| jd_behaviour | 职位-行为召回 | 行为 | |
| jd_commercial | 职位-商业化召回 | 商业化 | C搜/C推商业化召回 ⚠ |
| jd_spider | 职位-外网召回 | 外网 | |
| jd_collaborative | 职位-协同召回 | 协同 | |
| jd_seo | 职位-seo召回 | SEO | |

### 简历 Solr 相关

| code | 描述 | schemaNameList 过滤值 | 用户常说 |
|------|------|-----------------------|----------|
| cv_search_rule | 简历搜索-规则召回 | 搜索规则 | B搜规则召回（B_SEARCH） |
| cv_recommend_rule | 简历推荐-规则召回 | 推荐规则 | B推规则召回（B_RECOMMEND） |
| cv_operation | 简历-运营召回 | 运营 | |
| cv_search_top | 简历搜索-置顶召回 | 搜索置顶 | 简历搜索置顶召回（B_SEARCH） |
| cv_vector | 简历-向量召回 | 向量 | |
| cv_behaviour | 简历-行为召回 | 行为 | |
| cv_collaborative | 简历-协同召回 | 协同 | |
| cv_secret | 简历-保密召回 | 保密 | 简历保密召回（B_SEARCH_RPO） |
| cv_rpo | 简历-rpo召回 | RPO | RPO召回（B_SEARCH_RPO 或 B_RECOMMEND_RPO） |

> ⚠ 职位域的向量/商业化等 schema 被多个 businessType 共用（C_SEARCH / C_RECOMMEND / C_SEO 等），用户没说清是哪个业务时先确认 businessType（查字段本身只要 code，但走 `fields --business` 链式直取时需要它）。

### 其他业务

| code | 描述 | schemaNameList 过滤值 |
|------|------|-----------------------|
| word_rule | 词语-规则召回 | 规则 |
| content_rule | 内容-规则召回 | 规则 |
| zq_question | 职Q-问题召回 | 问题 |
| zq_moment | 职Q-动态召回 | 动态 |
| advert_rule | 广告-规则召回 | 规则 |
| xc_offering | 闲才-服务召回 | 服务 |
| xc_requirement | 闲才-需求召回 | 需求 |

> 命名规律：code = `<域前缀>_<召回类型后缀>`，与「描述」列的「域-召回类型」一一对应（域：职位=`jd`、简历=`cv`、词语=`word`、内容=`content`、职Q=`zq`、广告=`advert`、闲才=`xc`；后缀看表内各行即可，注意 行为=`behaviour`、外网=`spider`、置顶=`search_top` 这几个不直译的）。

## 怎么从召回节点选对 schema（模糊推断时）

1. **先看这路召回属于哪个域 + 哪种召回类型**。信息来源：
   - `vbstrat fields --business <bt>` 的召回节点候选清单（含 nodeId/title/schemaName，**首选**）
   - `vbstrat graph --business <bt> --with-module` 的召回节点 `title`/`description`/`schemaName`
   - `vbstrat business get --business <bt>` 的 `schemaName`（业务主 schema，可作参考）
   - 用户对这路召回的口头描述
2. **对照全集表选 code**，再 `vbstrat fields --schema <code>` 查字段；能定位到节点时直接 `fields --business <bt> --node <id>` 更稳。

> 召回节点的模块 configuration **里就有 `schemaName`**（与 `connection`/`idField` 同对象），工具已在 `graph --with-module` / `module get` / `fields --business` 中透出——**优先直取，不要靠本表硬猜**。全集表仅用于接口不可用时的推断兜底与结果校验。
>
> **候选节点和用户说的召回对不上、或一个描述看起来跨多个节点时，不要硬猜——用 AskUserQuestion 问用户该查哪路召回。** 查错 schema 会拿到错误字段集，比查不到更危险。

## 与 business-types.md 的关系

`knowledge/business-types.md` 每个 businessType 有「关联 schema」列（即本表的 code，如 `jd_search_rule`），列的是该业务用到哪几个 schema。想知道「某业务有哪几路召回/几个 schema」看 business-types.md；想知道「某类召回该查哪个 schema」看本表。
