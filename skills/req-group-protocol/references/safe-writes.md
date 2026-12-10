# 事实源写入与阶段推进

## 普通正文写入

同一机器的正文写入共用 `DINGTALK_FACT_SOURCE_ROOT`（默认 `~/.dingtalk-fact-source`）；不同机器各自保留持久队列。队列持久化到 `queue.sqlite3`，文档锁按 canonical nodeId 建立，不按 profile 分锁。使用完整 `corpId:userId`。保留 URL 查询参数，旧 dentryKey URL 先通过 doc info 解析 nodeId；解析失败停止写入。

普通正文通过章节/行 hash 与服务端 revision 防止覆盖并发改动，本地队列不提供跨机器动作去重。阶段推进另走下文的远端协调入口；状态和阶段协调记录由该入口统一维护。

## 读取与提交

先对目标章节取得 snapshot，保留完整 JSON 与 hash；在这个版本上准备修改：

```bash
bash <skill>/scripts/fact-source.sh snapshot <目录或文档URL> 前端方案 --profile <corp:user>
```

旧 `section` / `read` / `write-section` 名称保留。`write-section` 替换现在要求 `--expected-hash <section_hash>`；追加段落用 `--append`。两者都传稳定 `--operation-id <任务ID:动作>` 和 `--profile`。缺旧值的整节覆盖会安全失败，重新读取合并后提交新动作，不能自动取最新 hash 包装陈旧正文。

Markdown 兼容转换覆盖段落、三级及以下标题、普通列表、引用、简单管道表、代码块、粗体、链接与行内代码；其他扩展语法可能按字面保留，需语义格式时提交 JSONML。只转换提交的新内容，保留其余 JSONML 树。图片、HTML、复杂嵌套或需要精确保留的样式直接提供 JSONML `blocks`。表格孤立行按下节方式提交。

`section` / `read` 是阅读用 Markdown 渲染视图，可能包含反斜杠或 HTML entity；不要把导出文本直接改后写回，也不要全局反转义。精确修改从 snapshot 的 `blocks` 复制，仅替换目标文本叶子，保留其余结构并带原 section_hash 提交。新写的 Markdown 内容仍可走兼容转换。

共享表格使用稳定业务键。先从 snapshot 找到表格 UUID，再读指定行：

```bash
python3 <skill>/scripts/fact_writer.py snapshot <文档URL> 接口契约 \
  --profile <corp:user> --table-uuid <UUID> --key 'GET /items' --key-column 0
```

输出 `row_hash`（不存在为 null），构造操作文件：

已有业务键但其他单元格为空，仍是已有行，必须使用该行 row_hash；只有 snapshot 明确返回 row=null 才用 expected_hash=null。冲突后重新读取并合并内容，不只替换 hash。报错会区分“期望新建但已存在”与“读取后行已变化”，并给出 snapshot 命令。

```json
{
  "operation_id": "task-123:update-interface",
  "target": "<文档URL或nodeId>",
  "profile": "<corpId:userId>",
  "trigger_message_id": "<真实messageId>",
  "changes": [{
    "kind": "upsert-row",
    "section": "接口契约",
    "table_uuid": "<读取到的UUID>",
    "key_column": 0,
    "key": "GET /items",
    "expected_hash": "<row_hash；新行用null>",
    "cells": ["GET /items", "<与表格列数一致的完整目标行>"]
  }]
}
```

`cells` 会生成新行；需要保留行内复杂样式时用完整 JSONML `row` 替代。新行 key 必须唯一，已有行必须保持同一 key。修改本方行，保留他人行；key 用稳定接口标识 / 事项 ID。新增事项表必要时增加稳定 ID 列。

提交并执行队列：

```bash
python3 <skill>/scripts/fact_writer.py submit --operation-file <绝对路径.json>
```

需要先持久登记后统一执行时用 `enqueue`，再 `drain <nodeId>`。同一 operation_id + 相同信封复用结果，改变内容必须使用新动作 ID。同一文档支持多个 `changes` 原子提交：`replace-section`（需 section hash）、`append-section`（新增 blocks/markdown）、`upsert-row`（需 row hash）。同一节的 replace 与其他修改先合成一次 replace；同一行只提交一个最终变更。追加 JSONML 的动作 UUID 每次新生成。

写入器加文档锁后读取最新树，校验旧值，带 `--revision` 提交并读回核验。明确的版本冲突/并发拒绝最多重读合并 3 次；同字段变化返回 conflict。`done` 才能报告完成；`pending` 尚未执行，`unknown` 结果未确定并阻挡后续队列。

## 跨机器阶段推进

每群固定一个监听实例，接入与交接见 [listener-coordination.md](listener-coordination.md)。其他账号通过钉钉群转交原操作，固定实例使用自己的账号串行执行阶段及七份文档正文写入；00-总控 保存共享事实与执行历史：当前阶段与「阶段协调记录」中的阶段版本、完整操作历史、通知待办，在同一次 JSONML 提交中写入，再完整回读。实测钉钉 revision 存在两个旧版本请求都成功的窗口，因此跨机器互斥由固定实例及明确交接承担，revision 仅作为附加检查。操作 ID 由企业、群、canonical nodeId、原始消息 ID、口令生成，不含执行账号。同一条消息多账号只提交一次；不同消息的 `/已发pre` 保留独立操作。普通 fact_writer 拒绝写状态/协调记录/监听写入绑定及本地 gate 信封。

首次读取事实源后，所有角色先注册监听实例：

```bash
python3 <protocol>/scripts/shared-stage.py observe --input <参数.json>
```

参数：`{"watch_dir":"<实例绝对路径>","node_id":"<已核验00-总控nodeId>"}`。观察允许从已核验的远端合法转换历史同步本地阶段；远端阶段与记录不符、历史删除/回退或群/文档绑定不同会停止处理。尚无协调记录的文档以当前已核实阶段为基线，首次推进时原子创建记录；不会伪造历史审批。

收到真人有效 @ 的关口口令后：

```bash
python3 <protocol>/scripts/shared-stage.py apply-from-watch --input <参数.json>
```

参数为 `watch_dir`、`node_id`、`message_id`、`canonical_map_file`。canonical 映射来自同账号完整成员与通讯录响应；脚本从原始 watch 事件核验真人、口令、有效 @。本人兼容入口仍要求原发送人与本人一致、原文开头精确 @自己；不手填事件或改写 at 索引证据。自动①→②使用 [automatic-intake.md](automatic-intake.md) 的 `apply-ready-intake`，不借用真人入口。

脚本自行读取最新版本、校验关口、提交阶段和操作记录、读回确认；调用者不再手工编写阶段正文、expected_revision 或 claim_token。明确 CAS 拒绝可重新读取合并，最多 3 次；不会把同一原始指令重新解释成后续阶段授权。

结果分流：

- `committed` / `already_committed`：远端已核验；同步当前阶段并继续本角色工作。检查该操作的通知待办，阶段成功不等于回群完成。
- `waiting_writer`：原请求保存在 `stage-cache/relay-requests`，等待固定实例执行；不能报告已完成。离线或投递未确认时仍保留原请求，后台恢复原 outbox，不换账号或 ID。
- `retryable`：明确拒绝的原请求由后台续办，无需真人重发。
- `unknown`：只核验原操作，不更换 ID 或账号重写。后台连续 3 次仍不能确认则产生待处理事件，说明缺少的结果证据。
- 冲突/错误：保留原记录，核对远端历史、权限及阶段前置；不能清空数据库或覆盖状态来“恢复”。

## 回群与接手恢复

每个阶段操作携带唯一通知待办。先构造包含阶段结果和具体事实源链接的回群正文；自动接入时还要按最新名册真实 @ 在线研发 AI。调用：

```bash
python3 <protocol>/scripts/shared-stage.py send-notice --input <参数.json>
```

参数为 `watch_dir`、`operation_id`、`outbox_script`（context 提供的 send-message.py 绝对路径），可选 `text_file`、`at_ids`。省略正文时脚本只发送阶段确认；需要研发拆解通知时提供完整正文与真实成员 openId。产品也可继续调用初始化返回的 notify-developers 命令，由它准备在线研发名单并走同一远端通知领取。

通知状态：`pending → claimed → sending → done`。领取租约 120 秒；仅固定写入实例可续领尚未进入 sending 的过期领取，旧 token 失效，其他实例不接管。进入 sending 前必须原子登记并读回；发送沿用固定 outbox ID。发送结果未知时仅原账号原 outbox 核验，无法证明是否发出则明确升级，不换账号补发。done 必须有群、账号、操作 ID 一致的 reconciled/message_id 回执。

监听进程每 30 秒在独立线程执行脚本核验（不是模型轮询）。只有真实阶段版本变化、固定实例有未完成通知、待核验操作或连续查询故障，才持久入队去重的 `stage_update`。各机器分别订阅同一已核验控制文档；注册不依赖同机 peers。晚加入角色通过 observe 同步并继续未完成工作。停止实例后不再查询或生成事件。

请求方原始请求与固定实例写入日志均在远程写入前落盘；固定实例持有串行操作锁，未决远程写入阻止该文档后续修改（包括通知领取和正文更新）。远端已成功但本地未记账，恢复按原操作 ID 读回。阶段已成功而通知未完成，恢复通知不重新推进。`stage-cache` 包含原请求与待办，`writer-coordinator` 含执行去重数据库；不能删除后重建。换机须导出并导入原执行记录，保留远端历史。

未绑定、绑定不一致或交接未完成时阻止共享写入；固定实例离线时排队，不降级成多实例竞争。旧服务未知请求只核验原服务凭据，不自动转交重放。人工直接编辑状态/协调记录/绑定或并发覆盖文档属于协议外改动，发现不一致即停止核对。本地证据文件属于可信适配器输入，不是认证系统；禁止自行改写 JSON 冒充真人审批或复制整个监听根目录到多机。
