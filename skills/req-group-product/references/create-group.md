# 建群启动

仅在用户明确要求创建需求群并提供本次需求文档时使用。群名直接取需求名，不自动加前后缀；需求文档完整链接传 `--requirement-url`。按主流程生成 brief 后，在 `start.sh` 命令追加 `--create-group`，由脚本一次完成建群和启动。

## 默认成员

默认成员名单来自统一配置 `~/.zhaopin/team-config.yaml` 的 `requirement_group.default_members`（结构 `[{name,user_id}]`）与 `corp`（`corp_id` / `corp_name`），由 `create-requirement-group.py` 经 `~/.zhaopin/team_config.py` 自动读取，本 skill 不再维护成员文件。使用 userId，不保存跨账号不通用的 openDingTalkId。脚本校验 profile 的企业 ID 与 `corp.corp_id` 一致，跨企业先重新解析成员，不套用默认 ID。

创建账号自动入群并成为群主；它若也是默认成员，则从邀请列表去重。按协议使用产品身份绑定的 profile，启动汇报中说明群主身份。

## 执行与恢复

1. `create-requirement-group.py` 使用需求名和默认成员创建内部群，保存返回的 `openConversationId`，后续直接按 ID 初始化，避免新群搜索索引延迟。建群记录保存在监听状态根的 `group-creation/`，按 profile 和需求名复用。
2. `start.sh` 调用协议 `init-fact-source.sh --prepare-only` 创建事实源目录、七份文档并回读校验。
3. 监听就绪后发送 `[本人姓名的AI·产品] 已上线`；Codex 先结束本轮，待当前聊天探针通过后执行提示中的 `codex-bridge.sh announce-ready <watch-id>`。
4. 收尾脚本 `publish-product-startup.py` 回读上线公告，再调用初始化脚本 `--requirements-first`：逐条发送需求完整链接并钉住，最后发送事实源目录入口并钉住。最终 `fact-source.json` 必须为 `pinned=true`，每条 `requirement_links` 的 pin 状态为 `done`。

同一次启动重试沿用原命令和记录。发现已有同名群且没有本次建群记录时，先让用户明确选择已有群，再按加入流程处理。建群请求结果未知时保留 ledger 并核对真实群，不能删除记录或换名再建；发送或钉住结果未知时沿用原 outbox/journal 回读。建群及启动不自动为被邀请者启动 AI。
