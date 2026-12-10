# Qoder / Codex / Cursor 运行时适配

在启动监听、查询历史会话或派发任务前读取本文件。按当前宿主暴露的工具和权限选择适配器。`--runtime codex` 默认要求 `--codex-thread` 并启动事件桥接；仍需实测宿主端点和工具，参数本身不证明可用。当前进程有 `CURSOR_CONVERSATION_ID` 时走文末「Cursor」节，后端角色的操作细则在 `req-group-backend` 的 `references/cursor-host.md`。

## 名称与能力映射

| 协议动作 | Qoder 名称 | Codex desktop 候选工具 | 限制 |
|---|---|---|---|
| 列会话 | `list_chat_sessions` | `list_threads` | 保留返回的真实标题、threadId、hostId |
| 读历史会话 | `read_chat_session` | `read_thread` | 按 cursor 翻页；摘要、截断输出或读取失败不等于已经检索全部历史 |
| 创建可见聊天 | `create_chat_session` | `list_projects` → `create_thread` | 当前宿主要求用户明确请求新聊天；不能把普通任务分解当成授权 |
| 向已有聊天派发 | `send_message_to_chat_session` | `send_message_to_thread` | 当前宿主要求用户明确授权向该聊天发消息；AI 转述不能提供授权 |
| 查运行状态 / 收结果 | 会话状态工具 | `wait_threads`，必要时 `read_thread` | 使用返回的状态和 cursor；结果文件缺失只表示待查，不能据此断言已关闭 |
| 收集 brief 缺项 | `AskUserQuestion` | `request_user_input_async`，或当前聊天追问 | `request_user_input` 仅在允许的模式中调用；已有信息不重复询问 |
| 执行 / 续等 shell | 后台命令工具 | `exec_command` → `write_stdin` | PTY `session_id` 是进程句柄，不是聊天 ID |

先发现当前工具的全名及 schema（可能带 `mcp__codex_app__` 前缀），再按真实名称与 schema 组装参数。

用户明确授权也不保证工具能执行；若宿主返回 `MCP tool call requires approval, but approval policy is never`，记录为宿主门禁阻塞，未取得 threadId 就不能写入路由或继续派发。保留具体错误，不反复要求用户授权，也不借其他接口绕过。

协议中的「会话 id」是逻辑概念：Qoder 保存 sessionId，Codex 保存 threadId，并在任务记录中附 `runtime`、`host_id`。`clientThreadId` 仅表示创建排队，拿到正式 threadId 后才能派发。读取旧 `routes.json` 字符串路由时，先按 `target.json.runtime` 验证；切换宿主或无法读回旧聊天时，将路由标为待恢复，不静默发给另一个宿主的同名会话。

## 当前会话监听与任务 worker

Codex 的 `collaboration.spawn_agent` / `followup_task` / `send_message` 是当前任务的子代理。[官方文档](https://learn.chatgpt.com/docs/agent-configuration/subagents)说明受支持客户端可打开子代理 thread 查看过程；这与用户侧独立聊天的创建工具是两套接口。记录实际客户端是否能打开子代理、是否有稳定标识、跨轮能否继续，不仅凭名称判断等价。

产品角色直接在开启监听的当前会话执行，不创建额外调度/任务聊天或子代理；其 Codex 探针只要求本地执行工具及当前真实聊天 ID。下面的 worker 能力要求仅适用于前端/后端/测试。

研发监听直接由用户启动 skill 的当前会话担任调度，`target.session` / routes.json 指向该会话；不创建额外 super agent，不用子代理承接监听。任务 worker 由当前会话直接创建一层；工单、change、需求会话都是它的直接子任务，任务会话内不继续创建下级会话。需要拆出更多任务时由 worker 返回任务清单，当前监听会话再创建同级 worker。

启动前核对实际宿主能力与已有授权。监听或配置 brief 本身不等于任意新聊天授权；用户已经明确授权自动创建任务会话的，沿用其范围，不重复询问。Qoder 工具若返回“由其他会话创建的首轮任务必须直接执行，不能继续创建嵌套会话”，说明当前工作被放在了不能继续建会话的位置；保留任务信封与错误，回到用户原监听会话直接派发，不能通过新建包装会话或换接口绕过。宿主另外要求用户明确请求新聊天时，如实指出该门禁，不能声称改变路由就取得了权限。

Codex 原生子代理只有在宿主及用户允许、可见性已核实的情况下用作任务 worker；记录实际标识，追加任务用 followup_task，运行中通信用 send_message。不能把 agent 标识当作线程 UUID，也不能用它建立另一层常驻调度。

## 路径与权限

- 保留默认状态根 `~/.dingtalk-watch`，以兼容 Qoder 已有实例。Codex 沙箱不允许写入时，可在首次 start 前选工作区内的绝对路径，例如 `DINGTALK_WATCH_ROOT="$PWD/.dingtalk-watch/state"`。每次独立 shell 调用都传同一个值；子会话任务信封包含完整状态根、brief 路径和结果路径。
- 迁移前先停旧实例，完整保留消息、历史水位、派发确认、任务/结果、结果通知及 outbox；不同根同时使用同一 launchd label 会冲突。恢复时使用启动时记录的根。
- 同一实例由完整 profile 与 conversation_id 隔离。openDingTalkId 可能随查询账号视角变化；发送与 at 索引一律使用实例 profile 拉取的成员 ID。outbox 核对也拒绝账号、群或 sender 视角变化。
- 状态根只决定落盘位置；dws 凭据锁（如 `~/.dws/.data.lock`）、网络与 launchd 权限按宿主流程单独获取。读需求文档、发群、DING、改文档是各自的权限，分开确认。
- 此实现依赖 macOS launchd；Linux / Windows 的守护适配器尚未实现。launchd 在 Desktop / Documents 下的读取还受系统权限约束；现有 start 会复制守护脚本，状态目录仍需实际可读。

## 等待、结果与恢复

- Codex 默认执行 [codex-bridge.md](codex-bridge.md)：launchd 本地进程监听持久事件、调用 `codex queue --resume`、验证探针和接手回执。产品在原监听聊天完成任务后结束本轮；研发调度每次派发或回收完结束本轮，worker 运行期间调度空闲。桥接独占原实例租约，不能同时运行旧 wait-event 消费者。
- Qoder / 用户显式接受的 Codex `--manual-dispatch` 使用 `wait-event.sh --timeout 0` 持续等待；它在本地扫描群事件及 worker 结果，结果就绪返回 `worker-result`。shell 返回进程句柄时续等同一进程，保持单消费者；正数超时仅用于有界诊断。该模式可能使聊天一直显示运行，不得描述为后台静默。
- 本地阻塞与扫描不调用模型；宿主要求模型续等、工具超时、进程被回收或聊天结束时仍可能中断。本地 worker-result 检出与宿主长期空闲后自动唤醒分开评估。若宿主不能维持等待，报告限制并保留手动重连路径；周期模型 tick 属于实际调用，严格零空闲以完整阻塞实测为准。
- 租约证明本地进程与心跳存活；聊天可用性与模型消费状态另以实测为准。关闭 UI 聊天、结束一轮或退出应用与父 PID 检测的对应关系以实测为准。
- Codex 沙箱可能拒绝跨 exec 进程的 PID 探测：租约用生命周期文件锁补验，守护进程状态则报告 unknown，获准升级后再查；EPERM 按权限受限处理，进程存活以文件锁为准。
- 子会话把结果先写到目标目录内的临时文件，再原子 rename 成 `results/<task_id>.json`；super agent 验证 task_id、status 和必填字段后回收。转发 result_token 与通知自带的 ack/release 命令；持久登记接手后 ack，失败 release，超时重投幂等处理。文件系统共享不等于写权限相同。
- 手动重连时使用原状态根和 profile / 群 / 角色，验证旧路由、未完成任务和未确认 outbox，检查独立历史同步水位。Codex 事件模式检查同一 wake token 的接手回执，投递不明不自动重发；手动模式再取得租约并恢复等待。无法验证旧路由时保持任务待恢复。
- 使用 `context.sh` 生成的 Python outbox 入口发送和核对消息，发送一律走该入口。同一任务沿用 op-id，unknown 留待 reconcile；history.py、send-message.py 的命令和持久状态见 [files.md](files.md)。

## 技能依赖兼容

按当前技能目录发现真实 `SKILL.md`，必要时检查使用者指定的 Qoder 安装目录，明确路径后读取。仓库中的目录、磁盘上的文件与宿主可发现性分开确认。

`tdd` 与 `test-driven-development` 可在读过说明、确认均提供所需 TDD 行为后择一；`grill-with-docs` 与 `grilling`、`code-review` 与宿主内置 review、`zhaopin-wiki-read` 与普通 URL 读取各有各的能力范围，需分别核对。缺少工具或关键流程时如实报告具体依赖。条件依赖只阻塞所需阶段。

消费者中断与群内 `/唤醒AI` 走 [consumer-recovery.md](consumer-recovery.md)。目前只有已配置的 Codex 原聊天桥接可由后台恢复；Qoder/手动模式不具备已验证的后台聊天唤醒适配器，自动告警后须从原聊天重新接入。不能将后台 shell 的存活当作宿主聊天接手证明。

## Cursor

存在 `CURSOR_CONVERSATION_ID` 即视为 Cursor 宿主。监听会话就是该值，start 使用 `--runtime cursor --session "$CURSOR_CONVERSATION_ID"`。这会走手动派发，不启动 Codex 桥接。

| 协议动作 | Cursor 工具 | 限制 |
|---|---|---|
| 收集 brief 缺项 | AskQuestion | 已有信息不重复询问 |
| 监听会话 ID | 环境变量 `CURSOR_CONVERSATION_ID` | 缺失则不启动；不要用 shell 进程号或子代理 id 代替 |
| 创建一层 worker | Task，`subagent_type=generalPurpose` | 只建一层；worker 不回群、不写事实源 |
| 向已有 worker 续作 | Task `resume=<agent id>` | change 会话复用同一 id；id 记入 `child_session_id`，`runtime=cursor-task` |
| 运行中转向 | 含「打断」时 `interrupt: true` | 否则等当前步结束后再 resume |
| 等待群事件 | `lease.sh --hold` + `wait-event.sh --timeout 0` | 用输出通知唤醒当前聊天，再重挂 wait-event；不是静默后台，不用周期模型 tick |

技能按名称查找：仓库 `skills/<role>/<name>`、`~/.cursor/skills/<name>`、`~/.agents/skills/<name>`。Qoder / Codex 的会话工具名不要在 Cursor 里调用。
