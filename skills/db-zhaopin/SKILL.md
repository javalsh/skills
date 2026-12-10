---
name: db-zhaopin
description: Use when 查询智联线上生产数据库、搜索库名、查看表结构或字段、执行只读 SQL、按分库组查询数据，或排查线上记录；支持 ops/ZTC 与 it 机房，不适用于 QA 数据库。
---

# dbserve 生产库只读查询

通过 DBServe 的 `/api/v1` 接口查询生产库（服务地址从统一配置 `urls.dbserve` 读取，`DBSERVE_BASE_URL` 可覆盖），不再使用旧 `db.zhaopin.com` 浏览器查询接口。数据库名称从源码数据源配置或平台库清单获取，不要猜测。

| site | 机房 | 接口前缀 | 分库组 |
|------|------|----------|--------|
| `ops` | ZTC | `/api/v1/sql` | 支持 |
| `it` | IT | `/api/v1/it/sql` | 不支持 |

**只支持生产库，不支持 QA。** 本地脚本前置检查 SQL，服务端仍须强制执行只读策略与权限校验；本地关键字检查不是完整 SQL 解析器。

## 前置条件与鉴权

- 使用 `python3`，仅依赖标准库。
- API Key 通过 `X-API-Key` 头发送，按以下顺序取用：
  1. 标准 apikey 文件（路径来自统一配置 `credential_files.db_api_key`，默认 `~/.zhaopin/api_key`；与其他技能一致，申请与刷新见技能 `zhaopin-api-key`）
  2. dbserve 专用文件（路径来自统一配置 `credential_files.db_api_key_alt`，默认 `~/.zhaopin/dbApiKey`；回落项）
- **实测：标准 `api_key` 若不含 `dbserve-api` scope，dbserve 会以 `API Key 认证失败` 拒绝**；脚本会自动回落到专用文件，并在本进程后续请求中沿用回落凭证，不会每次都多打一轮。设置了 `ZHAOPIN_DB_APIKEY` 即视为显式指定，不再回落文件。
- 没有可用 API Key 时，使用 `agent-browser` 和 `zpsso-login` 登录目标站点，从该站点 Cookie 获取 `INNER_AUTHENTICATION`，通过 Bearer 请求头发送。
- 登录脚本默认从相邻 `zpsso-login/scripts/ensure-login.sh` 查找，兼容仓库目录及安装后的 Cursor/Qoder 目录。
- 申请 Key：在 apikey 门户（地址来自统一配置 `urls.apikey_portal`）创建含 `dbserve-api` scope 的 Key 并写入标准 apikey 文件（申请链接见技能 `zhaopin-api-key`）；没有 `dbserve-api` tenant 权限时，用 dbserve 个人中心创建并写入 dbserve 专用文件。两者都 `chmod 600`。不要把 Key、Cookie 或 Bearer 输出到聊天、日志或提交进仓库。

## 使用流程

```bash
SKILL_DIR="<本 skill 目录>"

# 搜索库名及中文别名，结果标明机房
"$SKILL_DIR/scripts/dbserve.sh" list ihr

# 同名库先明确机房，再查看表清单与字段
"$SKILL_DIR/scripts/dbserve.sh" tables ihr --site it
"$SKILL_DIR/scripts/dbserve.sh" columns ihr public.businesslog --site it

# 使用已确认的库名、表名及字段执行只读查询
"$SKILL_DIR/scripts/dbserve.sh" query "select id from public.businesslog limit 10" --db ihr --site it

# ops 分库组先查成员，再查询
"$SKILL_DIR/scripts/dbserve.sh" groups asset
"$SKILL_DIR/scripts/dbserve.sh" query "select 1" --group asset01-16
```

| 子命令 | 说明 |
|--------|------|
| `list [关键字]` | 匹配库名/别名；不带关键字仅输出统计，不展开全量库名 |
| `tables <库名>` | 表清单、行数、大小 |
| `columns <库名> <表名>` | 字段、类型、可空、默认值、注释 |
| `groups [关键字]` | ops 分库组与成员 |
| `query "<SQL>" --db <库名>` | 单库只读查询 |
| `query "<SQL>" --group <组名>` | ops 分组只读查询，与 `--db` 互斥 |

- 除 `groups` 外均可指定 `--site ops|it`。跨机房同名库必须指定机房；任何机房清单失败时，不允许自动选择另一个机房执行查询。分组查询拒绝 `--site it`。
- 所有子命令支持 `--json`；输出完整数据部分，不包含接口的 `code/msg` 信封。`list --json` 不带关键字时仍为统计摘要。
- 默认表格输出截断长单元格及大结果集；完整结果使用 `--json`。
- 表名沿用 `tables` 返回的完整名称（如 `public.businesslog`），不要省略 schema。
- `tables` 返回的行数是数据库统计估算值，未更新统计时可能为 0，不能当真实行数；要准数须执行 `select count(*)`。
- `--db` 也能从 JDBC URL 或旧 `IP|库名|端口|版本` 形式提取库名，但不会按旧 host 直接连接；仍须在当前权限的清单中唯一匹配。
- `dbserve.sh --help` 和各子命令的 `--help` 不需要鉴权。

## 环境变量

| 变量 | 默认值 / 用途 |
|------|---------------|
| `ZHAOPIN_DB_AUTH` | `auto`；可用 `apikey` 或 `sso` 强制指定通道 |
| `ZHAOPIN_DB_APIKEY` | 显式指定 API Key；设置后不再回落文件 |
| `ZHAOPIN_DB_APIKEY_FILE` | dbserve 专用 key 文件，默认取统一配置 `credential_files.db_api_key_alt` |
| `ZPSSO_ENSURE_LOGIN` | 覆盖相邻技能中的登录脚本路径 |
| `AGENT_BROWSER_SESSION` | 默认取统一配置 `db_zhaopin.session_name` |
| `ZHAOPIN_DB_CACHE_DIR` | `~/.zhaopin/cache/db-zhaopin/` |
| `ZHAOPIN_DB_CACHE_TTL` | `600` 秒；`0` 禁用缓存读取 |
| `DBSERVE_BASE_URL` | 默认取统一配置 `urls.dbserve`；仅覆盖为可信服务，凭证会发送到该地址 |

## 安全与排错

- 仅放行 `SELECT` / `WITH` / `SHOW` / `DESCRIBE` / `EXPLAIN`；拒绝写入/DDL 关键字、多语句及可执行注释。不要通过改写 SQL 绕过校验。
- 元数据缓存按凭证隔离，不缓存查询结果或凭证明文。平台所有接口合计限流 10 次/分钟，优先利用缓存，避免反复探查。
- **401 / 退出码 2**：凭证缺失或失效。更新 Key，或显式指定 `ZHAOPIN_DB_AUTH=sso` 排查；无效 Key 不会自动切换为 SSO。
- **403 / 退出码 3**：缺少数据库权限，在 dbserve 申请授权；反复登录无效。
- **429 / 退出码 4**：限流，至少等待一分钟再重试；脚本不会立即重试。
- **重定向、HTML、业务失败 / 退出码 1**：接口或契约异常，检查路径，不要当作鉴权失败反复登录。库名不唯一、非法 SQL 也返回 1。
- `list` 未命中返回 0 并显示候选；部分机房失败时保留成功机房的结果，不能据此断言失败机房没有该库。

接口契约与响应结构见 [references/api.md](references/api.md)。

## 本地回归

```bash
python3 -m unittest discover -s "$SKILL_DIR/scripts/tests" -v
```

测试使用临时凭证、临时 HOME 和本地 HTTP 接口桩，不连接生产数据库；SSO 通过浏览器命令桩验证。

## 统一配置

本技能的服务地址、凭据路径与会话名统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量（`DBSERVE_BASE_URL`、`ZHAOPIN_DB_APIKEY_FILE`、`ZHAOPIN_DB_APIKEY`、`AGENT_BROWSER_SESSION` 等）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.dbserve` | DBServe 服务地址（`DBSERVE_BASE_URL` 可覆盖） |
| `credential_files.db_api_key` | 标准 apikey 文件路径 |
| `credential_files.db_api_key_alt` | dbserve 专用 key 文件路径（`ZHAOPIN_DB_APIKEY_FILE` 可覆盖） |
| `urls.apikey_portal` | apikey 申请门户 |
| `db_zhaopin.session_name` | agent-browser 会话名（`AGENT_BROWSER_SESSION` 可覆盖；ztc-db-query 共用） |
