# 持久续办与完成证据

`watch_filter.py` 实时入口只解析、落盘和入队。历史全量、最近消息、@ 索引、阶段核验及发送核验分别在后台线程运行，不持有实时入口锁。停止只认本账号整条消息 `/停止监听`（允许首尾空白），先落停止状态、清理 ready 和租约，再由独立进程发送停止公告。网络失败保留 `stop-notice.json`，用 `maintenance.py --watch-dir <路径> stop-notice` 核验原操作；不能认为本地已停止就等于公告送达。

Codex 探针的 `probe_token` 是持久上线意图。后台 `maintenance.startup` 在传输 ready 后继续「上线公告 → 产品入口发布/钉住 → readiness_check 入队」，不依赖模型在 complete 后再执行一步。`startup-continuation.json` 保存进度；崩溃后沿用同一公告 op-id、初始化日志和 readiness ID 重试。每次失败退避，最长 300 秒；连续三次失败只发一次本地异常唤醒，后续静默核验。手动 `announce-ready` 共用同一锁和记录。

`maintenance` 本地事件只用于续办或升级，不是群消息或真人关口授权，不打表情、不调用 mark/DING 它。后台不会代替模型宣告业务完成。没有新状态时不唤醒模型。

## 发送和事实源写入

- 发送 `sending/accepted/unknown` 都由后台沿用原 op-id 只读回查；三次未核验产生一次升级事件，后来核验成功再产生一次续办事件。不能换 op-id 或账号重发。
- 发消息前，在任务 `effects` 中登记发送 operation_id；写文档前登记 writer_root、writer_script、operation_id、node_id。登记必须在副作用开始前落盘，以便崩溃续办。
- 普通事实源写入未确认时，后台对任务登记的本地 `fact_writer.py` 执行 `reconcile`，只读取原 attempt 的证明，不执行 drain 或新写入。pending、冲突、无 attempt 等无法自动证明的状态升级核查。共享阶段及 00-总控 由共享协调记录恢复，不能绕过固定写入绑定；旧服务未知凭据仅在原服务核验，不转交新实例重放。
- `done` 必须通过 `task_state.py handoff` 的真实回执检查；只写“已回复”的 checkpoint 不够。无副作用任务必须写 `effects: []` 和具体 `no_effects_reason`。所有实际发送／普通文档写入都列入 effects，不能遗漏后使用空列表绕过。

任务示例（按实际工作列出，不复制占位值）：

```json
{
  "status": "done",
  "checkpoint": "回群及事实源写入均已回读",
  "effects": [
    {"kind": "outbox", "operation_id": "task-id:reply"},
    {"kind": "fact-write", "operation_id": "task-id:spec", "node_id": "canonical-node",
     "writer_root": "/absolute/path/to/writer", "writer_script": "/absolute/path/to/req-group-protocol/scripts/fact_writer.py"}
  ]
}
```

其他类型的外部副作用仍按角色流程保留真实回执，不能用这里的发送回执代替 MR、部署或 DING 成功证据。

## 在线证据与 AI 互调

公告用于发现角色，不证明进程实时存活。名册默认只接受 24 小时内的上线公告或该角色新身份行消息；已停止、时间缺失、未来时间、过期或同时间冲突标成「待核验」。待核验不得作为在线 AI 自动接入。通过本人确认、重新上线公告或新角色回复刷新；不能由模型改时间制造在线证据。`target.json.ai_roster_ttl_seconds` 可明确配置（至少 60 秒）。静默但健康的 AI 也可能过期，需重新核验，不能因此宣称故障。

面向已识别 AI 的回群必须给 `send-message.py` 传 `--trigger-message-id <原 transcript 消息ID>`。脚本生成 `[A2A:<因果链ID>:<跳数>]`，不同机器沿原链加一；默认 `target.json.ai_max_hops=6`，可显式配置 1～100。不得移除、手填该标签或把 AI 消息当新人类触发重置预算。共享阶段通知由已核验操作 ID 开新链，其重试沿用同一 outbox；普通聊天不能调用此入口重置。回读的 AI 消息不带 A2A 链标说明对方 skill 版本过旧，需升级；本次降级为群内普通消息，不重启其预算。

超限、AI 来源缺链或角色待核验时不再互 @；将未解决问题写入 00-总控 待真人解决项，附文档直链并 DING 自己。纯“收到/已知悉”不再 @ 对方 AI；真实人类新指令可开始新链。
