---
name: zhaopin-fix-tb-bug
description: 从 Teambition 缺陷任务链接或 traceId、接口报错等直接线索出发，查日志堆栈，定位前后端工程与分支（当前工作区已有业务工程时优先匹配该工程），分析根因并在用户确认后修改代码。当用户提供 TB bug/缺陷链接、traceId（x-zp-request-id 响应头）、接口报错/异常堆栈并要求修复、分析、定位问题，或说"修这个 bug""看下这个缺陷"时使用。
---

# TB Bug 分析修复

流程速览：输入分流 →（输入含 TB 链接时）抓取 bug → 解析线索 → 查日志堆栈 → 按需核查数据库/Apollo 配置（只读）→ 探测工作区 → 匹配工程（工作区优先）→ 列分支候选 → 门禁 1（确认工程与分支）→ 分析根因 → 门禁 2（确认方案）→ 修改代码。

终点为本地修改完成且测试通过。不执行 commit / push / 提 MR，等用户明确指令。

## 前置条件

- 抓取 TB 内容（仅输入含 TB 链接时需要）：优先调用 Teambition MCP（钉钉 AIHub 官方插件「Teambition 项目管理（新）-MCP」，mcpId=2013）；未接入时用浏览器自动化工具（browser-use / chrome-devtools MCP 任一），且浏览器已登录 Teambition 与日志平台
- 已连接公司内网/VPN（工程知识库需要）
- 依赖技能：`zhaopin-logs`、`query-project-kb`、`report-project-kb`、`db-zhaopin`（生产库只读查询）、`apollo-config-query`（Apollo 配置只读查询）、技术栈规范（`zhaopin-java-rules` / `zhaopin-web-rules` / `zhaopin-node-bff-rules`）、`test-driven-development`
- 无外部知识库依赖；业务域知识经 `query-project-kb` 实时查询

## Step 0：输入分流

先判断输入类型决定入口。**路由规则：看关键字，三路分发**：

| 输入特征 | 判定 | 入口 |
|----------|------|------|
| 含 `teambition.com` 链接，或上下文明确提到「TB」「teambition」「缺陷单」「缺陷链接」 | TB 缺陷任务 | 从 Step 1 开始（完整流程） |
| 含「traceId」「traceid」「x-zp-request-id」，或为接口路径 / 异常堆栈 / 页面 URL | 日志直接线索 | 跳过 Step 1，从 Step 2 开始；有 traceId 时直接进 Step 3 |
| 以上关键字都不含 | 无法判定 | **询问用户**：提供的是 TB 缺陷链接还是 traceId / 日志线索？确认后按对应路径走 |
| 纯日志检索、问题排查诉求（无修复意图） | 不属于本技能 | 直接使用 `zhaopin-logs` 等对应技能 |

## Step 1：抓取 TB 缺陷详情（仅输入含 TB 链接时执行）

优先调用 Teambition MCP（钉钉 AIHub 官方插件「Teambition 项目管理（新）-MCP」，mcpId=2013）的 `get_task_detail`：

1. 从 TB 缺陷链接提取 taskId（如 `https://www.teambition.com/task/<taskId>` 中的 `<taskId>`），支持逗号分隔一次查多个
2. 提取字段：标题、备注全文（重现步骤）、业务、业务端、环境（Online/QA/Pre）、严重程度、缺陷分类、优先级、执行者/解决者、评论动态——备注、评论、自定义字段均可从返回结果中直接获取

降级路径：

- 未接入 Teambition MCP 或调用失败 → 用浏览器自动化工具导航到 TB 任务链接，对页面做文本快照（a11y 快照，不用截图）：
  - 备注内容在 textbox 中且可能被折叠：出现"显示更多"时先点击再重新快照
  - 页面跳转到 `account.teambition.com` 登录页 → 请用户在浏览器中完成登录，然后重新导航
- MCP 调用成功但返回「未找到 / task not found」→ 同样走浏览器快照路径（MCP 可能因权限或数据同步延迟返回空）
- Teambition MCP 与浏览器工具均不可用，或浏览器也未找到 → 请用户直接粘贴 bug 备注原文，继续后续步骤

## Step 2：解析线索

从备注中提取线索，按对工程匹配的价值排序：

**页面 URL > 功能动作描述 > SQL/表名 > 接口路径 > traceId > 业务描述**

- traceId 即 `x-zp-request-id` 消息头的值；备注中缺失时提示用户：可从浏览器 F12 网络面板中接口响应头 `x-zp-request-id` 复制
- 关键线索全部缺失 → 展示备注原文请用户补充，不要猜测

## Step 3：日志平台查堆栈（有 traceId 时执行，无则跳过）

优先调用技能 `zhaopin-logs` 按 traceId 检索日志；该技能不可用（未安装/调用失败）时，改走下方「日志平台流程」。

日志检索优先复用本技能 scripts/ 下的固化脚本（避免每次重新拼写 curl 查询）：

- `scripts/resolve_app_name.sh <keyword> [prefix]` — 应用名解析（zflow CMDB user-info）
- `scripts/fetch_traceid_logs.sh <traceId> <app_name> [env]` — 按 traceId 检索并按线程分组，同时补查异步线程；env 支持 prod/qa
- `scripts/fetch_app_logs.sh <app_name> [env] [level] [keyword] [size]` — 应用日志查询（最新 N 行/level/关键字过滤）
- `scripts/inspect_workspace.sh [workspace_root ...]` — 探测当前工作区 git 工程（Step 4 优先匹配）
- `scripts/list_branch_candidates.sh <git_url|--local <path>> [top_n]` — 列分支候选（Step 5）

即使走 `zhaopin-logs`，最终也要用 `fetch_traceid_logs.sh` 再拉一遍：按时间正序截断时，主线程（`qtp*` / `thrift-worker*`）会把后续异步线程挤出结果。

`fetch_traceid_logs.sh` 会：

1. 同时匹配 `traceId` / `traceid` / `thrift.traceId` / `db.traceId` / `msgBody` 中的 traceId
2. 按 `thread_name` 分组，标记 `main` 或 `async`（Executor、convert-*、PulsarConsumer、pool、Thread-* 等）
3. 优先给出各线程 ERROR/WARN；主线程 sample 取时间靠后的几条
4. 若异步线程未继承 MDC：在同 `ipaddr`、主请求时间窗 ±30s 内补查空 traceId 的异步 ERROR/WARN，写入 `companion_async`

分析时必须看完所有 `role=async` 线程和 `companion_async`，不得只根据主线程堆栈下结论。

两条路径都要产出：

1. 调用链上的服务名列表 → 作为 Step 4 工程匹配的最强线索（可跳过大部分知识库消歧）
2. 异常堆栈（类名/行号，须区分主线程与异步线程）→ 作为 Step 7 根因分析的直接证据
3. **环境**：取日志中的 `env_tag` 字段值（不用 TB 任务的环境字段或其他来源）
4. **操作人**：从日志内容中提取，匹配模式为「用户 <userId> 接口 <接口描述>」中的 `<userId>`（如「用户 10000224 接口 保存求职偏好 /preference/save 入参」→ 操作人为 `10000224`）；取不到则不输出

日志平台流程（`zhaopin-logs` 不可用时）：

日志入口按业务域选择（映射表随使用逐步补充）。goto 短链运行时从统一配置读取：`python3 "$HOME/.zhaopin/team_config.py" get fix_tb_bug.kibana_goto.<键>`：

| 业务 | 日志地址（统一配置键） |
|------|---------|
| 求职侠（jobhunt-hero） | `fix_tb_bug.kibana_goto.jobhunt-hero` |
| 前端（Node BFF） | https://team-front-end.dev.zhaopin.com/app/discover#/?_g=(filters:!(),refreshInterval:(pause:!t,value:0),time:(from:now-15m,to:now))&_a=(columns:!(msg),filters:!(),index:logstash-nodeserver-b-login-web,interval:auto,query:(language:kuery,query:''),sort:!(!(time,desc))) |

前端日志入口默认 index 为 `logstash-nodeserver-b-login-web`，进入后需按目标工程切换 index，并把时间范围调整到 bug 发生时段。

已知工程名需定位 index 时（含简写、末段重复、`node`/`nodeserver` 变体等情况），按 [references/log-platforms.md](references/log-platforms.md) 中的「工程名 → Index 匹配规则」执行。

bug 所属业务不在表中时，按优先级依次：

1. 查 [references/log-platforms.md](references/log-platforms.md)（工程名 → Index 匹配规则与链接模板；index 运行时经 KibanaGuider/统一配置获取）
2. 用 KibanaGuider 实时查：`$(python3 "$HOME/.zhaopin/team_config.py" get urls.kibana_guider)?q=<服务名/关键词>`（地址来自统一配置 `urls.kibana_guider`），返回匹配的 team + index pattern + Kibana 链接
3. 都查不到 → 请用户提供该业务的日志平台地址，并建议补充进本表。

用浏览器自动化工具打开日志地址，按 traceId 检索。不要用 `qtp*` / `thrift-worker*` 过滤线程；Kibana 里按 `thread_name` 拆开看异步线程。产出上述 1、2。

降级路径：

- 日志平台未登录 → 引导用户登录后重试
- traceId 检索无结果（日志过期/环境不符）→ 记录说明，回退到 Step 4 工程知识库匹配路径，不阻塞流程

## Step 3.5：核查数据库与 Apollo 配置（只读，按需）

日志之外，代码、日志、数据库、配置四类证据可互相印证。满足以下任一条件时执行本步，否则跳过：

- 线索含 SQL/表名，或怀疑线上数据与预期不符（状态字段、金额、重复/缺失记录）
- 怀疑配置导致行为异常（开关未生效、阈值/名单配置错误、日志显示配置值缺失或异常）

**数据库**：调用技能 `db-zhaopin`，常用命令：

```bash
DB_SKILL="$HOME/.qoder/skills/db-zhaopin"
"$DB_SKILL/scripts/dbserve.sh" list <库名关键字>
"$DB_SKILL/scripts/dbserve.sh" columns <库名> <表名> --site ops|it
"$DB_SKILL/scripts/dbserve.sh" query "<只读SQL>" --db <库名> --site ops|it
```

- 库名从源码数据源配置或 `list` 结果获取，不要猜测；跨机房同名库必须指定 `--site`
- **只读门禁**：仅允许 `SELECT` / `WITH` / `SHOW` / `DESCRIBE` / `EXPLAIN`；禁止任何写入/DDL，禁止为「验证修复」直接改数据（数据修复 SQL 只写进报告，由用户决定执行）
- 仅支持生产库；QA 环境的数据问题改用 QA 自有查询途径或请用户协助，不要在 dbserve 上反复尝试

**Apollo 配置**：调用技能 `apollo-config-query`，appId 用已确认的应用名，env 与日志 `env_tag` 对齐（prod → `PRO`）。**只读门禁**：仅查询 namespace 与配置项，不修改、不发布任何配置。

产出：关键记录/配置项快照（含库名/表名或 appId/namespace/key），作为 Step 7 根因分析的证据。本步不阻塞流程；工具不可用或无权限时记录说明后继续。

## Step 4：匹配前后端工程

先探测当前工作区，再查知识库。工作区已有业务工程时，把它作为最高优先级候选，不要先被知识库消歧带偏。

探测范围仅限当前工作区根及其（仅当根本身不是 git 仓库时的）直接子目录，不要扫描工作区外的兄弟目录。

```bash
bash scripts/inspect_workspace.sh [workspace_root ...]
```

传入当前会话的工作区根目录（多根工作区传入全部根路径）。无参数时默认扫描 `$PWD`。

判定：

- `priority_candidates` 非空 → 工作区有可优先匹配的业务工程（公司 GitLab 远端，且不是 `*-skills` / `dev-skills` 这类技能仓）
- `projects` 里 `skill_repo=true` 或远端不是公司 GitLab → 不当作业务工程，视为无工作区项目
- 探测失败或结果为空 → 记录后继续知识库路径，不阻塞

有工作区业务工程时：

1. 将其（本地路径、Git 地址、当前分支、`kind`）列为第一候选，来源标 `workspace`
2. 用工程名 / `origin_normalized` 对照 Step 3 服务名、页面域名、接口路径：对得上则锁定该工程，知识库只补查缺失的前端 / BFF / 后端
3. 对不上（日志命中的服务与工作区工程明显不是同一个）→ 仍展示为「当前工作区」，但不得当作唯一命中，继续知识库匹配
4. 多个 `priority_candidates` 时，用线索在工作区内部消歧，命中的排最前；当前 cwd 所在仓库（`contains_cwd=true`）同等条件下再优先

无工作区业务工程、或需补查上下游时，调用技能 `query-project-kb`，遵循：

1. **先消歧后深入**：先用域名/系统代号问"XX 对应哪些工程"，锁定链路后再查具体归属。同一业务可能分布在多个工程（如求职侠业务横跨 java-a-jobhunt-hero（C端BFF）与 java-a-jobhunt-base（业务能力中心）两个工程），跳过消歧会张冠李戴
2. 系统代号（如"求职侠"）在工程文档中通常不出现，需先通过调用关系把代号翻译成域名（如 a-jobhunt-hero.zpidc.com）再查
3. 用动作级描述（如"限制推荐求职意向返回条数"）查询接口归属，可精确到接口级
4. 查询结果与 bug 字段矛盾（如业务端对不上）→ 必须换角度重查，不采信首轮结果；落空时换 2~3 个角度并行再查
5. 知识库标注"未收录/推断"的结果一律标记为"待用户指认"，不允许直接采用

产出：前端 / BFF / 后端工程清单（含 Git 地址、本地路径若有）+ 初步归因。每项标注来源：`workspace` / `logs` / `kb`；工作区命中的标「优先」。

## Step 5：列分支候选

工作区已有目标工程时，直接读本地仓库，不要再浅克隆：

```bash
bash scripts/list_branch_candidates.sh --local <repo_path> [top_n]
```

当前分支以 `*` 标在第一列，置顶。

本地没有该工程时，只读浅克隆（不 checkout 到工作分支、不做任何改动，用完即删）：

```bash
bash scripts/list_branch_candidates.sh <git_url> [top_n]
```

每个候选附：分支名、最近提交时间、最近提交人、最近提交信息。

## Step 6：门禁 1 —— 确认工程与分支

表格展示：工程 × Git 地址 × 本地路径 × 当前分支 × 来源 × 分支候选 × 初步归因 × 判断依据。请用户指认分支并确认工程清单。

> 用户未确认前，不得 checkout、不得进入代码分析。

用户确认工作区工程后，后续在该本地路径操作，不要再 clone。用户指认了知识库缺失的映射（如"某业务端 = 某前端工程"）后，调用技能 `report-project-kb` 将该事实沉淀回知识库。

## Step 7：分析根因

在用户确认的工程路径上 checkout 其指认的分支（已在该分支则不切换）。沿“堆栈/接口 → service → SQL”路径定位问题代码，必要时按 Step 3.5 核对线上数据与 Apollo 配置。若日志在异步线程（Executor / convert / PulsarConsumer 等），沿提交任务处继续追，不要停在主线程入口。输出根因报告：

- **环境**：取日志中的 `env_tag` 字段值（不用 TB 任务的环境字段或其他来源）
- **操作人**：从日志内容中提取，匹配模式为「用户 <userId> 接口 <接口描述>」中的 `<userId>`（如「用户 10000224 接口 保存求职偏好 /preference/save 入参」→ 操作人为 `10000224`）；取不到则不输出
- 问题代码位置（文件/方法）
- 错误逻辑说明
- 数据/配置证据（如有）：关键数据库记录、Apollo 配置项当前值
- 修复思路
- 影响面评估

## Step 8：门禁 2 —— 确认方案后修改代码

> 用户未确认方案前，不得修改代码。有异议则修订方案重新确认。

确认后：

1. 遵循对应技术栈规范（`zhaopin-java-rules` / `zhaopin-web-rules` / `zhaopin-node-bff-rules`）
2. 参照技能 `test-driven-development`：先写复现测试（红）→ 修复（绿）→ 回归既有测试
3. 终点：本地修改完成 + 测试通过，汇报结果并等待用户下一步指令（commit / push / MR 均不自动执行）

## 异常处理

- TB / 日志平台登录态失效 → 引导用户重新登录后重试
- Teambition MCP 调用报错 → 走 Step 1 浏览器快照降级路径
- `zhaopin-logs` 不可用 → 走 Step 3 日志平台流程
- `query-project-kb` 超时或网络错误 → 提示检查公司内网/VPN
- 工程匹配全部落空 → 展示已提取的线索清单，请用户直接指定工程
- 工作区探测失败 → 记录后继续知识库路径
- 工作区工程与日志/线索矛盾 → 两列都展示，请用户确认，不要静默丢弃工作区工程
- 克隆失败 → 提示检查 GitLab 权限
- 分支候选中无目标分支 → 列出全部远端分支请用户选择

## 统一配置

本技能的 URL、凭据路径与 Kibana 入口统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量（如 `ZHAOPIN_CMDB_TOKEN_FILE`）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.es_prod` / `urls.es_qa` | fetch_app_logs.sh / fetch_traceid_logs.sh 的 ES 地址（按 env 选择） |
| `urls.zflow_cmdb_user_info` | resolve_app_name.sh 的 CMDB user-info 接口 |
| `credential_files.cmdb_token` | cmdbToken 路径（`ZHAOPIN_CMDB_TOKEN_FILE` 可覆盖） |
| `urls.gitlab_dev` / `urls.gitlab_prod` | inspect_workspace.sh 判定公司 GitLab 仓库 |
| `urls.kibana_guider` | KibanaGuider 实时索引查询服务 |
| `urls.metricelk` | nginx / ingress 日志集群（见 requirements.txt） |
| `fix_tb_bug.kibana_goto.jobhunt-hero` | Step 3 日志平台 Kibana goto 短链（求职侠） |
