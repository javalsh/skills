---
name: apollo-config
description: 查询、增删改和发布智联 Apollo namespace 配置；在用户要求查看 namespace、读取单项或生效配置、修改配置键、审查草稿差异或发布配置时使用，需明确 appId、env、cluster、namespace。
---

# Apollo 配置管理

来源：[zhaopin-apollo](https://gitlab.dev.zhaopin.com/sucheng.wang/skills/-/tree/9d111aafeeedfb58ce89b1f9aab62552444af49b/zhaopin-apollo)，源 master 版本 SHA：`9d111aafeeedfb58ce89b1f9aab62552444af49b`。

## 连接与凭据

- 内部 API 地址从统一配置 `urls.apollo_portal` 读取（`APOLLO_BASE_URL` 可覆盖），门户入口为统一配置 `urls.apollo_pre` 对应站点的 `/config.html`。明确告知 HTTP 会明文传输凭据与配置，仅在可信公司内网使用；不要把这类提示混入机器 JSON stdout。
- 使用本包 [scripts/apollo.sh](scripts/apollo.sh)，将 `SKILL_DIR` 设为本技能 `SKILL.md` 所在目录；入口自动定位同目录 Python helper，不依赖固定安装位置。仅需 Bash 与 Python 3.9+ 标准库。
- 由 helper 内部读取统一配置 `credential_files.apollo_apikey` 指向的凭据文件（默认 `~/.zhaopin/apolloApikey`），文件不存在才读取 `APOLLO_APIKEY`；以 `authorization` 请求头传递。不要用 Read 展示凭据，不要打印环境变量或开启命令追踪。
- 缺少凭据时，指导用户在 Apollo 门户「管理员工具 → 开放平台授权」获取授权，在本地安全保存为上述文件（仅本人可读，权限 600），或在本地安全设置环境变量；禁止让用户把 key 贴进聊天。
- 允许用 `APOLLO_BASE_URL` 指定合法 http/https 基地址（可带路径前缀，不带用户名、密码、query、fragment）。保留 HTTPS 证书校验；所有请求有 20 秒超时，拒绝任何重定向。
- 遇到 401，提示检查凭据有效性及目标 app/namespace 授权；其他 HTTP、JSON、网络或 TLS 错误均停止。写请求报错可能已产生副作用，先读状态再决定是否重试，不能把错误当成功。

## 命令契约

通过 `bash "$SKILL_DIR/scripts/apollo.sh" <command> ...` 调用；保持位置参数顺序，引用每个参数，不拼接源码。`ENV` 使用 `DEV/QA/PRE/PRO`；`CLUSTER` 通常为 `default`，不得自行切换目标。

```text
get-namespaces APP ENV CLUSTER [--json]
get-namespace  APP ENV CLUSTER NS [--json]
get-item       APP ENV CLUSTER NS KEY
get-release    APP ENV CLUSTER NS
create-item    APP ENV CLUSTER NS KEY VALUE [COMMENT]
update-item    APP ENV CLUSTER NS KEY VALUE [COMMENT]
set-item       APP ENV CLUSTER NS KEY VALUE [COMMENT]
delete-item    APP ENV CLUSTER NS KEY
publish        APP ENV CLUSTER NS [TITLE] [COMMENT]
```

- `get-namespaces --json` 输出原始 namespace 数组；不带 flag 输出可读列表。
- `get-namespace --json` 输出原始对象 `{baseInfo,format,items:[{item:{id,key,value,...},isModified,isDeleted,oldValue?}],itemModifiedCnt,...}`，保留包装、旧值和额外字段；不带 flag 输出表格，非 properties 显示 `content` 原文。
- `get-item` 输出完整 item JSON；键不存在则失败，不输出伪空对象。
- `get-release` 请求 `/apps/{APP}/envs/{ENV}/clusters/{CLUSTER}/namespaces/{NS}/releases/active?page=0&size=1`，从分页裸数组选择 `[0]`，输出该 DTO JSON。`configurations` 保留为 JSON 对象字符串，`isAbandoned` 必须为 false。仅真正空数组输出 `null`；404、错误或异常结构绝不是空基线。不要使用返回 404 的 `/releases/latest`。
- 机器 JSON 命令 stdout 仅含 JSON，诊断走 stderr，失败返回非零；每个 URL 路径参数独立编码。
- `create-item` POST `/item`，body 为 `{tableViewOperType:"create",type:"0",key,value,comment}`，已有键由服务拒绝。`update-item` 先读草稿，严格只更新现有非删除 item，PUT `/item` 时保留其他属性；未传 COMMENT 时保留旧注释，显式空字符串清空注释。
- `set-item` 对存在项执行上述更新，对不存在项创建；已标删除项停止，不当作普通项或缺失项。`delete-item` 先查非删除 item 的 id，再 DELETE `/items/{id}`。
- 仅 PUT `/item` 和 DELETE `/items/{id}` 沿用源脚本的 HTTP 200 空响应契约；非空响应仍须有效 JSON 且不能是错误 DTO，创建/查询/发布必须有有效 JSON。写入成功返回后仍须读回核实实际草稿。
- 增删改只操作草稿，不自动发布。非 properties 的 YAML/JSON/XML/text 通常存于单项 `content`，应保留整段内容，不能当 properties 拆键写入。
- `publish` POST `/releases`，body 为 `{releaseTitle,releaseComment,isEmergencyPublish:false}`；省略或传空 TITLE 时生成时间戳标题。此命令不交互，调用前必须完成下述发布门禁。

## 发布门禁（所有环境）

1. 先明确目标和用户授权的草稿写入范围，只修改被授权的键。
2. 发布前重新查询**整个 namespace 当前草稿**及 `get-release` **生效基线**。解析生效 DTO 的 `configurations` 为对象；只有 `null` 才使用空基线。读取失败或结构不完整立即停止。
3. 从草稿非删除项构造待发布配置，与生效配置比较，完整列出全部 key 的新增、删除、修改及前后值；包含其他人/其他任务的待发布变更，不按本次请求筛选。`content` 按整段值比较。无差异时说明情况，不自动发布。
4. 展示目标 APP/ENV/CLUSTER/NS、基线 release id 和上述完整差异，再请求用户对**此次整个 namespace 发布**作 fresh explicit confirmation。早先的「并发布」不能代替本次确认，DEV/QA/PRE/PRO 一视同仁。
5. 确认后立即重读整个草稿及生效 release，与展示时的快照比较。任何草稿或基线漂移均停止，重新展示并重新取得确认；不得沿用旧确认。
6. 无漂移且获得明确确认后才调用 `publish`，报告返回的 release 名称/id。发布涵盖整个 namespace，可能立即影响客户端；不得声称按 key 发布、事务保障或自动回滚。重读不是事务锁，失败后先核实状态，不能盲目重试。

## 离线验证

运行 `python3 -B "$SKILL_DIR/scripts/test_apollo.py"` 与 `bash -n "$SKILL_DIR/scripts/apollo.sh"`。测试仅使用本地 HTTP mock、测试凭据与隔离临时目录；评估写入/发布样例也必须模拟执行，不连接真实 Apollo，不做实测恢复或自动回滚。

## 统一配置

本技能的门户地址与凭据路径统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量（`APOLLO_BASE_URL`、`APOLLO_APIKEY`）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.apollo_portal` | Apollo 内部 API 基地址（`APOLLO_BASE_URL` 可覆盖） |
| `urls.apollo_pre` | 门户入口站点（`/config.html`） |
| `credential_files.apollo_apikey` | API key 文件路径（文件不存在才读 `APOLLO_APIKEY`） |
