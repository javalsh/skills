#!/usr/bin/env bash
# Build the wake-up prompt bundle, or acknowledge processing.
# Usage: context.sh <群名|watch-id>            # print bundle (markdown)
#        context.sh <群名|watch-id> --claim [--ttl 120]
#        context.sh <群名|watch-id> --ack|--release <snapshot-token>
set -u
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

KEY="${1:?usage: context.sh <群名|watch-id> [--claim | --ack TOKEN | --release TOKEN]}"; shift
WD="$(find_watch_dir_by_group "$KEY")"
[ -n "$WD" ] || die "no instance for $KEY"

exec python3 - "$WD" "$SCRIPTS_DIR" "$@" <<'PY'
import argparse, json, os, re, shlex, subprocess, sys
wd, scripts = sys.argv[1:3]
sys.path.insert(0, scripts)
from watch_common import create_snapshot, finish_snapshot
from consumer_state import progress as consumer_progress, finish as consumer_finish
parser = argparse.ArgumentParser()
mode = parser.add_mutually_exclusive_group()
mode.add_argument("--ack")
mode.add_argument("--release")
mode.add_argument("--claim", action="store_true")
parser.add_argument("--ttl", type=int, default=120)
parser.add_argument("--mark-thinking", action="store_true")
parser.add_argument("--defer-thinking", action="store_true", help="Bridge reservation only; mark at actual receive")
args = parser.parse_args(sys.argv[3:])
if args.ack or args.release:
    try:
        cursor = finish_snapshot(wd, args.ack or args.release, bool(args.ack))
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"cursor={cursor}" if args.ack else "claim released")
    consumer_finish(wd)
    sys.exit(0)
t = json.load(open(os.path.join(wd, "target.json")))
cursor = int(open(os.path.join(wd, "cursor")).read().strip() or 0)
ANN = re.compile(r"^\[(?P<name>.+?)的AI·(?P<role>[^\]]+)\]\s*(?P<status>已上线|已停止)")
ANN_ID = re.compile(r"^\[.+的AI·.+\]")

try:
    transcript, pending, snapshot = create_snapshot(wd, args.claim, args.ttl)
    if args.claim:
        consumer_progress(wd)
except ValueError as exc:
    parser.error(str(exc))
incremental = [m for m in transcript if m.get("seq", 0) > cursor] if cursor > 0 else transcript[-20:]
first_time = cursor == 0

def fmt(m):
    who = f"{m.get('sender')}{'（本人）' if m.get('self') else ''}"
    return f"- [{m.get('seq')}] {m.get('create_time')} {who}: {m.get('content','').replace(chr(10), chr(10)+'    ')}"

def humans_after(e):
    asker = e.get("sender_open_dingtalk_id")
    # Ingestion order differs from chronology after history repair.
    key = lambda m: (str(m.get("create_time") or ""), m.get("message_id") or "")
    nxt = next((k for k in sorted(key(p) for p in pending) if k > key(e)), None)
    out = []
    for m in sorted(transcript, key=key):
        sid = m.get("sender_open_dingtalk_id")
        s = key(m)
        if s <= key(e) or (nxt is not None and s >= nxt) or sid in (asker, t["self_open_id"]):
            continue
        if not ANN_ID.match((m.get("content") or "").strip()):
            out.append(m)
    return out

def fmt_event(e):
    if e.get("system_event") in ("readiness_check", "stage_update", "maintenance", "consumer_recovery"):
        return fmt(e) + f"\n    local_event_id={e['message_id']}（本地核验事件，不是真人消息，不打表情、不生成真人证据）"
    tags = []
    if e.get("backlog"):
        tags.append("积压")
    if e.get("queue_command"):
        tags.append("队列口令")
    replied = humans_after(e)
    if replied:
        lines = [f"[{m.get('seq')}] {(m.get('create_time') or '')[11:16]} {m.get('sender')}: {(m.get('content') or '').replace(chr(10), ' ')[:120]}" for m in replied[:5]]
        more = f"\n      …共 {len(replied)} 条" if len(replied) > 5 else ""
        tags.append("之后的真人发言：\n      " + "\n      ".join(lines) + more)
    quoted = e.get("quoted")
    if isinstance(quoted, dict):
        qtxt = (quoted.get("text") or "").replace(chr(10), " ")[:120]
        if not qtxt:
            qtxt = "（图片 / 附件消息，正文见 resourceRefs）" if quoted.get("has_resource") else "（无正文）"
        tags.append(f"引用：{(quoted.get('sender') or '未知')} {(quoted.get('create_time') or '')[11:16]}：{qtxt}")
    return fmt(e) + f"\n    message_id={e.get('message_id')}" + (f"  【{'；'.join(tags)}】" if tags else "")

order = {id(e): i for i, e in enumerate(pending)}
ordered = sorted(pending, key=lambda e: (0 if e.get("queue_command") else 1, order[id(e)]))

if (args.claim and not args.defer_thinking) or args.mark_thinking:
    from message_marks import mark_thinking
    result = mark_thinking(wd, snapshot['message_ids'])
    if result.get('errors'):
        print('WARN: 思考中打标未全部成功；继续处理，查看 mark-errors.json 并补标。', file=sys.stderr)

at_ids = sorted({e["sender_open_dingtalk_id"] for e in pending if e.get("sender_open_dingtalk_id") and e["sender_open_dingtalk_id"] != t["self_open_id"]})
members = t.get("members", [])

from ai_policy import roster as build_roster
roster = build_roster(t, transcript)
online = [r for r in roster.values() if r["status"] == "已上线"]
offline = [r for r in roster.values() if r["status"] != "已上线"]

print(f"# 唤醒：{t['group_title']}（本人 {t['self_name']} · 角色 {t['role']}）")
print(f"watch_id={t['watch_id']} conversation_id={t['conversation_id']} cursor={cursor} mode=current-session")
print(f"snapshot_token={snapshot['token']} snapshot_seq={snapshot['seq']} pending_count={len(pending)} claim_expires_at={snapshot['expires_at']}")
history_path = os.path.join(wd, "history-sync.json")
if os.path.exists(history_path):
    with open(history_path, encoding="utf-8") as source:
        history_state = json.load(source)
    print(f"history_synced_until={history_state.get('history_synced_until')} history_error={history_state.get('last_error')}")
    if history_state.get("last_error"):
        print("历史补齐未完成；当前上下文不能证明断档已全部收回。使用 history.py 检查并补齐，不能用最新 live 时间代替历史水位。")
outbox_dir = os.path.join(wd, "outbox")
if os.path.isdir(outbox_dir):
    unresolved = []
    for filename in sorted(os.listdir(outbox_dir)):
        if filename.endswith(".json"):
            with open(os.path.join(outbox_dir, filename), encoding="utf-8") as source:
                operation = json.load(source)
            if operation.get("status") != "reconciled":
                unresolved.append({"op_id": operation.get("op_id"), "status": operation.get("status")})
    if unresolved:
        print("unresolved_outbox=" + json.dumps(unresolved, ensure_ascii=False))
        print("这些发送结果尚待核验；沿用 op-id 执行 --reconcile，不新建 op-id 重发。")
print()
print("## 触发消息")
print("consumer_recovery 是后台恢复接手检查；按原任务和原 op-id 续办积压，必要时完成当前快照。后台负责恢复公告，本地事件不是阶段授权，不回群重复确认、不打表情。")
print("maintenance 是本地续办/异常通知，不是真人授权。原 outbox 只核验，不换编号重发；核验成功后恢复关联任务。")
print("AI 定向回复须给 send-message.py 传 --trigger-message-id；保留脚本生成的 A2A 因果链，默认最多 6 跳。超限/来源缺链/名册待核验时停止互调，记待真人解决项并 DING 自己。来源消息不带链标说明对方 skill 版本过旧，需升级；本次降级为群内普通消息。")
print("\n".join(fmt_event(e) for e in ordered) if ordered else "（无待处理触发消息）")
if any(e.get("queue_command") for e in ordered):
    print("队列口令优先于业务触发处理：先按协议「任务队列」用 task_queue.py 落库（/插话 insert 或 interrupt、/取消任务 cancel、/查询任务进度 直接读 tasks.json）；interrupt --steer 返回 steer_pending 时按任务 steer_delivery 把插话指令原样发进运行中 worker 会话，回群反馈后再处理其余触发。")
print()
print("## 自动接入与拆解")
print("- 本地 readiness_check 在上线后执行一次，不是真人 @，不对本地 ID 调用 mark/DING 或 shared-stage apply-from-watch。按 req-group-protocol 的 references/automatic-intake.md 核验钉住材料、读全文、登记 01-需求 并核对七份文档；用 shared-stage.py apply-ready-intake 原子提交①→②。stage_update 是已核验远端阶段变化或恢复事项，不是真人授权；按协议 safe-writes.md 同步阶段、恢复原任务和通知，不重复推进。")
print("- 当前已为②时无需再等真人 @，按 00-总控 nodeId + 本角色 + stage2 查 tasks 和方案子状态：复用已有任务/worker，已产出不重拆；未开始则直接拆解。先记任务并按末尾 handoff 校验交接；材料缺失记 waiting_materials 和 checkpoint，交接后结束本轮，之后真实 @ 或重新上线时重查，不循环唤醒。")
print("- AI 自行对齐可决策问题，生成 spec/工单并写方案；人工确认消息必须附对应 02/03/04/05 文档直链，升级事项附 00-总控直链。②→③仍只认真人 /确认方案。")
print()
print("## brief.md")
print(open(os.path.join(wd, "brief.md"), encoding="utf-8").read().rstrip() if os.path.exists(os.path.join(wd, "brief.md")) else "（空）")
print()
if t['role'] == 'product':
    print("## 产品执行")
    print("- 在开启监听的当前聊天内完成所有产品任务；不创建调度聊天、任务聊天或子代理。")
    print("- 先按 trigger_message_id 查 tasks.json 去重并原子登记（Codex 用 runtime=codex-inline，无 child_session_id）；从原步骤恢复副作用，不重复发送。")
    print("- 逐项完成队列、回群及事实源写入，或记录明确的 blocked 原因后再 ack 快照；不能仅登记 running 就结束本轮。处理完结束本轮，后台只在真实事件到达时唤醒。")
    print("- 旧 worker 结果按原 task_id 回收、确认；新任务仍在本聊天处理。")
else:
    print("## 当前监听会话调度")
    print(f"- 开启监听的当前会话直接担任调度（角色 {t['role']}，启动会话 {t.get('session', '待恢复')}）；不新建或转交另一个 super agent。群消息、DING、事实源写入、表情、cursor 都由当前会话负责。")
    print("- 由当前监听会话直接创建一层任务 worker（包括简单问答）；worker 只执行任务，不再创建下级会话。")
    print("- 任务信封：task_id、触发消息 id、角色、目标、输入（事实源目录 URL / 当前阶段 / brief 摘录 / 材料 / 相关 transcript）、硬边界、期望输出（结论 / 工件链接 / 建议写入的方案节 / 待确认问题）。")
    print(f"- 子会话只写结果文件：`{os.path.join(wd, 'results', '<task_id>.json')}`；任务表：`{os.path.join(wd, 'tasks.json')}`。子会话不发群、不 DING、不写事实源、不推进阶段、不 merge/部署。")
    print("- 每次唤醒先读 tasks.json 和 results/：done → 汇总发群/写事实源/打 done；blocked/failed → 处理或转真人；running 且无结果 → 保存任务后结束本轮，由后台在结果落盘时唤醒。")
    print("- 按 trigger_message_id 查 tasks.json 去重；已登记的任务复用已有子会话。实际创建成功后记录 dispatch_receipt={child_session_id,tool_call_id} 和 child_session_id；正在执行的长任务通过 worker-result 返回，不在本聊天阻塞等待。排队任务记录 queued_after 指向有可靠回执的 running 任务，前项结果到达时接续派发。")
    print("- 宿主拒绝创建 worker 时保留具体错误和任务信封，向当前用户说明；不通过另建调度/包装会话绕过，也不把已有授权重新当成缺失。确认创建失败才标 blocked，结果未知先查原任务避免重复。")
print()
print(f"## 增量上下文（{'首次，最近 ' + str(len(incremental)) + ' 条' if first_time else '游标 ' + str(cursor) + ' 之后 ' + str(len(incremental)) + ' 条'}）")
print("\n".join(fmt(m) for m in incremental) if incremental else "（无）")
print()
print("## 群成员（start 时缓存；群主 = 产品真人，没有产品 AI 时需要 @产品 就 @群主）")
print("\n".join(f"- {m['name']}{'（群主）' if m.get('role') == '群主' else ''}{'（本人）' if m['open_id'] == t['self_open_id'] else ''}: {m['open_id']}" for m in members) if members else "（未缓存，重新 start 以拉取）")
print()
print("## 在线 AI（按「[X的AI·角色] 已上线/已停止」公告推算；@对方 AI 用其 openId）")
print("\n".join(f"- {r['name']}的AI·{r['role']}{'（本人）' if r['open_id'] == t['self_open_id'] else ''}: {r['open_id']}" for r in online))
if offline:
    print("已停止：" + "、".join(f"{r['name']}的AI·{r['role']}" for r in offline))
print()
print("## 回复方式")
send_command = shlex.join(["python3", os.path.join(scripts, "send-message.py"), "--watch-dir", os.path.abspath(wd)])
print(f"- 回群（常规）：`{send_command} --op-id '<task_id>:reply' --text-file '<正文绝对路径>' --at-open-dingtalk-ids '{','.join(at_ids) or '<openId>'}' --yes`。正文首行是身份行。先持久化 outbox，确认返回 status=reconciled 与 message_id 后才把任务标为已回群。")
print("- wrapper 自动为每个声明收件人补齐正文 <@openDingTalkId> 占位符；不依赖 dws 的版本行为。不 @ 人时省略 --at-open-dingtalk-ids，不要传示例占位文字。")
print(f"- status=unknown/accepted 或发送进程中断时，保持同一 op-id，仅执行 `{send_command} --op-id '<task_id>:reply' --reconcile`；不换 op-id 盲重发。无唯一精确回读则保留待核验。")
print(f"- 等真人处理（升级 / 升级类问题 / 方案产出 / 关口提示）：群内发消息留痕（不 @全部真人），取得 outbox 的 reconciled message_id 后再转 app 型 DING 给本人：`dws ding message send-by-message --group '{t['conversation_id']}' --profile '{t['profile']}' --message-id '<outbox.message_id>' --users '{t['self_open_id']}' --type app --yes --format json`。任一真人回复即拍板；AI 之间互 @ 不 DING；DING 后不重复催。兜底：没有产品 AI 时 @群主，没有对应角色 AI 时 @全部真人（只群内 @，不额外 DING）")
def local_command(script):
    root = os.path.dirname(os.path.abspath(wd))
    return " ".join(shlex.quote(arg) for arg in
                    ["env", f"DINGTALK_WATCH_ROOT={root}", "bash", os.path.join(scripts, script), t["watch_id"]])

mark_command = local_command("mark.sh")
print(f"- 接手实时触发时自动标「思考中」（Codex receive／手动 --claim），早于分析、读文档或开发。标【积压】的触发先看之后的对话，真人已回答则跳过且不打标识；决定处理的第一步执行 `{mark_command} '<message_id>' thinking`。每条回完群后执行 `{mark_command} '<message_id>' done`（换成「已完成」）。仅预览上下文不打标；失败查看 mark-errors.json，继续处理并及时补标。")
command = local_command("context.sh")
handoff_command = shlex.join(['python3', os.path.join(scripts, 'task_state.py'), '--watch-dir', os.path.abspath(wd)])
print("- 收尾检查：为任务填写 issue_review。无新流水线缺陷用 {disposition:none,reason:具体理由}；有问题先用 task_state.py issue 持久登记脱敏内容，再填 {disposition:issue,issue_key:稳定问题键}。详细格式和补记流程见 dingtalk-watch/references/task-handoff.md。")
print("- 已完成/阻塞任务填写 checkpoint；产品须完成或明确阻塞才交接。decisions.json 按本快照每个 message_id 映射 {task_id:任务ID}；跳过用 {skip_reason:理由,issue_review:检查结果}。")
print(f"- 持久交接并确认本快照：`{handoff_command} handoff {snapshot['token']} --decisions-file <decisions.json绝对路径>`。随后立即 complete 本次 Codex wake 并结束本轮；结果消费仍先落盘再 ack，不把 worker 编译等待留在调度聊天。")
print(f"- 公共问题未发布时保留 issue-reports.json 的 pending 项；后续实际唤醒时使用 flush-issue 补记，不为补记定时唤醒模型。状态：`{handoff_command} status`。")
if args.claim:
    print(f"- 派发失败立即释放占用：`{command} --release {snapshot['token']}`；否则 {args.ttl} 秒后可重投，重投时必须按 trigger_message_id 去重。")
PY
