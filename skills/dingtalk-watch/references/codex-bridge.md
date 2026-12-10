# Codex 后台事件桥接

目标流程：launchd/dws 静默收群消息 → 真实 @ 落盘 → 桥接唤醒聊天 → 产品在原监听聊天执行并回群，前端/后端由原监听聊天直接创建一层 worker 并回收 → 记账并结束本轮。普通消息只存 transcript；空闲时仅本地进程扫描文件，不提交模型请求。初始化探针、上线后一次本地材料检查、真实触发、worker 结果和人工恢复会调用模型。

## 启动前验证

1. 所有角色使用用户开启监听的当前真实聊天 ID；研发按 runtime-adapters.md 核对后续任务 worker 创建能力及已有授权。复用已授权的范围，不重复询问。使用真实 threadId、hostId、项目及工作区；native agent 名称和 shell session_id 不能作为路由。
2. 确认本机 CLI 支持 `codex queue --resume`，并能连接**服务于目标聊天**的 app-server。运行 `python3 <skill>/scripts/codex_bridge.py doctor`。默认入口需 `codex app-server daemon version` 成功；已有本地端点也可用 `--remote unix:///绝对路径`。doctor 仅检查先决条件。
3. 没有共享 daemon 时，先检查宿主是否支持。`codex app-server daemon start` 可启动共享服务，但另起 daemon 不保证它与桌面内嵌服务共享工具和运行态；不能将“服务已启动”视为桌面唤醒已通过。不得借此绕过宿主审批。
4. 当前监听聊天直接接手调度，不建立新的 super agent，也不把监听交给子代理。start 异步启动探针后结束本轮，探针随后唤醒同一聊天；禁止阻塞等待当前聊天自己的探针。

所有角色首次启动（无需另建调度聊天）：

```bash
bash <skill>/scripts/start.sh "<群名>" --role <product|frontend|backend|qa> --runtime codex \
  --workspace "<工作区绝对路径>" --brief "<brief绝对路径>" \
  --profile "<corpId:userId>" --session "<当前监听聊天UUID>" --codex-thread "<当前监听聊天UUID>"
```

所有角色 start 都绑定当前聊天并异步启动探针；产品还会先建事实源、发送并钉住入口及需求链接，再启动传输。产品的 `--requirement-url` 可重复，无链接时省略。`ready_pending_probe` 表示还未验证唤醒：结束当前轮后，探针才能在本聊天执行。探针本身只验证本地能力；complete 后后台依据持久 probe_token 自动收尾；`announce-ready` 也可手动触发同一幂等续办，验证 ready/probe/stopped 后以固定 op-id 公告上线。收尾成功还会通过 queue-readiness.py 入队一次本地材料检查，由下一轮业务唤醒执行协议自动接入；不是在探针内拆解。收尾中断会自动退避重试，连续三次异常唤醒一次；可重跑同一命令核对原 outbox 与本地事件，详见 [recovery.md](recovery.md)。

明确新建群的产品启动追加 `--create-group`，且必须提供需求文档链接；此分支先建群和事实源文档，暂不发布链接。探针后的 `announce-ready` 自动按「上线公告 → 需求链接及钉住 → 事实源链接及钉住」完成发布；检查 `fact-source.json` 的 `pinned` 和 `requirement_links`，pending 时不能报告链接已钉住。

已有实例切换：先处理完旧 wake 与任务，结束旧 wait-event 消费者并释放 lease；保留原状态目录和 dws 传输，在要继续监听的当前聊天重跑上面的完整 start 命令，使 target.session 和桥接绑定同一个真实 UUID。不会新建聊天。仅维护已经绑定到当前聊天的桥接时可执行：

```bash
# 先核对 target.session 为当前监听聊天 UUID，保留任务/发送记录
bash <skill>/scripts/codex-bridge.sh start <watch-id> --async-probe --thread <当前监听聊天UUID>
bash <skill>/scripts/route.sh set <watch-id> <当前监听聊天UUID>
```

桥接由 `com.dingtalk-watch.codex.<watch-id>` 独立 launchd 服务持有实例 lease。它先发本地探针；目标聊天必须实际执行 receive，发现本角色所需工具并持久化能力证据，再 complete。探针不访问钉钉、不创建 worker。所有角色使用 `--async-probe` 返回后结束本轮，不能阻塞等待自己的探针。若仍无回执，应查同一 token，不自动重投。**探针未通过，不能宣称已启用静默调度；首次 start 不发上线公告。** 只有通过后才投递业务事件。

能力证据包含真实 thread_id，以及当前可用工具全名：产品为 exec_command，前端/后端为 list_projects、create_thread、send_message_to_thread、wait_threads。这是本轮自检；首次业务处理仍须确认实际回复和最终 idle；研发还需确认 worker 的真实 threadId 与结果回收。共享 daemon 与桌面聊天的兼容性、退出应用及电脑重启后的恢复要分别实测。

## 每次唤醒

按提示先执行 receive，校验 thread_id；receive 在本批实时原消息上自动打「思考中」，然后读取 context_file / results 并按角色执行。预占／投递阶段不打标。检查返回的 thinking_marks；失败时继续处理并按 mark-errors.json 补标。积压判定需要处理后，在分析前显式打标；探针、本地事件和仅结果回收不打表情。

产品：在当前监听聊天按 trigger_message_id 去重登记 tasks（runtime=codex-inline，无 child_session_id），逐项处理到完成或明确阻塞，保存写入/发送进度及 issue_review，按 [task-handoff.md](task-handoff.md) handoff 快照；不能只登记 running 就结束。调用 complete 后结束本轮，后台继续等待真实事件。

前端/后端：

1. 按 trigger_message_id 去重，将新任务原子写入 tasks.json。此时尚未确认快照；须完成以下可靠交接，重投复用原任务与 worker。
2. 依据队列规则启动一个 pending 任务。先写任务信封与创建状态，再由当前监听聊天直接通过可见聊天工具创建同一项目内的一层 worker，持久化返回的 threadId/hostId。创建结果不明时先查聊天，禁止盲目重复创建。排队的 clientThreadId 不能冒充正式 threadId。
3. worker 只做任务并把结果原子写入指定绝对路径，不创建更多子会话；需要新任务时回传清单，由当前监听会话创建同级 worker。调度不等待 worker：持久化 running 和实际创建回执，按 [task-handoff.md](task-handoff.md) 校验并 handoff 快照，再 complete 本次唤醒，结束本轮。后台收到新 @ 或结果后再次唤醒同一调度聊天。
4. 回收时验证 task_id、结果 SHA256 和字段；先持久化接手记录，再 ack 结果通知。由调度按角色技能写事实源、回群、打标及记账；按 task-handoff.md 保存本结果版本的 result_reviews，再启动下一个 pending 或记录明确阻塞。取消任务的结果不再执行副作用。
5. complete 会核验本次 snapshot 有可靠交接回执，且 snapshot 和 result token 均已 ack。它只确认本轮接手，不会把 running 任务设为 done。回群完成另以 outbox reconciled 和任务状态为准。完成后结束本轮，不挂 wait-event、不持有会话 lease、不用周期模型 tick。

先持久化任务和副作用进度再 ack；已 ack 但尚未完成的任务仍需恢复。桥接没有自动重试业务副作用，发送 unknown 沿用原 op-id 核对。worker 没有写出结果时，任务保留 running；用户查询或恢复时用 wait_threads/read_thread 诊断，不用定时模型轮询冒充事件唤醒。

## 状态、故障与恢复

```bash
bash <skill>/scripts/codex-bridge.sh status <watch-id>
bash <skill>/scripts/status.sh --json
```

分别看传输 status、桥接 bridge、probe_verified、wake_status、activity 与 tasks。`sentinel=online` 只证明消费者进程在线；`submitted` 只证明投递命令返回，不证明聊天接手；必须有 received / completed 回执。`stalled=true` 表示接手等待或实际进度达到告警阈值，不是总执行时长超过五分钟。具体阶段、默认阈值与配置见 [consumer-recovery.md](consumer-recovery.md)。

需要重新验证闲置唤醒时，先确认目标聊天 idle 且没有 active_token，再执行 `python3 <skill>/scripts/codex_bridge.py --watch-dir <实例绝对路径> probe`。后台将创建新探针；旧探针回执不能替代新一轮验证。

| wake_status | 恢复方式 |
|---|---|
| prepared | 进程重启后自动提交一次 |
| enqueue_started / delivery_unknown | 可能已经入队；查目标聊天及回执，禁止自动重发 |
| submitted | 等待同一 token 接手；无回执时检查端点、工具及聊天状态 |
| received | 已接手；恢复任务与副作用进度，不能重复创建 worker |
| completed / idle | 本轮输入已确认，等待下一条真实事件 |

`codex queue --resume` 在恢复失败时可能警告但退出 0。桥接将警告、非零退出、超时都保留为 delivery_unknown；不 ack 群消息，不生成新 token 反复投递。确认目标聊天空闲且原投递未在执行后，可显式重投**同一** token：

```bash
python3 <skill>/scripts/codex_bridge.py --watch-dir <实例绝对路径> \
  retry <token> --confirmed-idle
```

retry 中的确认应来自实际聊天检查，不是猜测。接手命令和业务任务均须幂等。实例 profile/群/watch_id 变化会拒绝运行；有未完成唤醒时禁止更换目标或配置。重连沿用原状态目录、路由、消息确认、任务、结果及 outbox；崩溃发生在领取快照但尚未保存 wake 时，旧领取到期后可重取。

停止整个监听用 stop.sh（同时停止桥接和 dws）。只维护桥接用 `codex-bridge.sh stop <watch-id>`，保留持久数据。群内本人 `/停止监听` 的 stopped 标记也使桥接退出；接手中的调度在任何新副作用前复查 stopped，已发出的模型请求无法由本地文件撤销。

无法通过宿主探针时如实报告阻塞；只有用户明确接受前台等待才使用 `start --runtime codex --manual-dispatch`。该模式会使聊天保持运行态，不能称为静默后台。

实现依据：[Codex queue](https://learn.chatgpt.com/docs/developer-commands#codex-queue)、[App Server](https://learn.chatgpt.com/docs/app-server)、[Hooks 的空闲限制](https://learn.chatgpt.com/docs/hooks)。命令是否存在、端点及工具能力以当前机器验证为准。

原聊天漏接手／桥接掉线时，接收进程中的 consumer_supervisor 独立监督，并接受群内真实 @ 的 `/唤醒AI`。它只恢复已登记的原桥接，按 last_receipt 验证原聊天接手；不清除未知 wake。详见 [consumer-recovery.md](consumer-recovery.md)。
