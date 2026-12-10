# 模板技能依赖清单

FF（前端）、FB（后端 Java）、LB（后端通用）是使用者的个人工作流程模板、可选参考；本清单列出这些模板依赖的技能、MCP 与 CLI。技能目录由当前运行时解析，本文件只写名称与用途；start 时按本表自检，缺项先补齐再启动。

## 共用依赖

| 依赖 | 类型 | 用途 | 何时需要 |
|---|---|---|---|
| `req-group-protocol` | skill | 事实源目录、阶段、口令、升级规则 | 始终 |
| `dingtalk-watch` | skill | 监听、唤醒、群消息上下文、DING | 始终 |
| `query-project-kb` | skill | 工程职责、接口、依赖、域名、Git 地址；多仓需求归属参考 | 工程范围识别 |
| `zhaopin-wiki-read` | skill | 读取 Confluence wiki 接口文档 / PRD | FF 契约联调；FB 读取 wiki 接口文档 |
| `dws >= 1.0.57`（正式版） | CLI | 钉钉文档、群消息、钉住、DING | 始终 |
| TB MCP（Teambition） | MCP | 产品启动时创建需求 TB 任务（`create_task`）；安装提示 https://aihub.dingtalk.com/#/mcp-market/detail?mcpId=2013&detailType=marketMcpDetail | 产品角色 start |
| 运行时会话工具 | builtin | 按 dingtalk-watch 的 `references/runtime-adapters.md` 映射创建 / 发送 / 列表 / 读取 / 状态能力，并检查授权边界 | 启动前及子会话调度 |
| `git` + GitLab | 工具 | 提交、分支、MR | ③④⑤ |

## FF 前端模板

| 依赖 | 类型 | 用途 | 何时需要 |
|---|---|---|---|
| `grill-with-docs` | skill | 群内对齐需求 | ② |
| `to-spec` | skill | 写 spec | ② |
| `to-tickets` | skill | 切工单 | ② |
| `implement` | skill | 工单实现 | ③ |
| `tdd` / `test-driven-development` | skill | `implement` 的 TDD 切片 | ③（由 implement 带出） |
| `code-review` | skill | 当次改动评审 | ③⑤ |
| `show-me` | skill | 改动展示、开发/联调测试覆盖设计、场景与用例说明（结果写入 05） | ③④⑤及每轮冒烟设计 |
| `zpsso-login` | skill + 自带登录脚本 | ZPSSO/ZSG 认证；凭据仅由脚本内部读取 | 本地自测/联调/冒烟遇 SSO 时；核实与内置浏览器会话能否共用，脚本登录不代表内置浏览器已登录 |
| `mastergo-design-analyze` + MasterGo MCP | skill + MCP | 设计稿解析（图层 / DSL） | 设计稿相关步骤 |
| `fe-deploy` | skill | 前端工件构建 / 发布；成功部署后按 smoke_enabled 接冒烟 | 获授权的部署阶段，非仅⑤ |
| `zflow-workorders` | skill | 上线工单 | ⑤ |
| Ada MCP | MCP | 本地预览、工程信息、构建文档（`dev_start` / `dev_status` / `dev_stop` / `project_detail` / `docs`） | ③④⑤ |
| 宿主内置浏览器（如 browser-use MCP） | 工具 | 本地源码预览、真实环境联调/冒烟及截图；登录结果在实际测试会话验证 | ③④⑤ |

## FB 后端模板（Java）

| 依赖 | 类型 | 用途 | 何时需要 |
|---|---|---|---|
| `openspec-explore` | skill | repowiki + 代码 + 需求探索 | ② |
| `openspec-ff-change` | skill | 产出 proposal / design / specs / tasks | ② |
| `openspec-apply-change` | skill | 接口定义与业务实现 | ③ |
| `openspec-verify-change` | skill | 任务完成度、spec 覆盖、design 一致性验证 | ③ |
| `openspec-archive-change` | skill | `/确认上线` 时归档 change | ⑤ |
| `openspec-sync-specs` | skill | 归档前同步 delta spec 到主 spec | ⑤（有 delta spec 时） |
| `gen-api-doc` | skill | 生成 / 更新接口文档并发布到 Confluence | ③④ |
| `zhaopin-java-rules` | skill | Java 开发规范 | ③ |
| `report-project-kb` | skill | 探索期工程事实沉淀 | ②（按需） |
| `zhaopin-init-knowledge` | skill | 领域语言 / 架构文档缺失时初始化 | ②（按需） |
| `zhaopin-devops-api` | skill | `task-meta.json` 存在时回写 DevOps 进度 | ②③（按需） |

## LB 后端模板（通用，任意语言栈）

| 依赖 | 类型 | 用途 | 何时需要 |
|---|---|---|---|
| `query-project-kb` + 各仓库 repowiki | skill | 生成 brief「工程画像」（分层、构建 / 编译命令、契约写法、配置定位） | ② 开始前，缺画像不进实施 |
| `zhaopin-java-rules` / `zhaopin-node-bff-rules` / `zhaopin-web-rules` | skill | 按工程语言取开发规范，实施与 verify 的规范自查依据 | ③④ |
| `zhaopin-fix-tb-bug` | skill | 按 traceId / 报错 / 堆栈查日志、定位工程与分支、分析根因（排障取证定位入口） | ③ 运行时验证、④ 联调报错、缺陷排查 |
| `zhaopin-logs` | skill | 按 traceId / 接口 / 环境查应用日志、nginx、GC，排障取证 | ③ 运行时验证、④ 联调报错、缺陷排查 |
| `db-zhaopin` | skill | 只读核对线上记录与状态字段；设计阶段取既有表的行数与索引清单 | 排障（数据态存疑时）、② 数据模型设计取证 |
| `apollo-config-query` | skill | 只读核对配置项实际值与分环境差异、写草稿前的现状取证 | 排障（配置态存疑时）、②③④ 配置变更、⑤ 配置登记表核对 |
| `apollo-config-edit` | skill | 开发期写配置草稿（写入前经真人本轮确认、写后读回核对）；发布与生效一律真人 | ②③④ 配置变更（需求要新增 / 修改配置时）；缺写凭据时草稿由真人录入 |
| `gen-api-doc` | skill | 契约变更时生成 / 更新接口文档 | ③④（有对外契约变更时） |
| `show-me` | skill | 提 MR 前把当次改动画成调用树 / 文件布局 diff，辅助影响点评审 | ③④ 提 MR（评审展示） |
| `report-project-kb` | skill | 排障得出的通用故障模式回传工程知识库 | 排障收尾（按需） |
| `zflow` | skill | pre 部署主通道：`scripts/zflow.sh` 按 `code_env=preDocker` 触发构建（成功后平台自动发 pre），`zflow.sh poll` 轮询终态；token 走 `~/.zflow/config.json` / zpws | ③→④ 仅在真人显式口令 `/发pre` 授权后；`get /api/docs/help` 不通时该通道不可用 |
| `zhaopin-devops-api` | skill | pre 部署备选：`/deploymentTask/execute` 按分支 HEAD + 部署单元触发，`getLast` 轮询终态（`colorTag` 走需求染色） | 同上，zflow 不可用或只需发需求分支染色时 |
| `git`（fetch / checkout -b / push -u） | 工具 | 按「分支约定」自建 `feature/dev/<yyyyMMdd>_<需求英文>` 并推送 | ②建分支、③提 MR |
| 本 skill `references/brief-template-lb/` 7 份资料 | 文档 | 探索 / 计划 / 实施 / 验证 / 归档方法与文档骨架 | ②③④⑤ |

- LB 不绑定具体工程：`00-codebase-map.md`、`03-implement.md` 里的 Gradle / Thrift / Apollo / MyBatis 结论只是 java-a-jobhunt-base（求职侠）样例，换工程时以工程画像为准
- LB 默认不要求单测；工程画像登记了测试要求时按要求执行。门禁是编译 + 分层与规范自查 + 验收追溯

## 非技能依赖

| 依赖 | 类型 | 用途 | 何时需要 |
|---|---|---|---|
| `openspec` | CLI | change 创建、状态、instructions、验证 | FB ②③ |
| Python venv（`gen-api-doc` 自带） | 运行时 | `fetch_sources.py` / `render.py` / `publish.py` | FB ③④ |
| `.ai/gen-wiki-doc.yaml` | 工程配置 | `gen-api-doc` 渲染接口文档 | FB ③④ |
| `~/.zhaopin/credential` | 凭据 | `gen-api-doc` 发布到 Confluence | FB ③④ |
| Go / Node / Python 等工程构建工具 | 工具 | 按仓库实际构建方式编译 | FF ③④⑤ |

## 凭据（key 文件）清单

模板接入的技能与通道多，start 自检时按本表核对凭据；各 skill 的 SKILL.md 是权威，本表只做提示。凭据文件一律 `chmod 600`、只由脚本内部读取——不读出内容、不让人粘贴 token 本身、不进群消息与事实源；缺项按各模板 brief 的兜底规则处理，不自行申请、配置凭据。

| key 文件 / 登录态 | 用途（技能） | 怎么配置 |
|---|---|---|
| `~/.zhaopin/api_key` | DevOps 平台 `x-zp-apikey` 头（`zhaopin-devops-api`）；含 `dbserve-api` scope 时兼作 `db-zhaopin` | 申请见 `zhaopin-api-key` 技能（apikey.dev.zhaopin.com） |
| `~/.zhaopin/dbApiKey` | `db-zhaopin` 回落项（无 dbserve-api tenant 权限时） | dbserve 个人中心创建 |
| `~/.zhaopin/cmdbToken` | CMDB Bearer token，解析应用名（`zhaopin-logs` / `zhaopin-fix-tb-bug`） | 按 `zhaopin-logs` SKILL.md 申请 |
| `~/.zhaopin/apolloApikey` → `~/.zhaopin/apollo_portal_token` → 环境变量 `APOLLO_APIKEY` / `APOLLO_TOKEN` | Apollo 读配置与写草稿（`apollo-config-query` / `apollo-config-edit`）；无 token 时 query 降级浏览器只读通道 | Apollo 门户「管理员工具 → 开放平台授权管理」生成 |
| `~/.zhaopin/credential` | Confluence 发布（`gen-api-doc` / `zhaopin-wiki-read`）；`zpsso-login` 的 SSO 登录 | 创建该文件写入 `用户名:密码` |
| `~/.zflow/config.json` | zflow 部署通道 token（由 zpws 提供） | 按 zflow 技能 setup 引导 |
| 本机 git 凭据（osxkeychain / credential helper） | 分支 push / MR（git + GitLab） | 首次 push 按 GitLab 提示登录 |
| DWS CLI 登录态 | 群监听 / 消息 / 事实源（`dingtalk-watch` / `req-group-protocol`） | 登录态由真人建立，无 key 文件 |

## 使用方式

- 默认模板只检查共用依赖中当前动作需要的项目；选择 FF / FB 后再检查对应小节。启动前缺项在当前聊天说明，不为检查依赖发送群消息。
- 条件依赖只在对应阶段需要，更早阶段可先启动。
- FF 启动必须记录 smoke_enabled 的明确选择；关闭仅免除部署后冒烟，不免除 show-me 测试设计及本地自测。zpsso-login 常用 agent-browser（及其认证依赖），按实际 SKILL.md 检查；与内置浏览器不共享会话时，不假装自动登录成功，转真人在内置浏览器认证。
- 技能目录由当前运行时解析；按名称找到 SKILL.md 后核对能力再使用。查找顺序：仓库 `skills/<role>/<name>`、`~/.cursor/skills/<name>`、`~/.agents/skills/<name>`。Qoder 安装目录可作为用户指定的显式读取来源；Codex 的发现与安装状态另行确认。Cursor 宿主的后端启动与 worker 见 `req-group-backend` 的 `references/cursor-host.md`。
