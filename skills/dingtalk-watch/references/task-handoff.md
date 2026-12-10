# 交接、进度与问题收尾

每次处理群输入或 worker 结果时使用本流程。所有命令中的 `<scripts>` 是当前安装的 dingtalk-watch/scripts，`<wd>` 是当前实例绝对路径。

## 可靠交接

先按 trigger_message_id 查 tasks.json。新任务原子落盘，已存在的复用原 task_id 和执行者。

- 研发：创建工具已返回真实 worker ID 后，记录 `child_session_id` 和 `dispatch_receipt={"child_session_id":"同一ID","tool_call_id":"真实创建调用ID"}`，状态记 running。工具超时或结果未知时先查原执行者，不能再次创建。当前聊天不等待编译或 worker 结束。
- 串行排队：pending 任务填 `queued_after`，指向有可靠回执的 running 任务；其结果到达时调度器先处理结果，再派发下一个 pending。没有运行中前项时，必须先实际派发或明确 blocked，不能确认一个没有后续唤醒来源的队列。
- 产品：在当前监听聊天执行；完成、待材料或明确阻塞后填写 checkpoint。只有 running 且没有 worker 的产品任务不能提前交接。
- 任务更新和 worker 结果分别原子落盘；编辑 tasks.json 时使用 watch_common.queue_lock 与 atomic_json，避免进度命令覆盖其他字段。

每项任务接手及结果收尾均填 `issue_review`。无流水线缺陷：`{"disposition":"none","reason":"具体理由"}`；有缺陷：先按下节落盘，再填 `{"disposition":"issue","issue_key":"稳定问题键"}`。只有回群 outbox 已 reconciled、必要写入已回读才标 done；unknown 保留 blocked/checkpoint 与原 op-id。

准备 decisions.json，完整覆盖本快照的 message_ids：

```json
{"<message_id>": {"task_id": "<已落盘任务ID>"}}
```

跳过时改用 `{"skip_reason":"已由真人回答等具体理由","issue_review":{"disposition":"none","reason":"无流水线缺陷"}}`。

```bash
python3 <scripts>/task_state.py --watch-dir <wd> handoff <snapshot_token> --decisions-file <绝对路径.json>
python3 <scripts>/codex_bridge.py --watch-dir <wd> complete <wake_token>
```

handoff 校验任务/跳过证据、持久保存回执后才 ack。重复同一快照必须沿用相同 decisions；中断后复用原快照恢复。Codex complete 要求交接回执存在，并核对本轮 worker-result 已确认。交接后立即 complete 并结束本轮，后台收到新 @ 或结果文件再唤醒。手动模式交接后返回原监听入口。

worker 结果收尾时，用 `task_state.py --watch-dir <wd> progress <task_id> --checkpoint '已落盘的结果处理进度' --review-file <issue_review.json> --result-sha <通知中的result_sha256>` 登记该结果版本的检查结果，再执行结果通知的 ack 命令并 complete。complete 校验该 SHA256 的 result_reviews、任务结案状态以及 done 的副作用回执；仍为 running 的任务不能仅凭结果文字完成收尾。派发时填写的检查结果不能代替结果收尾。需要继续排队任务时，先记录下一项的可靠派发或明确阻塞，再结束本轮。

## 长任务进度

执行者在实际完成一个步骤时用 task_state.py progress 更新对应任务，产品和研发均适用；告警直接读取本轮关联任务的实际进度，不需要再重复刷新另一套计时。尚未登记任务的本轮工作可使用 wake checkpoint，单任务兼容已有 checkpoint；多任务分别记录进度，不能用一次笼统更新覆盖所有任务。不以定时空心跳冒充进度，不因超时自动重跑副作用。

```bash
python3 <scripts>/task_state.py --watch-dir <wd> progress <task_id> --checkpoint '已完成的步骤及下一步'
python3 <scripts>/codex_bridge.py --watch-dir <wd> checkpoint <wake_token> --note '产品已完成的步骤'
python3 <scripts>/task_state.py --watch-dir <wd> status
```

状态区分快照过期、wake 未完成、任务最后进度及 worker 回执。TTL 过期只允许重新领取，不代表原任务失败；恢复前核对原执行者、结果和 outbox。已确认的任务按 task_id 恢复；未完成的当前 wake 使用原 token。后台不自动重投结果未知的创建/发送操作。

## 公共问题台账

普通业务问题写需求事实源；流水线协议/脚本缺陷写公共台账。先查已登记 issue_key；重复问题复用原键，新增证据用稳定的补充键，正文注明原条目。内容包含提出者、场景、脱敏证据、临时处理、建议方案及 open 状态。禁止放入凭据或完整无关群消息。

```bash
python3 <scripts>/task_state.py --watch-dir <wd> issue '<issue_key>' --content-file <脱敏正文.md>
python3 <scripts>/task_state.py --watch-dir <wd> progress <task_id> --checkpoint '已记录问题，业务处理进度…' --review-file <issue_review.json>
python3 <scripts>/task_state.py --watch-dir <wd> flush-issue '<issue_key>' --writer-script <req-group-protocol/scripts/fact_writer.py绝对路径>
```

issue 只写本地队列；flush-issue 才经协议 writer 写公共文档，沿用固定 operation_id 和实例 profile。失败保留 pending；记录已落盘即可确认业务输入，不等网络恢复。每次真实唤醒收尾查看 pending_issue_keys 并尝试补记；无真实事件时保持静默。未知写入按 writer 的核验规则处理，不换 operation_id 重发。同键不同正文拒绝，重复同键不会重复建条；补充证据使用独立键，不覆盖原问题。

标记 done 前必须声明并核验 effects（发送／普通事实源写入），无副作用需 no_effects_reason；字段与后台续办见 [recovery.md](recovery.md)。unknown 应登记副作用后记 blocked，后台回读结果会唤醒原监听聊天续办，不能换编号重发。
