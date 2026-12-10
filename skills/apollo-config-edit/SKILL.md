---
name: apollo-config-edit
description: 增删改智联 Apollo namespace 配置草稿，只改不发布：修改配置键、新增或删除配置项、按环境改值并读回核实时使用，需明确 appId、env、cluster、namespace。本技能不发布配置；发布一律改用 apollo-config 技能走发布门禁，并由真人本轮明确确认后执行。
---

# Apollo 配置编辑（只改草稿，不发布）

**定位**：本技能只操作草稿（create/update/set/delete），不具备发布能力——`publish` 命令会在发出任何请求前按 Usage 失败退出。草稿改动不立即影响客户端；发布必须走 `apollo-config` 技能的发布门禁（完整差异审查 + 真人本轮确认），或交真人在 Apollo 门户操作。

## 连接与凭据

- 内部 API 地址从统一配置 `urls.apollo_portal` 读取（`APOLLO_BASE_URL` 可覆盖），门户入口为统一配置 `urls.apollo_dev` 对应站点（可用 `APOLLO_BASE_URL` 指向门户走 OpenAPI）。HTTP 会明文传输凭据与配置，仅在可信公司内网使用；不要把这类提示混入机器 JSON stdout。
- 使用本包 [scripts/apollo.sh](scripts/apollo.sh)，将 `SKILL_DIR` 设为本技能 `SKILL.md` 所在目录；入口自动定位同目录 Python helper，不依赖固定安装位置。仅需 Bash 与 Python 3.9+ 标准库。
- 凭据按序读取：统一配置 `credential_files.apollo_apikey` 文件 → `credential_files.apollo_portal_token` 文件 → 环境变量 `APOLLO_APIKEY` / `APOLLO_TOKEN`；以 `authorization` 请求头传递。不要用 Read 展示凭据，不要打印环境变量或开启命令追踪。
- 缺少凭据时，指导用户在 Apollo 门户「管理员工具 → 开放平台授权」获取授权，在本地安全保存为上述文件（仅本人可读，权限 600），或在本地安全设置环境变量；禁止让用户把 key 贴进聊天。
- 允许用 `APOLLO_BASE_URL` 指定合法 http/https 基地址（可带路径前缀，不带用户名、密码、query、fragment）。保留 HTTPS 证书校验；所有请求有 20 秒超时，拒绝任何重定向。
- 遇到 401，提示检查凭据有效性及目标 app/namespace 授权；其他 HTTP、JSON、网络或 TLS 错误均停止。写请求报错可能已产生副作用，先读状态再决定是否重试，不能把错误当成功。

## 命令契约

通过 `bash "$SKILL_DIR/scripts/apollo.sh" <command> ...` 调用；保持位置参数顺序，引用每个参数，不拼接源码。`ENV` 常用 `DEV/QA/PRE/PRO`（门户环境名如 `FAT`/`UAT`/`TOOLS` 按实际环境传入）；`CLUSTER` 通常为 `default`，不得自行切换目标。

```text
get-namespaces APP ENV CLUSTER [--json]
get-namespace  APP ENV CLUSTER NS [--json]
get-item       APP ENV CLUSTER NS KEY
get-release    APP ENV CLUSTER NS
create-item    APP ENV CLUSTER NS KEY VALUE [COMMENT]
update-item    APP ENV CLUSTER NS KEY VALUE [COMMENT]
set-item       APP ENV CLUSTER NS KEY VALUE [COMMENT]
delete-item    APP ENV CLUSTER NS KEY
```

- `get-namespaces --json` 输出原始 namespace 数组；不带 flag 输出可读列表。
- `get-namespace --json` 输出原始对象 `{baseInfo,format,items:[{item:{id,key,value,...},isModified,isDeleted,oldValue?}],itemModifiedCnt,...}`，保留包装、旧值和额外字段；不带 flag 输出表格，非 properties 显示 `content` 原文。表格里的 `MODIFIED` / `DELETED` 是草稿态标记。
- `get-item` 输出完整 item JSON；键不存在或同名多条时失败，不输出伪空对象，也不在多义时静默挑一条。
- `get-release` 请求 `/apps/{APP}/envs/{ENV}/clusters/{CLUSTER}/namespaces/{NS}/releases/active?page=0&size=1`，从分页裸数组选择 `[0]`，输出该 DTO JSON。`configurations` 保留为 JSON 对象字符串，`isAbandoned` 必须为 false。仅真正空数组输出 `null`；404、错误或异常结构绝不是空基线。不要使用返回 404 的 `/releases/latest`。
- 机器 JSON 命令 stdout 仅含 JSON，诊断走 stderr，失败返回非零；每个 URL 路径参数独立编码。
- `create-item` POST `/item`，body 为 `{tableViewOperType:"create",type:"0",key,value,comment}`，已有键由服务拒绝。`update-item` 先读草稿，严格只更新现有非删除 item，PUT `/item` 时保留其他属性；未传 COMMENT 时保留旧注释，显式空字符串清空注释。
- `set-item` 对存在项执行上述更新，对不存在项创建；已标删除项停止，不当作普通项或缺失项。`delete-item` 先查非删除 item 的 id，再 DELETE `/items/{id}`。
- 仅 PUT `/item` 和 DELETE `/items/{id}` 沿用源脚本的 HTTP 200 空响应契约；非空响应仍须有效 JSON 且不能是错误 DTO，创建/查询必须有有效 JSON。写入成功返回后仍须读回核实实际草稿。
- 增删改只操作草稿，不自动发布。非 properties 的 YAML/JSON/XML/text 通常存于单项 `content`，应保留整段内容，不能当 properties 拆键写入。
- 传入 `publish` 命令会在发出任何请求前按 Usage 失败退出——本技能不提供发布通道。

## 写入纪律（所有环境一视同仁）

1. 写入前先读当前草稿：`get-namespace`（或 `get-item`）拿到目标键当前草稿值与状态，区分「已发布未改」「草稿已改」「已标删除」。
2. 展示完整目标：APP / ENV / CLUSTER / NS / KEY、当前草稿值、目标值、COMMENT 处理方式，取得用户本轮明确确认后再写；DEV/QA/PRE/PRO 一视同仁，「早先说过改」不能代替本轮确认。只修改被授权的键。
3. 写入成功后读回核实实际草稿（`get-item`），确认草稿已为目标值；不把「草稿已改」报成「已生效」。
4. 删除键前展示该键当前生效值（`get-release` 的 configurations），确认删除影响后再执行。
5. 需要发布时：把「应用 / 配置分组 / 环境 / 差异清单」交 `apollo-config` 技能走发布门禁（完整差异审查 + 真人本轮 fresh 确认），或交真人在 Apollo 门户发布。发布覆盖整个 namespace，可能立即影响客户端，本技能不代发。

## 离线验证

运行 `python3 -B "$SKILL_DIR/scripts/test_apollo.py"` 与 `bash -n "$SKILL_DIR/scripts/apollo.sh"`。测试仅使用本地 HTTP mock、测试凭据与隔离临时目录，含「publish 命令在发请求前被拒绝」的回归用例；不连接真实 Apollo 做实测。

## 统一配置

本技能的门户地址与凭据路径统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量（`APOLLO_BASE_URL`、`APOLLO_APIKEY`、`APOLLO_TOKEN`）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.apollo_portal` | Apollo 内部 API 基地址（`APOLLO_BASE_URL` 可覆盖） |
| `urls.apollo_dev` | 门户入口站点 |
| `credential_files.apollo_apikey` | API key 文件路径（第一优先） |
| `credential_files.apollo_portal_token` | Portal token 文件路径（第二优先） |
