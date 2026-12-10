# Cursor 宿主

当前进程存在环境变量 `CURSOR_CONVERSATION_ID` 时，按本文件执行。不要调用 Qoder 的 `create_chat_session` / `send_message_to_chat_session`，也不要传 `--runtime codex` 或 `--codex-thread`。

## 技能目录

`<skill>` 是本文件所在 skill 的目录。`<watch>`、`<protocol>` 按下面顺序找到第一个含 `SKILL.md` 的目录：

1. 仓库布局：`<skill>/../../general/dingtalk-watch`、`<skill>/../../general/req-group-protocol`
2. Cursor 个人技能：`~/.cursor/skills/dingtalk-watch`、`~/.cursor/skills/req-group-protocol`
3. `~/.agents/skills/` 下的同名目录

找不到就停下，报告缺哪个目录，不要改用别的传输或协议。

## 收集 brief

用当前聊天的问答工具（AskQuestion）收集 start 必填项。已有信息沿用，缺项才追问。

## 启动

监听会话就是当前聊天。会话 ID 只取 `CURSOR_CONVERSATION_ID`，取不到就不启动。

```bash
bash <watch>/scripts/start.sh "<群名>" --role backend --runtime cursor \
  --workspace "$PWD" --session "$CURSOR_CONVERSATION_ID" \
  --brief "<工作区>/.dingtalk-watch/brief-<群名>.md"
```

`--runtime cursor` 走手动派发：脚本不会发 Codex 探针。start 返回后，在**当前聊天**做两件事：

1. 后台执行 `bash <watch>/scripts/lease.sh --hold "<群名>"`。
2. 后台执行 `bash <watch>/scripts/wait-event.sh "<群名>" --timeout 0`，并用输出通知盯住 JSON 行（`message`、`worker-result`、`stopped`）。通知到达后在当前聊天处理，处理完立刻重新挂同一个 `wait-event`。不要用周期模型 tick 代替事件。

这种等待会让当前聊天在有事件时被唤醒，不能称为静默后台。复述脚本输出的 `self_name` / `group_title`。上线后仍要消费一次本地 `readiness_check`。

已有同群实例若 `runtime` 不是 `cursor`，或 `session` 不是当前 `CURSOR_CONVERSATION_ID`：先确认旧写入方已停止，再在当前聊天重新 start。不要直接改 `target.json` 冒充已切换。

## worker

任务 worker 只用 Task 工具，一层，`subagent_type` 为 `generalPurpose`。当前监听聊天负责回群、DING、事实源和阶段。worker 只执行任务并写结果文件，不建下级代理，不回群，不写事实源。

- 一次性任务：新建 Task。`prompt` 写全任务信封、结果绝对路径，以及「把结果原子写入该路径后结束」。长任务设 `run_in_background: true`。`child_session_id` 记返回的 agent id，`runtime` 记 `cursor-task`。
- change 会话：同一个 OpenSpec change 复用同一个 agent id，用 Task 的 `resume` 续作。会话失效时以 OpenSpec artifacts 为 handoff 重建，并把新 id 写回任务。
- `/插话`：目标 worker 仍在跑且指令含「打断」时，`resume` 加 `interrupt: true`。否则等当前步结束后再 `resume`，不另开一个 change 会话。
- 创建被拒绝：保留原始错误和任务信封，在当前聊天报告，不换接口绕过。

结果文件字段仍按 `dingtalk-watch` 的 `references/files.md`。worker 完成后由当前聊天读结果文件再回群。
