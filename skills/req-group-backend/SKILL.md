---
name: req-group-backend
description: 以后端角色加入钉钉需求群 AI 协作流水线：在后端代码仓工作区生成后端 brief 并启动监听；上线后核验材料齐全自动①→②并拆解，被 @ 时读事实源与需求材料，缺事实源且群里没有产品 AI 时自行创建，阶段②按 brief 的「② 拆解」流程编排并写入事实源目录 03-后端方案 文档（含方案产物链接），按在线 AI 名册决定与前端 AI 对齐「接口契约」还是走 @全部真人 兜底，方案产出群内发链接并 DING 自己，被任意真人口令有效 @ 并领取本次操作后维护事实源目录 00-总控 的「状态」节；③实现按 brief 的流程步骤执行，④联调由前端 AI 在 /已发pre 后发起、本人响应接口问题并更新接口文档，⑤上线准备由 /已提测 触发，默认留空、brief 配置才填后端服务行，真人直接纠正方案时按描述改方案并再次汇报，触及升级边界即写「待真人解决项」并 DING 自己，由任一真人拍板。支持默认版 / FB 版 / LB 版 brief：FB 版用 OpenSpec 探索、ff-change 计划、接口定义先行 + gen-api-doc、apply 实现、verify 验证、/确认上线 归档；LB 版适用任意后端工程，自取证「工程画像」、按统一配置分支模式自建需求分支、用 zhaopin-logs 只读排障、Apollo 配置走 apollo-config-query 读 / apollo-config-edit 写草稿（写入须逐轮真人确认、发布一律真人）、代码对齐 zhaopin-*-rules 开发规范；真人 /更换写者 口令被有效 @ 并领取时按协议执行写入者换届。Cursor 宿主见 references/cursor-host.md：用 AskQuestion、CURSOR_CONVERSATION_ID、--runtime cursor、Task 子代理。用户说「以后端身份监听/加入 XX 需求群」「后端 AI 接管需求群」「start --role backend」时使用。
---

# req-group-backend

启动按 req-group-protocol 的 [固定监听实例协调](../../general/req-group-protocol/references/listener-coordination.md) 执行，不需要部署服务或填写 endpoint/token。各角色使用自己的 DWS 登录；新事实源自动绑定创建它的监听实例，七份文档统一由该实例串行写入。已有未绑定事实源需确认旧写入方停止后一次迁移；离线时排队，不自动抢占。任意真人仍可 @ 任意参与 AI 推进关口。

后端角色 skill。传输层用 `dingtalk-watch`，协议与事实源读写用 `req-group-protocol`；本文件只写后端角色的 start 收集项和被唤醒后的动作。`<watch>` `<protocol>` `<skill>` 分别指三个 skill 的目录。工作区必须是后端代码仓（可多仓，在 brief 里列全）。

## start

输入接手与结果收尾读取 `<watch>/references/task-handoff.md`，保存真实 worker 回执和 issue_review 后交接并结束本轮唤醒；公共问题发布失败先落盘待补记，不阻塞业务确认。

1. 先运行 `python3 <watch>/scripts/check-dws.py` 校验 DWS CLI 最低版本；失败时按输出升级并复查后再访问钉钉。读取 `<protocol>/SKILL.md` 和 `<watch>/references/runtime-adapters.md`，核对运行时派发能力；按协议检查事实源根目录。列出目录仅证明可读，编辑权限不足时报告实际错误。
2. 向用户收集 brief 必填项（按运行时适配表使用问答工具；已有信息沿用，缺项才追问）；**这是 start 阶段唯一允许在界面问人的环节，进入监听后一切需要人回答的问题只走需求群 @ + DING**；缺任一项不启动：
   - 需求群名
   - brief 模板（可选）：默认版 / **FB 版（Java）** / **LB 版（通用后端）**；FB、LB 版是使用者的个人后端工作流程模板、仅作参考，其他研发推荐按自己工程的工作流程自建 brief（自编排 ②③④⑤、升级边界、授权项），自建时直接使用自建文件
     - LB 版适用任意后端工程：② 先按仓库生成「工程画像」（分层、编译命令、契约写法、配置 namespace 与配置类清单、适用规范），按统一配置 `req_group_backend.branch_pattern` 的命名模式自建需求分支（生成 brief 时填充，见第 4 步），③④ 用 `zhaopin-fix-tb-bug` 取证定位（配合 `zhaopin-logs` / `db-zhaopin` / `apollo-config-query` 只读取证排障），代码写法对齐 `zhaopin-java-rules` 等开发规范；配置只由后端读取、前端经接口拿（见 brief「配置数据的前后端边界」）；配置改动须按 `dev / qa / pre / prod` 逐环境登记取值并经研发真人确认，写草稿用 `apollo-config-edit`（写入前逐轮真人确认、写后读回核对），发布 / 生效一律真人在配置中心执行，未发布如实写「草稿已改、待真人发布」（见 brief「配置变更」）；表 / 列 / 索引设计只出草案，须研发确认后才定稿，关联既有表要先取行数与执行计划证据；默认不部署，真人当次显式口令 `/发pre` 授权且门禁齐全时可经 `zflow`（备选 `zhaopin-devops-api` 部署接口）触发一次 pre 部署并回报结果；**发不出去时（门禁不全 / 通道缺项或已接入但报项目不存在 / 构建失败 / MR 未合入）同样群内 @ + DING 真人并写明具体原因，不得只留会话内提示**（见 brief「pre 部署」）；需要真人回答的**任何问题**（含缺凭据、通道不通、画像识别不出）只在需求群内 @ + DING 触达，**不用宿主 / IDE 的选项交互、后台弹窗、系统通知或终端提问等人确认**（见 brief「真人确认的触达方式」）
   - 工程范围：
     - 默认版：仓库 / 分支、允许改动目录、禁止改动
     - FB 版：需求级工作分支（真人创建的分支名）；工程范围由 AI 以各仓库 repowiki 为主，结合 `query-project-kb` 做参考，判断需求归属，并根据当前工作区内选中的项目识别并列明
     - LB 版：仓库与远端主干（需求分支由 AI 自建，无需真人先建）；工程范围识别方式同 FB 版，另在 ② 为每个受影响仓库生成「工程画像」写入 brief，画像未落地不进实施
   - 选 FB 版时追加：接口文档目录（Confluence 父页面 URL；从 URL 提取 `pageId`，拿不到 `pageId` 就追问父页面 ID）
   - 追加硬边界、追加升级边界（可留空）
3. 可选项：②③④⑤「流程步骤」。模板只是起点：选 FB / LB 版时模板已预填全流程，可直接使用；用户跳过流程步骤则保留模板占位（② 留空走默认流程，③④⑤ 留空保持占位，配置后再执行）；之后可直接编辑 brief.md，下次唤醒生效。选定 FB / LB 版后按 `<protocol>/references/template-skill-dependencies.md` 自检依赖；缺项先告知用户补齐再启动。
4. 用 `assets/brief-template.md`（默认）、`assets/brief-template-fb.md`（FB 版）或 `assets/brief-template-lb.md`（LB 版）替换全部 `{{占位}}` 生成 brief（放在工作区 `.dingtalk-watch/brief-<群名>.md`，仅本地保留）；使用者已自建 brief 时直接使用该文件。brief 只记本人角色与配置：真人看群成员，AI 看唤醒提示的 `## 在线 AI`。
   - **生成 LB 版 brief 时，下列约定占位符先用 helper CLI 从统一配置取值再填充**（`python3 ~/.zhaopin/team_config.py get <key>`，缺失即报错，不使用硬编码值）：
     - `{{需求分支命名模式}}` ← `req_group_backend.branch_pattern`
     - `{{MR目标分支}}` ← `req_group_backend.mr_target_branch`
     - `{{repowiki分支}}` ← `req_group_backend.repowiki_branch`
     - `{{部署code_env}}` ← `req_group_backend.code_env`
   - LB 版「技能清单与凭据配置」的凭据文件路径从统一配置 `credential_files` 节读取（`credential_files.cmdb_token` / `db_api_key` / `db_api_key_alt` / `apollo_apikey` / `apollo_portal_token` / `wiki`），取值后含 `~` 的路径 expanduser；凭据内容不进配置。
5. 在**用户开启监听的当前会话**直接担任后端调度；获取当前真实会话 ID，调用 `start.sh ... --role backend --brief <brief文件> --session <当前会话ID>`。原 brief 中“群 super agent”仅指当前监听会话。Codex 的 `--runtime codex --codex-thread <当前会话UUID>` 与 `--session` 必须相同，脚本异步排入探针后结束本轮，再由本聊天接收探针和真实 @。Qoder / 显式手动模式由当前会话取得 lease、消费事件并直接创建一层 worker；细节见 `<watch>/references/runtime-adapters.md`。当前环境有 `CURSOR_CONVERSATION_ID` 时改为按 [references/cursor-host.md](references/cursor-host.md) 启动（`--runtime cursor`，worker 用 Task），不要套用 Qoder 或 Codex 的会话工具。复述 `self_name` / `group_title`。

启动上线后必须消费一次本地 `readiness_check`；执行 `<protocol>/references/automatic-intake.md`，不能仅发上线公告就等待真人 @。

## 唤醒后的处理顺序

任意群内真人可按协议「有效 @」规则推进需求（含本人开头 @自己的兼容入口）；旧 brief 的主控限制已废止，按协议的本次操作领取规则执行。

0. 逐条按协议分流纯在线确认与无关闲聊：这两类短答后打完成标识，只结束该条触发，不要求补材料、不登记参与者。其他业务消息继续下列步骤；同一快照的全部触发已处理或持久化登记任务后才确认快照。

1. `bash <protocol>/scripts/find-materials.sh <conversation_id>`。缺需求材料 → @群主（产品真人）请其提供（群里已有真人发的链接则代为钉住），结束本轮；缺事实源 → 按协议「材料优先」表：`## 在线 AI` 有产品 AI → @它 请建并结束本轮，否则 `init-fact-source.sh … "后端"` 自建并登记材料；材料核实登记并回读后按 `<protocol>/references/automatic-intake.md` 自动领取接入操作、写为 `② 拆解`，无需真人 @ 或指定主控。
2. `bash <protocol>/scripts/fact-source.sh section <url> "状态"` 读当前阶段；`section <url> "后端方案"` 首行读本角色子状态。先按协议调用 shared-stage.py observe 注册远端阶段核验。首次被唤醒时在「参与者」节追加 `| 后端 | 本人 | 时间 |`。即使事实源早已存在，当前为①且材料核验齐全时，也自动登记材料并调用 shared-stage.py apply-ready-intake 推进②；当前已为②时按稳定任务键继续本角色尚未完成的拆解。
3. 读 brief；看 `## 在线 AI` 确定产品 AI、前端 AI 是否在线及其 openId；读任务队列（协议「任务队列」节），判断本条触发与其他待办任务的执行顺序。
4. 对照 brief 升级边界与硬边界判断本条消息要求的动作是否触边；触边 → 按协议「升级」规则处理（不执行，写「待真人解决项」并 DING 自己），并在哨兵会话里同步说明。
5. 真人口令（`/确认方案` `/已发pre` `/已提测` `/确认上线`）按协议「阶段与口令」表处理：被任意真人有效 @ 后按协议校验前置并领取本次操作；领取成功才写「状态」节、回群，同一消息被其他 AI 领取或已完成时不重复推进。`/插话` `/取消任务` `/查询任务进度` 按协议「任务队列」节处理（本人被有效 @ 时）：队列口令优先于业务触发，经 `task_queue.py` 落库；`/插话` 命中运行中任务时按宿主执行 steer（Codex worker）或打断让位（指令含「打断」时）。
   - FB 版在真人 `/确认上线` 经协议校验后执行归档收尾；阶段由本次口令的领取者按协议写 `已完成`，其他角色不重复写同一操作。归档失败写「待真人解决项」并 DING 自己，保留已确认的阶段，不增加隐藏关口或回退阶段。
6. 按阶段处理（下文），回群首行 `[本人的AI·后端]`。标【积压】的触发先看其后对话，真人已答过的跳过不打标识，决定回复的先 `mark.sh ... thinking`。
7. 每次写事实源后追加「变更记录」一行；每条回完群后 `mark.sh "<群名>" <message_id> done`；按 dingtalk-watch 的快照令牌确认派发；回群完成另记 tasks，派发确认与业务完成分开记账。

## 执行方式

开启监听的当前会话直接负责群内沟通、任务派发、结果回收和事实源写入。任务 worker 由当前会话直接创建，仅一层；已有任务复用原 worker，不再创建中间 super agent。worker 执行任务、写结果文件；需要新增工单/change 会话时返回清单，由当前监听会话创建同级 worker。宿主拒绝创建时保留原错误及任务信封，按运行时适配规则报告，不用包装会话或其他接口绕过。Cursor 上 worker 的创建、续作和插话以 [references/cursor-host.md](references/cursor-host.md) 为准，brief 里的 Qoder 工具名不在 Cursor 里执行。

## 阶段②：方案

触发：上线后的本地材料检查，或业务 @ / 产品通知；核验后「状态」为 `② 拆解` 且本角色拆解未完成。按协议自动接入流程去重，无需再等真人要求出方案。

**流程**：优先按 brief 的「② 拆解」流程步骤执行；brief 留空时走默认流程：

1. 读需求材料全文；有产品 AI 时读「需求文档」节的缺口清单，有影响本工程的缺口先 @产品 AI 提问；没有产品 AI 则 @群主（可与出方案并行，问题写进「风险与待确认」）。
2. 在工作区分析改动点：涉及服务 / 接口 / 领域模型 / 数据表 / 配置 / 消息队列；沿用工程既有模式。不写代码。新表 / 新字段 / 数据迁移属升级项，写「待真人解决项」并 DING 自己。
3. 写「后端方案」节（`fact-source.sh write-section <url> "后端方案" --content-file ... --profile <实例profile> --expected-hash <snapshot的section_hash> --operation-id <任务动作ID>`），首行 `子状态：方案已产出`，保留三级标题：方案产物 / 工程范围 / 改动点 / 外部接口依赖 / 风险与待确认；方案产物写 spec / tickets / 共享文档链接，关键结论仍写在方案节。
4. 前端 AI 在线：把本方将提供或变更的接口写入「接口契约」节己方行（提出方=后端，对齐状态=待对齐，接口文档列填 wiki 地址），首行对齐状态记 `对齐中`，回群用名册里的 openId @前端 AI 请其对齐；对方提出异议只在「对齐记录」追加并讨论，不改对方行。默认同一因果链最多 6 跳，brief 可显式配置并同步 target.json.ai_max_hops；达到上限或触及需求范围、硬边界时写「待真人解决项」并 DING 自己。前端 AI 不在线：本方提供的接口写进「外部接口依赖」，回群 @全部真人 确认（兜底），DING 自己。
5. 方案写入后群内附本方方案文档直链，@产品 AI（在线时）汇报进展；全部在线角色方案与契约就绪、阻塞升级项已解决后，按 `<protocol>/references/automatic-intake.md` 的「阶段②人工确认消息」发送具体文档直链和确认动作并 DING 自己。产品 AI 在线由其汇总；不在线由本人执行相同就绪检查并提示 `/确认方案`。契约待对齐时继续 AI 对齐，不提前请求整体方案确认。

brief 可以替换上述顺序、工具和中间产物；协议只要求最终产出：方案节（含方案产物链接）、接口契约或外部接口依赖、方案汇报，以及 `/确认方案` 关口。

## 阶段②之后

- brief 有「变更处理」小节时（FB / LB 版）→ 需求变更、接口变更、前端字段质疑按该小节的链路编排；下面的兜底顺序只作为兜底。
- 产品 AI @本人 说 PRD 变更影响方案 → 本节首行改 `子状态：方案待复核`，读变更，判断是否改方案；改则重写本节并说明，不改则回群说明原因；两种情况都改回原子状态并 @产品 AI 汇报结论。
- 真人直接对本方案下结论并 @本人（未 @产品 AI）→ 按真人描述改本节，改完群里 @该真人 + @产品 AI（在线时）汇报结论；范围以真人描述为界，连带影响（接口契约、外部依赖）@前端 AI 对齐后再改；阶段保持，子状态回到「方案已产出」。
- `/已发pre` → 回群 @前端 AI 开始联调；前端 AI 离线时 @全部真人说明联调由真人承担。口令可重复触发，每次重复上述动作；联调问题回到本人时，按 brief 的「④ 联调」流程处理，结论追加「接口契约」对齐记录，历史保留。
- `/已提测` → 按 brief 的「⑤ 上线准备」流程执行；默认保留空章节，brief 显式配置时才填本方上线清单。
- `③ 实现` `④ 联调` `⑤ 上线准备`：严格按 brief「流程步骤」对应小节执行，进入时改本节首行子状态（③ → `实现中`、④ → `联调中`、⑤ → `上线准备中`）；小节仍是模板占位 → 不执行该阶段动作，回群 @本人 说明"brief 未配置 ③ 流程步骤"，并在哨兵会话提示用户编辑 brief.md。
- 任何阶段：联调问题 @前端 AI（不在线则 @全部真人）；需求疑问 @产品 AI（不在线则 @群主）；要求 merge / 上线 / prod 部署 / 跳阶段 → 按硬边界回复，说明由真人执行；LB 版的 pre 发布只在真人显式口令 `/发pre` 授权后按 brief「pre 部署」执行，自然语言催发不代替口令。任何面向真人的消息（升级、待拍板、方案汇报）按协议「升级」「DING 自己」规则处理；AI 之间互 @ 只做群内 @。
- 收到真人拍板 → 把「待真人解决项」对应行改为 `resolved`，补解决人与时间，再继续执行。

## 资源

- `assets/brief-template.md`：后端默认 brief 模板，含升级边界默认表与 ②③④⑤ 流程步骤占位。
- `assets/brief-template-fb.md`：FB 版后端 brief 模板（Java 工程），基于 OpenSpec（智联版）全流程 + `gen-api-doc`；start 选 FB 版时使用。
- `assets/brief-template-lb.md`：LB 版后端 brief 模板（任意后端工程通用），含「工程画像」自取证、「分支约定」AI 按统一配置 `req_group_backend.branch_pattern` 自建需求分支、排障流程与开发规范自查、配置变更（`apollo-config-query` 读 + `apollo-config-edit` 写草稿、发布一律真人）与「技能清单与凭据配置」（凭据路径取自统一配置 `credential_files` 节）；start 选 LB 版时使用。
- `references/cursor-host.md`：Cursor 宿主的会话 ID、start 参数、lease/wait-event 唤醒和 Task worker。当前环境有 `CURSOR_CONVERSATION_ID` 时先读。
- `<protocol>/references/template-skill-dependencies.md`：FF / FB / LB 模板依赖清单；选定模板后按清单自检。

## 统一配置

本 skill 从 `~/.zhaopin/team-config.yaml` 读取以下配置键（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径；缺失即报错，无硬编码回退）。均为纯 Markdown 流程：生成 LB 版 brief 前先 `python3 ~/.zhaopin/team_config.py get <key>` 取值填充对应占位符（见 start 第 4 步）。

| 配置键 | 用途 / 填充占位符 |
|---|---|
| `req_group_backend.branch_pattern` | `{{需求分支命名模式}}`（需求分支命名约定） |
| `req_group_backend.mr_target_branch` | `{{MR目标分支}}`（预发基线 MR 目标分支） |
| `req_group_backend.repowiki_branch` | `{{repowiki分支}}`（repowiki 取证分支） |
| `req_group_backend.code_env` | `{{部署code_env}}`（zflow 构建发布 code_env） |
| `credential_files.cmdb_token` / `db_api_key` / `db_api_key_alt` / `apollo_apikey` / `apollo_portal_token` / `wiki` | LB「技能清单与凭据配置」各凭据文件路径（只存路径，内容不进配置；含 `~` 时 expanduser） |
