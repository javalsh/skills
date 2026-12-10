# 落盘文件与触发规则

根目录 `~/.dingtalk-watch/`（可用环境变量 `DINGTALK_WATCH_ROOT` 覆盖，用于隔离测试或沙箱中的可写状态根）。路径不含运行时名，Qoder 与 Codex 共用。

```
~/.dingtalk-watch/
  routes.json                 # {"<watch-id>": "<sessionId>"}，用户开启监听的当前会话
  <watch-id>/                 # 新实例为 v2-<完整 profile 与 conversation_id 的 SHA256 前24位>；身份匹配的旧目录继续复用
    target.json
    brief.md                  # 角色 skill 写入，可随时编辑，下次唤醒生效
    transcript.ndjson         # 群消息记录
    history-sync.json         # 独立历史水位、查询范围与最近错误
    history-poll.json         # syncing/idle/retrying、连续失败数、下次尝试时间
    at-index-state.json       # 候选数、索引错误、最老候选及下次查询时间
    events.ndjson             # 触发消息 + stopped 标记
    cursor                    # 整数：增量上下文已确认到的 seq，待派发状态另由 acknowledged.json 记录
    acknowledged.json         # 已确认派发的 message_id 集合
    dispatch-claims.json       # message_id → token / expires_at
    snapshots/                # 快照令牌及其触发 message_ids、最大 seq
    marked.txt                # 接手入口／--mark-thinking 已成功打标的 message_id，防重复
    mark-errors.json          # 自动打标失败或超时；补标不阻断问题处理
    handoffs/                 # snapshot token → task/skip 决策及检查结果
    issue-reports.json        # issue_key → pending/recorded，失败待补记
    history-health.json      # 当前健康告警及最近 50 次告警/恢复转换
    tasks.json                # 当前监听会话的任务表
    results/                  # 子会话结果：<task_id>.json
    result-delivery.json      # task_id:结果SHA256 → 通知 token / expires_at / acked
    codex-bridge/             # Codex 事件模式；详见 codex-bridge.md
      config.json             # 账号/群/实例身份、thread_id、CLI/端点、enabled
      state.json              # active_token、probe_verified、probe_token
      heartbeat.json          # 本地桥接 PID 与心跳
      wakes/<token>.json      # 持久输入、投递状态、接手及能力回执
      wakes/<token>.md        # 已领取群消息的上下文
      bin/                    # 此实例的 launchd 运行脚本副本
    codex-bridge.log
    outbox/                   # SHA256(op-id).json：发送前的持久请求及接受/回读状态
    outbox-message-claims.json # messageId → op-id，保证每个回复只归属一个操作
    announce-last.json         # 最近一次上线/停止公告的本地输出
    ready                     # 长连已就绪；历史完整性以 history-sync.json 为准
    sentinel.json             # 哨兵租约：{"pid","watch_dir","started_at","heartbeat_at"}；持有者退出即删除
    sentinel_alert.json       # 本次掉线告警的 op-id/状态；取得租约即删除
    watch.pid
    watch.log
~/Library/LaunchAgents/com.dingtalk-watch.<watch-id>.plist
~/Library/LaunchAgents/com.dingtalk-watch.codex.<watch-id>.plist
```

## target.json

`watch_id` `group_title` `conversation_id` `profile` `self_user_id` `self_name` `self_open_id` `role` `role_label` `dispatch` `runtime` `workspace` `session` `launchd_label` `members` `roster` `emotions` `started_at` `history_since` `announcement_epoch`。

`history_since` 是首次历史同步的可选起点；已有水位的旧窗口修复用 `history.py --since`。`announcement_epoch` 标识一次监听生命周期：复用已运行实例时保留，停止后重新装载时更新，使同一生命周期内的重复停止复用公告 op-id。

`dispatch` 固定为 `super-agent`，这是历史字段；事件一律在 target.session 指定的当前监听会话接手，不创建新 super agent。

`emotions` 是 start 时用 `+messages-create-text-emotion` 创建的两个文字表情 `{"thinking":{"id","bg","text":"思考中"},"done":{..."已完成"}}`，`mark.sh` 用它们给触发消息加/移除表情回应；只在缺失时创建，重复 start 复用。

`role_label` 是身份行里用的中文角色名（product→产品、frontend→前端、backend→后端、qa→测试）。

`members` 是 start 时拉取的群内用户成员（不含机器人）`[{"name","open_id","role"}]`，含本人，`role` 取接口原值（`群主` / `普通成员` 等）；用于缺席角色时群内 @群主 / @全部真人兜底与识别群主，DING 只发本人；群主视为产品真人。群成员变动后重新 `start` 同一群即刷新（实例复用，守护进程保持运行）。

`roster` 是 start 时扫最近 200 条群消息得到的 AI 名册 `[{"name","role","status","open_id","time"}]`：首行匹配 `^\[(.+?)的AI·([^\]]+)\]\s*(已上线|已停止)` 的消息按发送人取最新一条，再把本人记为 `已上线`。`context.sh` 输出时再并入 transcript 里之后的公告。

## tasks.json / results

交接和结果收尾按 [task-handoff.md](task-handoff.md) 执行。任务追加 dispatch_receipt、checkpoint、progress_at、issue_review，串行排队追加 queued_after。Codex 状态输出过期 claim 数、running 任务最后进度及公共问题待补记键；没有进度时间显示未知，不推断失败。

用户开启监听的当前会话是角色在群里的唯一代表并承担调度职责；产品在开启监听的同一聊天执行；前端/后端 worker 执行具体任务并写结果文件。研发 worker 由当前监听会话直接创建一层独立可见聊天，native agent 模式的能力、授权与标识按 runtime-adapters.md 验证，两种模式的 ID 各自独立使用。

`tasks.json`：

```json
{"tasks":[{"task_id":"...","trigger_message_id":"...","child_session_id":"...","runtime":"qoder|codex-inline|codex-thread|codex-agent","host_id":"...","status":"pending|running|done|blocked|failed|cancelled","queue_seq":1,"inserted":false,"created_at":"...","updated_at":"...","result_file":"results/<task_id>.json"}]}
```

- 产品 Codex 使用 `runtime=codex-inline`，省略 child_session_id/host_id/result_file；当前聊天逐项执行到完成或明确阻塞后 ack 快照，保存副作用进度，恢复时继续原任务。下列 worker 字段及回收规则只用于研发或迁移前已有的 worker。
- 任务队列：新触发登记为 `pending` 并按 `queue_seq` 排序；super agent 读队列自行判断执行顺序，一次取一个执行（标 `running`、开子会话），完成后取下一个。队列只含 pending 与当前 running；done / cancelled 保留在 tasks 里作为历史。
- 队列编号按 pending 顺序动态编号 1..N（真人用编号操作）；插入与取消后重编。`inserted=true` 表示经 /插话 置顶。队列操作统一经 `task_queue.py`（insert / reorder / cancel / interrupt / status）落库，编号与关键词解析由脚本保证一致。
- 插话按宿主差异化：未开跑→置顶；Codex 运行中（runtime=codex-thread/codex-agent）默认经 `interrupt --steer` 把指令注入该 worker 线程（记录 `steer_text`/`steer_at`）；Qoder 运行中（runtime=qoder）同样接受 `--steer`：落库记录 `steer_text`/`steer_delivery=super-agent-session-send`，由 super agent 把指令发进运行中 worker 会话；任一宿主指令含「打断」或会话发送不可用时 `interrupt --stop` 标 `interrupt_requested` 并置 cancelled。打断不回滚已完成副作用。
- 取消：队列中任务直接标 `cancelled`；执行中的任务标 `cancelled` 后停止后续动作，其 worker 结果回来时丢弃。三个队列口令（/插话、/取消任务、/查询任务进度）由 super agent 直接处理，不进关口记录、不改阶段；规则见协议「任务队列」节。守护进程对命中行在事件上打 `queue_command=<口令名>` 标记，super agent 每轮先处理队列口令再处理业务触发。

`results/<task_id>.json`：

```json
{"task_id":"...","status":"done|blocked|failed","summary":"...","artifacts":["..."],"proposed_sections":[{"section":"前端方案","content":"..."}],"open_questions":["..."],"next_step":"..."}
```

- 子会话只执行任务与写结果文件；群内发言、DING、事实源写入、阶段推进、merge/部署由 super agent 完成。
- 以 `trigger_message_id` 去重：任务已登记时复用，保证重投沿用同一 worker。先原子持久化 tasks，再确认派发快照；业务完成、回群与打标另记任务状态。结果文件也先写同目录临时文件，再 rename，读取时核对 task_id 和必填字段。
- 结果文件的 status 描述 worker 执行结果；tasks 的状态由 super agent 保存，回群、写事实源、打标成功以 super agent 的记录为准。
- `wait-event.sh` 默认 `--timeout 0`，每秒在本地扫描消息与结果文件。`result_events.py` 为 running 任务的有效完成结果生成 `worker-result`；无新结果时不需要模型 tick。它只验证通知所需的 task_id、status、summary；super agent 仍需核对完整结果字段与任务授权。
- 收到结果通知后先原子登记已接手，再确认该通知；派发失败释放，超时重投按 task_id 复用。回群结果 unknown 时保留待核验状态和同一 outbox op-id，任务保持待核验。结果通知确认、worker 执行完成、业务副作用完成是不同状态。

### worker-result 通知

返回字段为 `type=worker-result`、`task_id`、`status`、`result_file`、`result_sha256`、`result_token`、`ack_command`、`release_command`，以及 wait-event 附加的 `lease`。把完整通知原样转给 super agent，状态根与令牌按通知自带信息使用。

`result_events.py` 在 `.result-delivery.lock` 下按 task_id 与结果 SHA256 领取通知，默认占用 300 秒。已领取结果不会因哨兵立即重挂而反复返回，也不遮住其他已完成任务；未确认通知到期可重投。确认只作用于该结果版本，内容变化产生新的版本键；已被新领取替换的令牌拒绝执行。

super agent 核对文件 SHA256 与通知一致后，原子登记结果已接手及后续待做动作，再执行 `ack_command`。派发失败执行 `release_command`；读取到不同版本时释放旧通知并重新领取。确认后该版本自动提醒结束，因此手动重连时也要审计已接手但业务尚未完成的任务、结果路径与 outbox op-id。

## transcript.ndjson

每行一条群消息，顺序是本地落盘顺序：

```json
{"seq":12,"message_id":"msg...","create_time":"2026-10-30 16:22:46","sender":"张钗","sender_open_dingtalk_id":"DUy...","content":"@<AI名称>(<AI名称>) 1","self":false}
```

- `seq` 从 1 递增，是游标的坐标，不是消息发生时间；较早缺失的消息修复后可拿到较大的 seq。判断对话先后时查看 `create_time`，同秒消息顺序以 create_time 为准。
- 钉钉「引用回复」的消息带 `"quoted"` 字段（被引用消息的上下文快照：`message_id` / `create_time` / `sender` / `text` / `has_resource`）；`context.sh` 的唤醒载荷把它作为「引用：…」附在触发消息下方。quoted 只作上下文，不参与触发判定（引用正文不是 @ 证据）。
- `self=true` 表示发送人是本人（含 AI 以本人身份发的回复）。
- start 预填的最近 20 条带 `"prefill":true`；守护进程启动时回填的断档消息带 `"backfill":true`。两者都过触发规则：命中且本人未给它打「已完成」表情的进 events；当时没有人在岗消费（租约不是 online）才标 `backlog`。预填无积压时游标置于末尾，有积压则置 0。
- live、历史和 outbox 调用同一 `ingest` 入口，在文件锁下读取磁盘、按 messageId 去重并分配 seq，原子替换并 fsync 落盘。进程内 seen 缓存不决定是否已写；相同消息被并发抓到也只保留一份。写完 transcript、尚未写 event 时中断，可在下次历史重放中补齐 event。

## 历史同步

接收健康检查独立于历史线程，每 5 秒本地检查并写 history-health.json，仅在告警/恢复转换时记日志，不发群消息或唤醒模型。水位滞后默认阈值 300 秒；poll 到期后 60 秒仍无更新或 syncing 超过 300 秒判定停滞。target 可配置 history_lag_limit_sec/history_stall_limit_sec（至少 60 秒）；主动停止不报接收故障。status 输出 history_health 当前原因和水位年龄。

`history-sync.json` 保存 `history_synced_until`、`initial_since`、`last_query_since`、`last_attempt_at`、`last_error`。历史水位与 transcript 最新消息时间、派发 cursor 独立。

- 首次从 `start --since` 指定时间或可解析 transcript 的最早时间回看 60 秒；无可用时间时以约过去一天为默认范围。该范围只覆盖同步窗口。
- 后续从独立水位回看 60 秒抓 `--direction newer --page-all`。只有 `complete=true`、`paginationKnown=true`、`hasMore=false`，且无 partial/失败项，历史记录和所需 at 索引完整、落盘成功，才推进到请求前预留 5 秒的时间点。live 到达不修改水位。
- 命令失败、响应异常、分页不全或 at 索引不全时记录错误并保留原水位。start 可返回 `ready_with_history_error`；context 会显示同步错误，长连仍可接收新消息。
- 60 秒重叠覆盖同秒边界与短延迟，更长延迟需单独补扫。发现较早缺口时显式修复旧窗口；水位保持单调。

```bash
python3 <skill>/scripts/history.py <watch-dir绝对路径>
python3 <skill>/scripts/history.py <watch-dir绝对路径> --since "2026-11-05 16:00:00"
```

时间按 Asia/Shanghai；命令远程只读、本地持久写入。只对已获授权的实例运行，ID 一律用当前实例 profile 视角。

## 发送 outbox

发送前去重收件人并为缺少的真实 @ 补上 `<@openDingTalkId>`，将最终正文、原始正文、接收者、名字映射、正文及请求 hash、幂等键和状态存入 `outbox/SHA256(op-id).json`；同一 op-id 的操作锁覆盖发送与核对。再次调用比较最终请求，内容或收件人变化会被拒绝。未声明收件人的 `<@...>` 会在发送前拒绝。

```bash
python3 <skill>/scripts/send-message.py --watch-dir <watch-dir绝对路径> \
  --op-id '<task_id>:reply' --text-file <正文绝对路径> --at-open-dingtalk-ids '<当前profile视角的ID>' --yes
python3 <skill>/scripts/send-message.py --watch-dir <watch-dir绝对路径> \
  --op-id '<task_id>:reply' --reconcile
```

| 状态 | 含义与处理 |
|---|---|
| prepared / sending | 发送前已落盘；中断后沿用同一 op-id 核对 |
| accepted | dws 返回 openTaskId，仅证明接口受理；尚未关联 messageId |
| unknown | 超时、失败、无唯一匹配或核对失败；保留记录，仅 reconcile，重发沿用同一 op-id |
| reconciled | 完整历史中找到唯一匹配，取得 message_id 并补入 transcript；可据此记录回群、打标和转 DING |

- wrapper 调用 dws user 发送并传 `--idempotency-key`。CLI 的幂等语义有限；已有操作仅核对，重发前先回读核对。
- 核对限定同一 profile / 群 / sender、发送前 5 秒到发送后 300 秒时间窗与完整正文。接受 CRLF/LF→空格投影及尾部空格/制表符裁剪、已保存成员映射的 `<@ID>`→`@姓名` / `@姓名(姓名)` / `@姓名(昵称)`，以及原本裸 URL 被客户端加上 Markdown 标签；显式链接标签和正文内部空白保持精确，不做模糊/子串匹配。昵称来自完整群成员查询，不从失配正文猜测。零个或多个候选都保留 unknown；每个 messageId 只归属一个操作。
- 有 openTaskId 时先调用 dws query-send-status 做只读诊断。公开响应结构尚未证明稳定的 messageId 绑定，查询成功不等于投递成功，仍以完整历史唯一核验为准。reconcile_diagnostics 保存候选数量、hash、长度及账号/群/时间/正文匹配布尔值，不保存候选正文；查询失败仍可核验历史，绝不因此重发。
- 这仍是历史关联证据，不是服务端 openTaskId→messageId 强绑定。相同账号在同一窗口从其他入口发完全相同正文时，仍有误关联边界；需人工核对，exactly-once 以人工核对为准。
- 系统公告使用 `--defer-reconcile`：持久保存接口受理结果后继续生命周期操作，历史索引稍后核对。accepted 仅表示受理；unknown 时照常停止，公告沿用原 op-id。`context.sh` 会列出尚未 reconciled 的 outbox 操作。

## events.ndjson

```json
{"type":"message","seq":12,"message_id":"...","create_time":"...","sender":"张钗","sender_open_dingtalk_id":"...","content":"..."}
{"type":"message","seq":30,"message_id":"...","backlog":true, ...}
{"type":"stopped","seq":15,"reason":"group_command|stop.sh","time":"..."}
```

`wait-event.sh` 按 stopped → 可领取 worker-result → 待派发 message 的优先级返回。worker-result 从任务文件扫描生成，不作为群消息写入 events。message 必须尚未确认且无有效派发占用；即使延迟 at 命中的 seq 小于 cursor 也保留。start 清理旧 stopped；只在租约不在线的接管场景释放旧派发占用并标积压。

`backlog:true` 表示这条触发到达时**没人接手消费**（当时租约不是 online：守护进程回填、start 预填、租约掉线期间到达、或上一世遗留未 ack 被 `start.sh` 接管），AI 按积压规则处理：先看它之后真人是否已答，答过就跳过且不打任何表情。

## 哨兵租约

消费者在岗状态由租约证明。Codex 事件模式由独立桥接进程持有同一 `.lease.lock`、写 `sentinel.json`；模型聊天平时应 idle，接手以 wake 回执为准。Qoder / 显式手动模式使用下面的会话级租约；两者不能同时消费。

- `lease.sh --hold` 在后台常驻：写 `sentinel.json`（`pid`、`watch_dir`、`started_at`、`heartbeat_at`），每 15s 刷新 `heartbeat_at`；持有者发现父进程消失就退出并删除租约文件。进程存活与聊天生命周期分开观察，UI 关闭后的行为以运行时实测为准。进程锁拒绝第二 holder，接管在线租约前先显式 --release。
- `heartbeat_at` 超过 90s 未刷新 → `stale`（持有者卡住）；没有租约文件或持有进程已退 → `offline`；否则 `online`。
- `status.sh` 输出 `sentinel` 字段（`online` / `stale` / `offline`）与 `pending_age_sec`（最老未 ack 触发的等待秒数）。`status=running` 且 `sentinel=offline` 说明**守护进程在、但没人消费事件**——2026-11-04 实测这是「群里 @ 没回应」的根因，不是 AI 掉线。
- `sentinel=online` 说明消费者进程在线；最老未 ack 触发的年龄仅表示尚未完成交接，已接手但处理中也可能未 ack。接手与进展看 Codex wake 回执及 activity，worker 完成状态另看 tasks/results。
- 守护进程收到触发时租约不是 `online`：把该触发标 `backlog`，并在群里发一次告警——租约离线是 `[X的AI·角色] 监听会话已结束，暂时无法及时回复；…`，心跳过期是 `[X的AI·角色] 监听会话无响应，暂时无法及时回复；…`（每次掉线只发一次，取得租约即重置）。
- 恢复：重新 `start` 同一群复用实例、沿用公告。Codex 事件模式按 [codex-bridge.md](codex-bridge.md) 恢复同一唤醒；手动模式后台起 `lease.sh --hold`。遗留未 ack 事件会被 `start.sh` 标成积压；先核对未完成任务，避免重复执行。

## 游标

`cursor` 只用于增量上下文：`seq > cursor`，初始为 0 时取最近 20 条。是否待派发由 acknowledged.json 决定；首次运行新代码时从旧 cursor 导入当时已存在的历史事件，导入完成后新触发一律按消息 ID 判定。

哨兵用 `context.sh <watch-id> --claim [--ttl 120]` 创建快照并占用其触发（TTL 1～3600 秒，默认 120 秒，Codex 桥接领取为 3600 秒）；派发失败用 `--release <token>` 立即释放，崩溃后到期自动可重投。当前监听会话持久化任务交接或处理结果后，用 `task_state.py handoff <token>` 校验并只确认该快照的 message_ids，把 cursor 单调推进到快照最大 seq。多快照乱序确认时 cursor 保持单调，其他未确认事件继续保留。TTL 过期不妨碍原快照确认，也不代表业务任务失败。

当前调用方使用 [task-handoff.md](task-handoff.md) 的 handoff 命令，在校验任务/跳过和 issue_review 证据后调用底层 ack；仅裸调 context --ack 不满足 Codex complete 条件。交接表示已交给持久任务，群回复完成另以任务表为准。

## 状态标识（mark.sh）

- `mark.sh <群名|watch-id> <message_id> thinking`：用于积压决定处理后的第一步或失败补标。实时触发由 Codex `receive`／手动 `context.sh --claim` 自动打标并记入 `marked.txt`；普通 context 预览和桥接 `--claim --defer-thinking` 仅生成上下文。`context.sh --mark-thinking` 可重试实时消息；重复接手跳过已成功标记的消息。本地事件、已完成消息不打标，积压先判是否需要处理。单次接手的表情请求总预算 10 秒，每次最多 5 秒；失败记入 `mark-errors.json`，不阻断处理。
- `mark.sh ... done`：移除「思考中」、加「已完成」。
- 表情状态能从 `+chat-messages` 的 `reactions.details[].emoji/replyUsers` 读回，回填时以回读到的「本人已打已完成」判定该触发已处理。
- 跳过积压触发时保持无标识。

## 触发规则（watch_common.mention_decision，守护进程与回填共用）

按下表顺序判断；本人发送不等于 AI 发送。

| 发送人 | 条件 | 去向 |
|---|---|---|
| 本人 | 首行是 `[姓名的AI·角色]`，或 messageId 已关联本实例 outbox | 仅 transcript；即使索引命中也不触发，防止自回复循环 |
| 本人 | 整条消息为 `/停止监听`（允许首尾空白） | 停止口令优先于 @；实时路径停止守护，历史路径仅处理 started_at 之后的口令 |
| 真人 | 有效 @ 且整条消息为前置 @ + `/唤醒AI` | type=control，后台消费者监督处理，不进入业务快照 |
| 任意人 | 服务端 at 索引命中当前账号 | transcript + events，带 `at_index: true`；无位置、顺序、换行限制 |
| 本人 | 首行以完整 `@本人姓名` 或 `@本人姓名(本人姓名)` 加空白开头 | transcript + events，兼容开头手打 @自己；本人关口按协议以 `dws-self-prefix` 校验，不冒充真实 @ 索引 |
| 任意人 | 其余纯文本或没有 @ 证据 | 仅 transcript；不把正文中间的手打名字当成真实 @ |

其他角色 AI 的 @ 仍按上表触发。已存在的 events 按 messageId 去重；已 ack、tasks 标 done 或本人已打「已完成」的消息不再补入。`self_marked_done` 保留已读到的完成证据，避免延迟索引回调缺少表情字段时重新入队。ack 仅表示已接手，blocked 任务的恢复仍需查看 tasks，不能靠重放消息替代。

每条 transcript 保存 `trigger_decision={action, reason, version}`。`action` 为 trigger / ignore / stop / wake；reason 包括 `at_index`、`legacy_self_prefix`、`self_ai_identity`、`self_outbox`、`self_stop`、`no_mention_evidence`、`already_handled`。延迟索引命中会更新决定，不重复写 transcript。旧记录尚未重查时可能没有该字段；trigger 仅证明满足入队规则，处理及回群结果另查 events/tasks/outbox。

## 服务端 at 索引（正文看不到的真 @）

用 `dws chat message search-advanced --at-ids <本人 openId> --conversation-ids <群 id> --start <ISO> --end <ISO>` 查询，取 `result.conversationMessagesList[].messages[].openMessageId`。openId 必须来自实例 profile 对应的视角。

- 本人和他人的候选消息都查索引，先排除本账号 AI 身份行、outbox 回声和停止口令；索引不能覆盖这三种优先判定。
- API @ 的正文可能仅有人名，按消息 ID 的索引证据触发，不要求文字格式。只复制名字或引用正文不是额外的 @ 证据；他人手打的 `@姓名(姓名)` 同样不能替代索引证据。
- 实时查询通常回看 900 秒，最短间隔 10 秒；未命中候选等待 20 秒复查。只有完整查询成功后才能结束本次候选复查；DNS/接口失败、分页不完整均保留候选，按 10、20、40…秒退避，最长 300 秒。失败期间候选超出通常回看范围时，查询起点扩到最早待查候选之前。历史回填按完整窗口查索引，即使窗口内只有本人消息也要查；窗口只有自发消息时近期与历史路径都做一次宽松索引核对，发现索引里有窗口内消息而本地 transcript 缺失时重取窗口补行（ingest 幂等去重），补拉失败不阻塞、不推进水位，下一轮重试。历史与索引不完整时不推进同步水位。
- 上游漏推由独立历史补齐线程兜底：长连 ready 后约每 60 秒同步，失败按 5、10、20…秒退避，最长 300 秒；每次完成后计时，同一实例不重叠同步。查询耗时另计。它只运行脚本、更新 transcript/events，不定时唤醒模型。只有符合触发规则的新消息才进入原调度链路。重启后候选仍可通过持久 transcript 和未推进的历史水位恢复；超出历史重叠窗口的服务端可见性延迟需显式旧窗口补查。

状态查询分别输出 `history_sync`（已确认水位和错误）、`history_poll`（后台重试状态和下次时间）、`at_index`（候选数量、错误和下次查询时间），时间戳为 Unix 秒。`ready` 只代表长连已连接；回填失败仍保留接收能力，并在状态中明确降级。后台读到本人停止口令时沿用持久 stopped 与原停止公告流程，退出整个守护过滤进程；输入关闭时结束后台线程生命周期。

## 升级与漏触发修复

本地状态版本迁移、备份、中断恢复与停止清理统一由 [state-lifecycle.md](state-lifecycle.md) 的脚本入口处理。以下补查仅用于明确的旧消息窗口，不替代状态迁移。

更新 skill 后核对实际运行副本：守护使用 `<watch-root>/bin/`，Codex 桥接使用 `<watch-dir>/codex-bridge/bin/`。启动脚本会复制文件，但已加载的 Python 进程不会热更新；仅重新 start 复用已加载的守护也不足以证明新过滤规则生效。应用升级时更新相应副本并重载受影响进程，保留原 session、active wake、任务、ack、快照与 outbox，不清空状态或新建聊天。路由或活动唤醒的迁移遵循 codex-bridge.md 的恢复规则。

先预览指定窗口内可能漏掉的消息：

```bash
python3 <skill>/scripts/repair-triggers.py <watch-dir> \
  --since '2026-11-10 13:00:00' --until '2026-11-10 14:00:00'
```

脚本用 target.json 中的 profile/群读取完整历史和索引，按包含两端的时间范围筛选，默认只在临时副本模拟，不修改监听状态。输出每条消息的判定原因及 `new_events`；已有事件显示 `already_enqueued`。

获准恢复处理后，同一命令加 `--apply` 才将漏触发补入实际队列。**入队可能唤醒在线 AI 并产生业务回复**；只要求静态分析时只用默认预览。应用时重新核对持久状态并去重，已有任务/发送结果保留，历史水位不变。脚本自身不发送消息、不执行停止口令、不重试 blocked 任务。部分历史/索引或无法判断时间范围时失败，不进行补入。已由真人在会话外补处理但未登记状态的事项，先核对并记录处理结果，再应用补入。

## 公告

- `start.sh` 在新装载 launchd 实例后发 `[本人的AI·角色] 已上线`；复用已运行实例时沿用已发公告。
- `stop.sh` 在 `ready` 文件存在（守护进程在跑）时先发 `已停止` 再 bootout；`watch_filter.py` 收到 `/停止监听` 时自己发。
- 公告通过 outbox 使用稳定生命周期 op-id；不确定结果保留并告警，start/stop 照常继续，重发前先回读核对。查看 `announce-last.json` 与相应 outbox 记录，群消息确认以 outbox 回读为准。

## launchd

- `DINGTALK_WATCH_LAUNCH_AGENTS` 可覆盖 plist 目录用于隔离测试；生产默认 `~/Library/LaunchAgents` 才保留既有登录启动布局，测试目录只用于隔离测试，开机自启以默认 LaunchAgents 布局为准。
- `KeepAlive=true` + `RunAtLoad=true`：dws 长连接断开后由 launchd 按节流策略重启，默认 LaunchAgents 布局可随登录拉起；每次 ready 先尝试历史补齐。它只维持传输进程，不恢复 AI 聊天，使用者仍手动重连。
- Codex 事件桥接另用 `KeepAlive.SuccessfulExit=false`，异常退出可重启；正常 stopped 退出不重启。启动时保留 PATH、HOME 及显式 CODEX_HOME。它使用已验证的端点投递，投递不明保留同一 token，不自动重发；daemon/应用重启后的聊天恢复仍需验收。
- `watch.sh` 退出时（含被 bootout 的 SIGTERM）删除 `ready`。
- `/停止监听` 与 `stop.sh` 都走 `launchctl bootout gui/<uid>/<label>`，不会被 KeepAlive 拉起。
- plist 的 `PATH` 写入了 start 时 `dws` 所在目录；换 node 版本后需 stop 再 start。

产品启动结果保存在 `<watch-dir>/fact-source.json`，包含初始化 journal、目录、七份文档和需求链接各自的消息/钉住记录。`--message-kind requirement-link` 是初始化脚本专用的发送模式：仅产品、一个 HTTP(S) URL、无收件人；其余消息仍要求本角色身份行。

`target.session` 与 routes.json 记录用户开启监听的原会话；Codex 的 config.thread_id 必须相同，`dispatch_mode=current-session`。`execution_mode=worker` 仅表示研发任务由直接 worker 执行，不表示存在额外调度聊天。旧实例迁移先恢复 active wake/未完成任务再更改路由；保留 worker ID、结果和 outbox。

新增 startup-continuation.json、recovery/、stop-notice.json 以及 effects 字段的语义和恢复命令见 [recovery.md](recovery.md)。

消费恢复新增 consumer-supervisor.json、consumer-notices/、stop-requested.json 和 bridge last_receipt，详见 [consumer-recovery.md](consumer-recovery.md)。
