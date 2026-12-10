---
name: dingtalk-watch
description: 钉钉需求群 AI 协作流水线的监听与调度层：启停 launchd/dws 监听、按真实 @ 派发、任务队列与发送结果落盘、回收 worker 结果；Codex 通过后台事件桥接唤醒调度聊天，产品在开启监听的聊天内执行，研发通过独立任务聊天处理后回到空闲。由产品/前端/后端/测试角色 skill 调用；用户要求监听群、静默后台调度、查看监听状态、在群里代回复、停止或恢复监听时使用。
---

# dingtalk-watch

角色无关的监听与派发层。角色 skill 负责 brief 内容和群内行为；本 skill 负责守护实例、落盘、触发判定与调度。协议细节（身份行、口令、硬边界）见 `req-group-protocol`。

## 前置

- 读取 [references/runtime-adapters.md](references/runtime-adapters.md)，核对当前宿主的工具名、派发权限、状态目录和可见会话能力；未通过时在发上线公告前报告阻塞。`--runtime` 不会自动安装适配器。
- Codex 默认使用 [references/codex-bridge.md](references/codex-bridge.md) 的后台事件模式：先核对唤醒端点及聊天路由；产品、前端、后端均绑定用户开启监听的当前聊天并异步确认探针。禁止用无限 shell 等待、模型 tick 或 native agent 代替用户要求的静默监听和独立聊天。显式 `--manual-dispatch` 只用于用户接受的前台等待。
- req-group 的 DWS CLI 最低兼容基线为 **1.0.57 正式版**。先运行 `python3 <skill>/scripts/check-dws.py`；过低、预发布版或版本无法识别时先安装/升级，再验证。可用 `dws upgrade --format json` 更新；检查输出的 executable，避免 PATH 指向另一份旧 CLI。更新 skill 不等于更新 dws；升级 CLI 后停止并重新启动监听，使后台加载新版。该基线是当前已验证版本，不表示更早版本必然缺少全部能力。
- `dws` 已登录且当前 profile 为**本人**（AI 以此账号在群里发言）。`dws profile list --format json` 确认 `status=active`，否则按 dws skill 完成授权。
- macOS（launchd）。Shell 入口用 `bash <skill>/scripts/<name>.sh`，Python 入口用 `python3 <skill>/scripts/<name>.py`；`<skill>` 指本 SKILL.md 所在目录。

## start

启动按 req-group-protocol 的 [固定监听实例协调](../req-group-protocol/references/listener-coordination.md) 执行。正常监听不依赖自建服务配置；保留 DWS 版本、登录、群成员及权限核验。新事实源绑定当前创建实例；已有群的写入绑定及换机需要明确交接。后台脚本处理钉钉协作请求/回执，不为内部凭据创建模型任务；固定写入实例离线则等待恢复。

1. 让角色 skill 先产出 brief 文件（缺必填项时由角色 skill 向用户收集），再执行：

```bash
bash <skill>/scripts/start.sh "<群名>" --role product|frontend|backend|qa \
  --runtime <qoder|codex|...> --workspace "$PWD" \
  --session <当前真实会话 id> [--brief <brief 文件>] [--profile <corpId:userId>] \
  [--since "YYYY-MM-DD HH:MM:SS"] \
  [--codex-thread <聊天UUID> | --manual-dispatch] [--requirement-url <本次需求链接>] [--create-group]
```

2. 脚本做的事：解析群 `conversation_id`（群名必须唯一精确匹配）与本人 `openDingTalkId`；拉群成员；扫最近 200 条消息里的上线/停止公告建在线 AI 名册；创建并缓存「思考中」「已完成」文字表情；写 `target.json`；首次预填最近 20 条 transcript，未标「已完成」的 @本人 成为积压触发；装载 launchd，最多等待 60s 检查 ready；新实例通过 outbox 发上线公告，输出实例 JSON。`ready_with_history_error` 表示长连可接收，但历史尚未补齐；检查 `history_sync` 后再报告恢复范围。
3. 把输出中的 `self_name`、`group_title`、`role` 复述给用户确认身份无误。
4. 同群同账号重复 start 复用实例、沿用已发公告；运行中实例换角色会被拒绝，需先 stop。
5. Codex 事件模式由桥接持有租约、提交事件并等待接手回执；所有角色 start 异步排入探针后结束当前轮，后续探针回执才证明就绪；不要在当前聊天阻塞等待自己的探针。恢复沿用原状态根、profile / 群 / 角色、路由及未完成任务，按 codex-bridge.md 排查；守护进程启动不证明聊天恢复成功。Qoder / 显式手动模式按下文取得会话租约、消费积压。
6. start 不再接受 `--dispatch`：事件始终由用户开启监听的当前会话接手；super agent 仅是当前会话的调度职责，不新建会话。产品直接执行，前端/后端从当前会话直接创建一层任务 worker。
7. 产品 start 自动调用协议初始化脚本，创建群名目录和七份文档，发目录并钉住；每个 `--requirement-url` 另发仅含链接的消息并钉住。Codex 所有角色的 `--session` 与 `--codex-thread` 必须同为当前真实聊天 UUID；返回 pending 探针时结束本轮，由该聊天接探针后公告上线。
8. 产品明确建群且有需求文档时传 `--create-group`，位置参数为需求名；该分支的企业与默认成员从统一配置 `corp.corp_id` / `corp.corp_name` / `requirement_group.default_members` 读取（见文末「统一配置」），经 `create-requirement-group.py` 建群并持久保存 ID。仅产品可用，缺链接或企业不匹配时失败。新群先通过 `--prepare-only` 建事实源，监听与探针就绪后由 `publish-product-startup.py` 依次公告上线、发送并钉住需求链接、发送并钉住事实源入口；进度保存在 `product-publication.json`。同名已有群不自动复用，创建结果未知不重建。

上线公告与产品链接发布成功后，脚本持久入队一次本地 `readiness_check`，由当前监听会话执行 req-group-protocol 的 [自动接入流程](../req-group-protocol/references/automatic-intake.md)。它不是群消息，不打表情；缺材料记录等待并结束，不循环模型检查。

定位事实源后按协议 shared-stage.py observe 注册控制文档。后台独立核验远端阶段，只在新阶段版本、可接手通知或故障恢复时入队 stage_update；当前监听会话消费该事件，同步已有授权的结果，不把它当成新的真人口令。安装新版后重启监听以加载含 stage_watch 的完整运行包。

升级 skill、重启已有实例或停止清理时，读取 [升级迁移与停止清理](references/state-lifecycle.md)。启动会先核验版本并完成可恢复迁移；本人 `/停止监听` 与 `stop.sh` 自动触发安全清理，保留重启、防重和未知副作用核对所需的业务证据。通过 `status.sh --json` 核对迁移和清理结果。

## 角色发现

AI 角色由公告发现，在线证据有时效：start 发 `已上线`，stop 发 `已停止`。`context.sh` 的 `## 在线 AI` 节把 start 时扫到的名册与 transcript 里之后的公告合并，按发送人取最新一条，列出每个在线 AI 的姓名、角色、openId。角色 skill 用它判断群里有没有产品 / 前端 / 后端 / 测试 AI，以及 @对方 AI 时用哪个 openId。公告是普通群消息，真人也看得见。名册默认 24 小时过期，新的角色身份行消息刷新证据；过期标为待核验，不能当在线。详见 [恢复与互调边界](references/recovery.md)。

## 断档回填与积压

守护进程在 `[event] ready` 时调用 `history.py`，之后由独立后台线程约每 60 秒补历史；失败从 5 秒起指数退避、最长 300 秒，成功后恢复正常间隔，不依赖重连、新消息或模型唤醒。用独立历史水位与重叠窗口补齐消息。live、历史和 outbox 共用持久化 messageId 去重入口；更晚的 live 消息不会把历史水位向前推。历史抓取或分页完整性核验失败时保留原水位，补齐范围以核验结果为准。

回填中命中触发、且本人未标「已完成」的消息进入 events；租约不在线时标为积压。自发 AI 消息只补入 transcript，跳过触发判定。首次同步的范围、显式旧窗口修复、完整性条件及延迟边界见 [references/files.md](references/files.md) 的「历史同步」。同步覆盖范围以窗口内历史为准，更长延迟单独说明。

## @ 判定

先排除本账号的 AI 回声，再识别真人或其他 AI 的真实 @；本人发送也适用，不限制 @ 的位置、顺序或所在行。真实 @ 以服务端索引为证，仅保留本人开头手打 @自己（可带同名括号）的兼容入口；其他发送者的文字投影不是 @ 证据。实时监听、延迟索引复查、历史回填共用同一规则；判定原因保存在 transcript 的 `trigger_decision`。规则、查询延迟及漏消息预览/补入见 [references/files.md](references/files.md) 的「触发规则」和「升级与漏触发修复」。

## Codex 事件调度

遵循 [references/codex-bridge.md](references/codex-bridge.md) 的启动、接手、回执与恢复流程。后台仅在真实触发和 worker 结果到达时提交本地持久唤醒；普通消息只记 transcript。产品聊天登记任务后直接执行，完成或明确阻塞后确认快照；前端/后端调度创建独立可见 worker 后结束本轮，结果到达再被唤醒；完成回群与记账后返回空闲。处理过程中复查 stopped，停止后不发起新副作用。

每次唤醒使用提示里的 receive / complete 命令。快照 ack、结果 ack、本轮 complete 和业务 done 是独立状态。不得把命令退出 0、租约在线或探针已入队当成“聊天已接手”。

## 输入与任务收尾

每次输入接手、长任务交接和结果收尾读取 [task-handoff.md](references/task-handoff.md)：用任务/跳过证据交接快照，研发交接后立即结束当前唤醒，产品在当前会话执行；实际进度与公共问题待补记均持久化。

## Qoder / 显式手动模式的哨兵循环

仅在此模式中，start 返回 ready_pending_consumer。当前会话先取得**租约**，再挂 wait-event；用 status 核对 consumer.state=ready 才算完成接管。Codex 事件模式跳过本节及其会话租约步骤。

后台任务常驻租约（随其父进程退出；聊天生命周期限制见运行时适配）：

```bash
bash <skill>/scripts/lease.sh --hold "<群名>"
```

循环取事件：

```bash
bash <skill>/scripts/wait-event.sh "<群名>" --timeout 0
```

- 默认 `--timeout 0` 持续等待。脚本同时扫描群触发与已落盘的 worker 结果，无需用周期 tick 唤醒模型查任务；拿到进程句柄后续等同一进程，保持单消费者。只有有界诊断时设置正数超时，`heartbeat` 本身不代表有业务待处理。
- 返回 `{"type":"message",...}` → 派发到群 super agent 会话（见下）。
- 返回 `{"type":"worker-result",...}` → 通知对应 super agent 回收结果（沿用已有 worker）。转发 `result_token` 及返回的 ack/release 命令；接手结果后确认，派发失败释放，超时重投按 task_id 复用。详细契约见 [references/files.md](references/files.md)。
- 返回 `{"type":"stopped",...}` → 告知用户已停止，退出循环并释放租约。
- 每条返回都带 `lease` 字段（`online` / `stale` / `offline`）：不是 `online` 说明本会话没持有租约，按「哨兵掉线」重新接管。
- 处理完一轮后立即重挂 `wait-event`（租约常驻，只重挂 wait-event）。本地阻塞与文件扫描不调用模型；宿主能否在长期空闲后恢复模型执行仍需验证，自动恢复聊天以实测为准。

### 哨兵租约

租约只证明持有进程存活；实际消费能力另查 consumer 状态：

- `lease.sh --hold` 在后台常驻，每 15s 续一次心跳写进 `sentinel.json`；持有者进程监测父进程并在其消失时退出；父进程不一定等同聊天生命周期，关闭 UI 是否被感知须按运行时验证。
- `wait-event.sh` 每次取到事件就退出，AI 处理期间并没有 wait-event 在跑。若由它持有在线态，处理窗口里就会被误判成掉线——误发「监听会话已结束」、把触发误标积压。所以在线态归租约，`wait-event` 只负责取事件。
- 租约状态：`online`（心跳新鲜）、`stale`（持有进程还在但心跳超过 90s，视为卡住）、`offline`（没有租约或持有进程已退）。沙箱拒绝 PID 探测时，以 holder 持有的生命周期文件锁验证存活；释放进程被拒时保留租约记录并报告失败。
- wait-event 写入 waiting 状态及进程心跳；返回事件后转 processing，不因等待进程退出而误判。处理中用 task_state.py progress 记录实际进展，按 [consumer-recovery.md](references/consumer-recovery.md) 的观察与告警阈值判断；输入交接完成或等待超时后为 needs_wait，应立即重新挂等待。只有租约、没有等待或处理记录时显示 consumer_not_attached。
- 同一实例只允许一个 holder；在线接管先 --release，成功取得租约才清掉上一轮的告警标记，使下一轮失联能重新告警。
- `lease.sh --status` 查状态，`lease.sh --release` 主动释放；`stop.sh` 与群内 `/停止监听` 也会释放。

### 哨兵掉线

哨兵依赖当前运行时中的执行进程；有已配置的外部唤醒桥接时可自动恢复，否则恢复聊天走手动重连。进程存活与聊天在线分开判断。掉线时的表现与处置：

- 守护进程（launchd + dws 长连）仍在运行时，群消息继续落盘，可读取的历史消息在重连时回填；远端读取失败或历史不可用时，完整性以回填结果为准。`status.sh` 显示 `status=running` 但 `sentinel=offline`（或 `stale`）、`backlog>0`。
- 后台根据实际 consumer 状态独立监督，宽限后尝试恢复或通过 outbox 发送一次受阻告警；即使租约仍在线、没有新消息，也能发现消费者中断。恢复路径与去重规则见 consumer-recovery.md。
- 掉线期间到达的触发在 events 里标 `backlog`；恢复后按积压规则处理（真人已答的直接跳过）。
- 恢复：在用户继续监听的当前会话重新 `start` 同一群（复用实例、沿用已发公告），后台起 `lease.sh --hold` 接管哨兵并补处理遗留触发；接管以重新 start、租约及 consumer.state=ready 为准。切换会话前按下节处理旧消费者。

### 当前监听会话

1. start 必须传当前宿主提供的真实 `--session`，脚本把 routes.json 绑定该会话。Codex 同时传相同的 `--codex-thread`。路由缺失时恢复为 target.session；不能因此新建 super agent。
2. 收到事件后在当前会话直接读取 `context.sh --claim` 的上下文，按 message_id 去重登记任务；不要向另一个调度会话转发本事件。
3. 产品在当前会话执行；研发由当前会话创建一层 worker，并持久化 task_id、worker ID、结果路径后 ack 快照。worker 结果由当前会话回收；当前会话统一回群、DING、写事实源和打标。
4. 旧路由指向另一个 super agent 时，先核对并保存未完成任务、结果、outbox 和 active wake；结束旧消费者/释放 lease，再从用户当前会话重跑 start。活动 wake 留在原聊天完成或恢复后才能改路由，不把尚未接手的任务丢掉。

### 前端/后端子会话（worker）

1. 每个触发先登记进任务队列（`tasks.json`，`status=pending`）；super agent 按协议「任务队列」规则读队列、自行判断执行顺序，一次执行一个任务（取下一个建子会话），完成后取下一个。
2. 当前监听会话直接创建当前项目内的一层可见 worker，标题 `<群名>-<角色>-<task_id>`，工作区同 super agent。不再创建中间调度聊天；worker 不继续建下级会话。获准使用 native agent 时只作为任务 worker，并登记真实 agent 标识。
3. 子会话只执行任务并写任务信封中的绝对结果路径 `<实际状态根>/<watch-id>/results/<task_id>.json`；群内发言、DING、事实源写入、阶段推进、merge/部署全部由 super agent 完成。
4. super agent 把 task_id、触发消息、子会话 id、状态写入 `tasks.json`；子会话完成后写结果文件。
5. 子会话创建被宿主明确拒绝时，当前会话保存具体错误、任务信封和已完成步骤，按 runtime-adapters 处理；创建结果不明先查原任务，不能重复创建。

## super agent 与子会话

产品直接执行并记 tasks，无 child_session_id；下面的 worker 规则仅适用于前端/后端，以及迁移前已存在的产品 worker 结果回收。

- 当前监听会话（承担 super agent 调度职责）是本角色在群里的唯一代表：群消息、DING、事实源写入、表情、cursor 都由它做。
- 子会话是 super agent 的工具，不是新的群角色；发言、身份行、DING 均由 super agent 承担。
- 任务信封：`task_id`、触发消息 id、角色、目标、输入（事实源目录 URL / 当前阶段 / brief 摘录 / 材料 / 相关 transcript）、硬边界、期望输出（结论 / 工件链接 / 建议写入的方案节 / 待确认问题）。
- 结果文件字段：`task_id` `status`（done / blocked / failed）`summary` `artifacts` `proposed_sections` `open_questions` `next_step`。
- 收到 `worker-result` 后读 `tasks.json` 与指定结果文件，核对任务身份和结果字段；先持久化接手记录，再确认结果通知。成功结果按角色协议汇总、回群并打标；blocked/failed 结果由 super agent 按结果文件判断重试、换方式，或按协议「升级」规则转真人。结果通知的 ack 与回群成功分开确认；保存后续副作用状态，running 任务继续等结果文件事件。
- 每个触发都创建子会话执行，包括简单问答；super agent 只负责沟通、调度、汇总和写事实源。

## 处理事件时必须遵守

- 状态标识的机制：start 时创建「思考中」「已完成」两个文字表情。Codex `receive`／手动 `context.sh --claim` 在接手本批实时消息时自动打「思考中」；后台预占和上下文预览不打标。失败记入 `mark-errors.json` 并继续处理，补标用 `mark.sh ... thinking`，回复送达后用 `mark.sh ... done`。回填以「本人已打已完成」判定该触发已处理（真人也可手动点「已完成」表示 AI 可跳过）。打标时机按协议「状态标识」规则。
- `## 触发消息` 里标【积压】的是没人消费时到达的 @本人（租约离线或心跳过期）：先看它之后的对话，真人已经回答过的直接跳过；决定回复的先 `mark.sh ... thinking` 再处理。提示里附的「之后的真人发言」摘录（最多 5 条）只是线索，是否已回答由 AI 判断。

- 回群使用 `context.sh` 给出的 `send-message.py` 命令和固定任务 op-id，正文首行保留身份行（产品初始化脚本的纯需求链接消息例外，见协议）。只有 outbox 返回 `status=reconciled` 与 `message_id` 后才确认已回群、打「已完成」或把该消息转 DING；`unknown` 保留，沿用同一 op-id 执行 `--reconcile`，重发一律沿用同一 op-id。发送/核对命令及状态边界见 [references/files.md](references/files.md) 的「发送 outbox」。
- 发真实 @ 时同时声明收件人 ID 和正文占位符。统一 wrapper 会去重 ID、补齐缺少的 `<@openDingTalkId>`，保留首行身份和事实源入口位置；不要依赖当前 dws 自动补齐。已有 unknown 操作不会因升级脚本而重发，先按原记录核对。
- 等真人处理的消息（升级、升级类问题、方案产出、关口提示）按协议「DING 自己」「兜底」规则处理，转 DING 的命令见唤醒提示。
- 使用本轮输出的 `task_state.py handoff <snapshot-token>` 校验并确认任务/跳过证据及 issue_review，再 complete 本次唤醒。产品须完成或明确阻塞，研发须可靠交接；业务完成后再打「已完成」。低层 context --ack 不代替交接校验。
- 同一快照可一次 ack：产品须全部处理或记录明确阻塞，研发可批量持久化登记；只确认该快照的消息，后续到达或延迟命中的触发保留待处理。

## 消费端恢复

群内任意真人可发 `@目标成员 /唤醒AI`。由后台控制事件处理，检查原消费者并在安全条件下恢复原聊天；重复请求合并，已停止实例不自动拉起。自动健康检查也覆盖“租约在线但消费者未挂接”。口令、状态边界、回执及排查见 [references/consumer-recovery.md](references/consumer-recovery.md)，处理消费中断或恢复反馈时读取。

## stop / status

```bash
bash <skill>/scripts/stop.sh "<群名>"      # 或 --all
bash <skill>/scripts/status.sh [--json]   # 群、本人、角色、super agent 会话、运行态、最近事件、积压数
```

`status` 是守护进程运行态，`sentinel` 是租约状态（`online` / `stale` / `offline`）。`consumer` 按模式检查实际消费能力：Codex 看桥接进程、探针回执、唤醒投递与关联任务的实际进展，不要求 wait-event；手动模式看 waiting/processing 记录及任务进度。`consumer_supervisor` 另含自动检查及恢复请求状态。`readiness=ready` 要求守护运行、消费者就绪且无接收链路告警；租约在线不足以宣称监听正常。`pending_age_sec` 是最老未 ack 触发的等待秒数，仅表示尚未完成交接，不能据此断言未接手；已接手任务的完成情况另看 activity/tasks/results。

同时核对 `history_sync`、`history_poll` 和 `at_index`：历史错误或索引错误表示接收链路降级，查看保留的水位、待核验数量及下次重试时间；不能把长连 running 报成消息已完整收齐。后台定时仅执行脚本查询，普通消息不唤醒模型。

守护进程探测被沙箱拒绝时，`status=unknown`，在获准的权限上下文中重查；权限不足与已停止分开报告。

- 群内本人发送 `/停止监听` 由守护进程直接处理，不经 AI；哨兵会在下一次 `wait-event` 收到 `stopped`。本人消息的回推不稳定（实测约半数丢失），实时没反应就用 `stop.sh`，后台近期读取和完整回填也会检查停止口令；远端查询失败时不能承诺生效时间。回填只认本次 start 之后发出的口令。
- stop 两条路径都通过 outbox 尝试发送 `[本人的AI·角色] 已停止`，写入 `stopped` 并释放租约；公告结果 unknown 时照常停止，公告沿用原 op-id 核对。系统公告的 accepted 仅表示接口受理，尚不是消息回读确认。
- 排障看 `~/.dingtalk-watch/<watch-id>/watch.log`。

## 资源

- `scripts/`：`start.sh` `stop.sh` `status.sh` `lease.sh` `wait-event.sh` `context.sh` `mark.sh` `route.sh`；`watch.sh` + `watch_filter.py` + `watch_common.py` 是 launchd 调用的守护进程本体，人工操作走 `start.sh` / `stop.sh`。`history.py` 管历史补齐，`send-message.py` 管发送 outbox，`result_events.py` 管结果通知。
- [references/codex-bridge.md](references/codex-bridge.md)：Codex 默认事件模式；`codex-bridge.sh` 管 launchd，`codex_bridge.py` 管探针、持久唤醒、接手确认及显式恢复。
- [references/runtime-adapters.md](references/runtime-adapters.md)：Qoder / Codex / Cursor 工具名、会话标识、权限、路径、结果与恢复兼容；启动和派发前读。Cursor 后端细则在 req-group-backend 的 `references/cursor-host.md`。
- [references/files.md](references/files.md)：落盘契约、历史同步与发送核对命令、worker-result 回收、游标及触发规则；修复历史缺口、处理 unknown 发送或排查重复派发/结果未回收时读。

### 后台运行依赖与历史缺口

- start 将脚本目录的 Python/Shell 文件打包到 WATCH_ROOT/bin 的不可变版本目录，隔离导入检查通过后才交给 launchd。运行中的旧 bundle 不会热替换；提示 bundle changed 时先 stop 再从当前聊天 start，保留 tasks/outbox，按原任务恢复。更新 skill 文件本身不代表线上进程已加载新版。
- 完整历史回填和近期消息发现独立运行、独立退避。近期路径只读最新一页（100 条），使用相同的 @ 证据、身份判断、持久去重及停止规则；不推进 history_synced_until。多于一页或远端不可见的消息仍可能留下缺口，必须由完整回填补齐。
- history-sync.json 的水位和错误描述完整性；recent-history.json / recent-poll.json 只描述近期读取。近期成功不能清掉旧缺口告警，不按最后一条 createTime 猜测分页游标。分页停滞仍需 dws／网关修复，skill 负责隔离阻塞并持续补齐。

任务结案必须核验 effects 回执；上线收尾和 unknown 发送由后台持久续办。执行与字段见 [references/recovery.md](references/recovery.md)，不要只凭 checkpoint 标 done。

## 统一配置

本 skill 脚本从 `~/.zhaopin/team-config.yaml` 读取以下配置键（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖路径；缺失即报错，无硬编码回退）：

| 配置键 | 用途 | 读取方 |
|---|---|---|
| `corp.corp_id` | 默认成员所属企业 ID，建群时校验 profile 企业 | `scripts/create-requirement-group.py` |
| `corp.corp_name` | 企业名称（校验失败提示用） | `scripts/create-requirement-group.py` |
| `requirement_group.default_members` | 建群默认成员 `[{name,user_id}]` | `scripts/create-requirement-group.py` |
| `dingtalk_watch.ledger_node_id` | 公共问题台账「问题与升级方案」文档节点 ID | `scripts/task_state.py` |

纯 Markdown 流程需要上述值时，执行前先取：`python3 ~/.zhaopin/team_config.py get <key>`（对象/数组输出 JSON）。
