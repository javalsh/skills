---
name: apollo-config-query
description: 只读查询与导出智联 Apollo 配置：查看 namespace 与单项、读取生效配置、导出应用全部配置、核对配置项与分环境差异、排查配置问题时使用，需明确 appId、env、cluster。本技能不修改草稿、不发布配置；增删改草稿改用 apollo-config-edit 技能，发布改用 apollo-config 技能并由真人确认后执行。
---

# Apollo 配置查询（只读）

**优先级：通道 A（OpenAPI 脚本）首选**——输出 JSON 机器可读、无需打断用户登录；无 token 时降级通道 B（浏览器）只读查询兜底。两条通道都只调用 GET，本技能不具备写草稿或发布能力。

## 通道 A：OpenAPI 脚本（首选）

### 全量导出：apollo_query.py

无需浏览器，一次性导出指定应用全部 namespace 的配置项（仅 GET）：

```bash
SKILL="$HOME/.qoder/skills/apollo-config-query"
python3 "$SKILL/scripts/apollo_query.py" --app-id java-a-jobhunt-hero --env PRO
python3 "$SKILL/scripts/apollo_query.py" --app-id java-a-jobhunt-hero --env PRO --format json --output result.json
```

Token 获取：登录 Apollo Portal → 管理员工具 → 开放平台授权管理 → 创建第三方应用 → 生成 Token → 写入统一配置 `credential_files.apollo_portal_token` 指向的文件（默认 `~/.zhaopin/apollo_portal_token`；或设 `APOLLO_TOKEN`）。

### 精确只读：apollo.sh

#### 连接与凭据

- 内部 API 地址从统一配置 `urls.apollo_portal` 读取（`APOLLO_BASE_URL` 可覆盖），门户入口为统一配置 `urls.apollo_dev` 对应站点（可用 `APOLLO_BASE_URL` 指向门户走 OpenAPI）。HTTP 会明文传输凭据与配置，仅在可信公司内网使用；不要把这类提示混入机器 JSON stdout。
- 使用本包 [scripts/apollo.sh](scripts/apollo.sh)，将 `SKILL_DIR` 设为本技能 `SKILL.md` 所在目录；入口自动定位同目录 Python helper，不依赖固定安装位置。仅需 Bash 与 Python 3.9+ 标准库。
- 凭据按序读取：统一配置 `credential_files.apollo_apikey` 文件 → `credential_files.apollo_portal_token` 文件 → 环境变量 `APOLLO_APIKEY` / `APOLLO_TOKEN`；以 `authorization` 请求头传递。不要用 Read 展示凭据，不要打印环境变量或开启命令追踪。
- 缺少凭据时，指导用户在 Apollo 门户「管理员工具 → 开放平台授权」获取授权，在本地安全保存为上述文件（仅本人可读，权限 600），或在本地安全设置环境变量；禁止让用户把 key 贴进聊天。
- 允许用 `APOLLO_BASE_URL` 指定合法 http/https 基地址（可带路径前缀，不带用户名、密码、query、fragment）。保留 HTTPS 证书校验；所有请求有 20 秒超时，拒绝任何重定向。
- 遇到 401，提示检查凭据有效性及目标 app/namespace 授权；其他 HTTP、JSON、网络或 TLS 错误均停止。查询失败不等于配置不存在，先查状态再下结论。

#### 命令契约

通过 `bash "$SKILL_DIR/scripts/apollo.sh" <command> ...` 调用；保持位置参数顺序，引用每个参数，不拼接源码。`ENV` 常用 `DEV/QA/PRE/PRO`（门户环境名如 `FAT`/`UAT`/`TOOLS` 按实际环境传入）；`CLUSTER` 通常为 `default`，不得自行切换目标。

```text
get-namespaces APP ENV CLUSTER [--json]
get-namespace  APP ENV CLUSTER NS [--json]
get-item       APP ENV CLUSTER NS KEY
get-release    APP ENV CLUSTER NS
```

- `get-namespaces --json` 输出原始 namespace 数组；不带 flag 输出可读列表。
- `get-namespace --json` 输出原始对象 `{baseInfo,format,items:[{item:{id,key,value,...},isModified,isDeleted,oldValue?}],itemModifiedCnt,...}`，保留包装、旧值和额外字段；不带 flag 输出表格，非 properties 显示 `content` 原文。表格里的 `MODIFIED` / `DELETED` 是草稿态标记，只读呈现，不代表本技能改过配置。
- `get-item` 输出完整 item JSON；键不存在或同名多条时失败，不输出伪空对象，也不在多义时静默挑一条。
- `get-release` 请求 `/apps/{APP}/envs/{ENV}/clusters/{CLUSTER}/namespaces/{NS}/releases/active?page=0&size=1`，从分页裸数组选择 `[0]`，输出该 DTO JSON。`configurations` 保留为 JSON 对象字符串，`isAbandoned` 必须为 false。仅真正空数组输出 `null`；404、错误或异常结构绝不是空基线。不要使用返回 404 的 `/releases/latest`。
- 机器 JSON 命令 stdout 仅含 JSON，诊断走 stderr，失败返回非零；每个 URL 路径参数独立编码。
- 非 properties 的 YAML/JSON/XML/text 存于单项 `content`，核对时按整段值比，不要当 properties 拆键。
- 传入写命令（`create-item` / `update-item` / `set-item` / `delete-item` / `publish`）会在发出任何请求前按 Usage 失败退出——本技能不提供写与发布通道。

#### 需要改配置或发布时

本技能只取证，不动配置。要落地下一步时：

1. 改草稿：用 `apollo-config-edit` 技能（只改不发布，写入前展示差异并取得本轮确认）；需求群流水线内配置变更按 req-group-backend brief「配置变更」执行。
2. 发布：用 `apollo-config` 技能，它保留草稿写入、全量差异审查与发布门禁契约，且发布必须拿到真人本轮明确确认；或真人在 Apollo 门户操作。
3. 事后用本技能只读复核：逐环境读实际生效值，区分「该环境本就不配置」「配了没发布」「读取处不对」三种结论，不把「草稿已改」报成「已生效」。

#### 离线验证

运行 `python3 -B "$SKILL_DIR/scripts/test_apollo.py"` 与 `bash -n "$SKILL_DIR/scripts/apollo.sh"`。测试仅使用本地 HTTP mock、测试凭据与隔离临时目录，含「写命令在发请求前被拒绝」的回归用例；不连接真实 Apollo 做实测。

## 通道 B：浏览器查询（只读，无 token 时兜底）

### 前置条件

- browser-use MCP 可用
- Apollo Portal 网络可达（内网或 VPN）
- 用户能在浏览器中完成 SSO 登录

### 参数说明

| 参数 | 必填 | 默认值 | 说明 |
|------|------|--------|------|
| app-id | 是 | — | Apollo 应用 ID，如 `java-a-jobhunt-hero` |
| env | 是 | — | 环境：`PRO` / `PRE` / `FAT` / `UAT` / `TOOLS` 等 |
| cluster | 否 | `default` | 集群名 |
| host | 否 | 统一配置 `urls.apollo_dev` | Apollo Portal 地址 |
| namespace | 否 | 全部 | 只查询指定 namespace |

### 执行流程

#### Step 1：打开 Apollo Portal 并等待用户登录

```
navigate_page → https://{host}/apps/{app-id}/envs/{env}/clusters/{cluster}/namespaces
```

如果页面跳转到 SSO 登录页（`zpsso.zhaopin.com`），提示用户登录。用户登录成功后继续。

#### Step 2：获取 namespace 列表

通过 `evaluate_script` 执行 JavaScript 获取 namespaces 列表：

```javascript
() => {
  const pre = document.querySelector('pre');
  const namespaces = JSON.parse(pre.textContent);
  return JSON.stringify(namespaces.map(n => n.baseInfo.namespaceName));
}
```

页面返回的是 JSON 数据（被浏览器渲染在 `<pre>` 标签中），结构为：
```json
[{"baseInfo": {"namespaceName": "application", ...}, "items": [...]}, ...]
```

#### Step 3：逐个获取每个 namespace 的配置项

对每个 namespace 执行 `evaluate_script`：

```javascript
async () => {
  const base = 'https://{host}';
  const nsName = '{namespaceName}';
  const resp = await fetch(base + `/apps/{app-id}/envs/{env}/clusters/{cluster}/namespaces/${nsName}/items`);
  const text = await resp.text();
  const items = JSON.parse(text);
  return JSON.stringify(items.map(it => ({key: it.key, value: it.value, comment: it.comment || ''})));
}
```

items 响应结构为数组，每项包含 `key`、`value`、`comment` 字段。

#### Step 4：汇总输出

将结果整理为以下格式输出给用户：

```
============================================================
Apollo 配置查询结果
============================================================
Portal:  {host}
App ID:  {app-id}
环境:    {env}
集群:    {cluster}
命名空间: {N} 个
配置项:  {M} 个
============================================================

┌─ Namespace: {name} ({format})  [{count} 项]
│  {key}  =  {value}  # {comment}
│  ...
└──────────────────────────────────────────────────────────
```

如果用户要求 JSON 格式，输出完整 JSON 结构。

### 完整示例

以 `java-a-jobhunt-hero` / `PRO` 为例：

1. `navigate_page` → `<Apollo 门户地址，取统一配置 urls.apollo_dev>/apps/java-a-jobhunt-hero/envs/PRO/clusters/default/namespaces`
2. 如果跳转 SSO，提示用户登录
3. `evaluate_script` 获取 namespace 列表 → 得到 12 个 namespace
4. 对每个 namespace 执行 `evaluate_script` 获取 items
5. 汇总输出：12 个 namespace，794 个配置项

### 降级策略

| 场景 | 处理 |
|------|------|
| 页面跳转到 SSO 登录 | 提示用户登录，等待用户确认后继续 |
| 某个 namespace 获取失败 | 记录错误，继续获取其他 namespace |
| browser-use 不可用 | 改用通道 A OpenAPI 脚本 |

## 安全约束

- 全部通道只调用 GET：不写草稿、不发布、不接触任何变更接口；需要落地配置时：改草稿用 `apollo-config-edit`、发布用 `apollo-config`（发布门禁 + 真人确认）或交真人执行
- **凭证零泄露**：不在输出、日志或对话中泄露 cookie 或 token 内容
- **网络异常降级**：单个 namespace 获取失败不影响其他 namespace
- **读不到 ≠ 没配置**：404、错误 DTO、结构异常都不是空基线；结论要分清「该环境没配」「配了没发布」「读取处不对」

## 统一配置

本技能的门户地址与凭据路径统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量与 CLI 参数（`APOLLO_BASE_URL`、`APOLLO_APIKEY`、`APOLLO_TOKEN`、`--host`、`--token-path`）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.apollo_portal` | apollo.sh 内部 API 基地址（`APOLLO_BASE_URL` 可覆盖） |
| `urls.apollo_dev` | apollo_query.py 默认 Portal 地址（`--host` 可覆盖） |
| `credential_files.apollo_apikey` | API key 文件路径（第一优先） |
| `credential_files.apollo_portal_token` | Portal token 文件路径（第二优先；`--token-path` / `APOLLO_TOKEN` 可覆盖） |
