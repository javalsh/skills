---
name: ztc-db-query
description: 通过 DBServe 外部 API 只读查询 ZTC 真实数据库（库/分组/表/列/索引/执行SQL/SQL预校验/PG日志/公共库表结构/库名查重）。当需要查线上真实数据验证 SQL 结果、确认字段真实取值或枚举分布、查看线上表结构/行数/索引、排查慢查询与报错、发现库与归属、新建库前查重名，而本地库只有表结构没有数据时使用。
---

# ZTC 真实库只读查询（DBServe）

本地库通常**只有表结构、没有真实数据**；真实数据只能通过 DBServe 外部 API 获取。
本 skill 用 `scripts/dbserve.py`（纯 Python 标准库，无额外依赖）封装 DBServe 的只读接口，
内置 **API Key 认证、只读护栏、限流节流(10 次/分钟)、429 退避、元数据本地缓存**。

- Base URL：从统一配置 `urls.dbserve` 读取（`DBSERVE_BASE_URL` 可覆盖；需内网/VPN）
- 统一响应信封：`{code, data, msg}`，`code=0` 成功、`1` 业务错误
- 共 **13 个子命令**，全部只读

## 前置条件

- 已连内网/VPN。
- 鉴权二选一（`DBSERVE_AUTH=auto|apikey|sso` 控制，默认 `auto`）：
  - **通道一 API Key**：管理平台 **Create API Key** 自助申请，放置在
    环境变量 `DBSERVE_API_KEY` 或统一配置 `credential_files.dbserve_api_key` 指向的文件（默认 `~/.zhaopin/dbserve_api_key`）。
  - **通道二 SSO**（auto 模式下缺 Key 时自动兜底）：依赖 `agent-browser` CLI
    （`npm install -g agent-browser@latest`，需 Node.js >= 24）与同级安装的
    `zpsso-login` skill（或用 `ZPSSO_ENSURE_LOGIN` 指定其 `ensure-login.sh` 路径）。
    登录读取 `~/.zhaopin/credential` 全部委托 ensure-login.sh 完成。
- **绝不**在回复/日志中打印 API Key 或 SSO token。缺 Key 且 SSO 不可用时脚本输出配置指引而非异常栈。

## 调用方式

脚本路径相对于本 skill 根目录：

```bash
python3 scripts/dbserve.py <子命令> [参数]
```

**全局开关**（放在子命令之前）：
| 开关 | 作用 |
|---|---|
| `--raw` | 打印完整响应信封 `{code,data,msg}`（默认只打印 `data`） |
| `--no-cache` | 绕过元数据本地缓存，强制实时请求 |

**输出**：默认打印 `data` 部分 JSON（`ensure_ascii=False`、缩进 2），便于阅读与二次处理。

## 通用机制

- **认证**：双通道，进程内解析一次。
  - Key 通道：请求头 `X-API-Key`；读取顺序 `DBSERVE_API_KEY` → 统一配置 `credential_files.dbserve_api_key` 指向的文件。
  - SSO 通道：请求头 `Authorization: Bearer <token>`；token 取 agent-browser 会话中 dbserve 页面的
    `INNER_AUTHENTICATION` Cookie，Cookie 缺失时自动调 zpsso-login 的 `ensure-login.sh` 登录后重读；
    token 不做磁盘缓存，每次进程启动现取。浏览器会话名 `AGENT_BROWSER_SESSION`（默认取统一配置 `db_zhaopin.session_name`，与 db-zhaopin 共用）。
  - `DBSERVE_AUTH`：`auto`(默认，缺 Key 才走 SSO) / `apikey`(只用 Key，缺失报错) / `sso`(跳过 Key)。
    带 Key 收到 401 不自动切 SSO，按提示重建 Key 或显式 `DBSERVE_AUTH=sso`。
- **只读护栏**：`query` 客户端预检 SQL 首词白名单（`SELECT/SHOW/DESCRIBE/DESC/EXPLAIN/WITH/TABLE/VALUES`），
  自动剥离 `/* */`、`--`、`#` 前缀注释后判断；服务端同样强制只读。写操作直接拒绝、exit=1、不触网。
- **LIMIT 护栏**：`query --limit n` 仅在「纯 SELECT 且 SQL 中无 LIMIT」时自动追加 `LIMIT n`；已有 LIMIT 或非 SELECT 不改动。
- **限流**：默认 10 次/分钟。脚本内置滑动窗口节流 + 遇 HTTP 429 指数退避重试（最多 4 次）。
- **缓存**：元数据类结果落 `~/.cache/dbserve/`，TTL 默认 600s（可用 `DBSERVE_CACHE_TTL` 调整）；
  缓存键含请求参数，不同参数互不污染。时效/决策类结果不缓存（见各子命令标注）。
- **错误**：`code!=0` 或 HTTP 非 200/429 时打印 `错误: ...` 并 exit=1。

## 子命令完整参考

### 1. databases — 有权限的库列表
`GET /api/v1/sql/databases`｜缓存：是
```bash
python3 scripts/dbserve.py databases
```
返回 `data=[]`，元素：`id`(即 db_id)、`dbname`、`alias_name`、`domainname`、`dbtype`、`dbversion`、`vip`。
**后续所有 `--db-id` 都取这里的 `id`。**

### 2. groups — 同构分库分组列表
`GET /api/v1/sql/groups`｜缓存：是
```bash
python3 scripts/dbserve.py groups
```
元素在 databases 基础上多 `source_dbname`（逻辑分组名），用于分组批量查询。

### 3. tables — 表列表（行数/大小/注释）
`GET /api/v1/sql/tables`｜缓存：是
```bash
python3 scripts/dbserve.py tables --db-id 1827144
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--db-id` | 是 | 数据库 ID |

返回 `data=[]`，元素：`table_name`(含 schema 前缀,如 `public.users`)、`schema`、`dbname`、`row_count`、`table_size`、`table_comment`；`columns`/`indexes` 恒为空（用 describe/columns/indexes 按需加载）。

### 4. columns — 表列定义
`GET /api/v1/sql/table/columns`｜缓存：是
```bash
python3 scripts/dbserve.py columns --db-id N --table public.users
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--db-id` | 是 | 数据库 ID |
| `--table` | 是 | 表名(含 schema 前缀,取自 tables) |

返回 `data=[{table_name,schema,dbname,columns:[ColumnInfo],indexes:[]}]`。
ColumnInfo：`column_name`、`data_type`、`column_default`、`is_nullable`(YES/NO)、`char_max_length`、`numeric_precision`、`numeric_scale`、`column_comment`、`ordinal_position`。

### 5. indexes — 表索引列表
`GET /api/v1/sql/table/indexes`｜缓存：是
```bash
python3 scripts/dbserve.py indexes --db-id N --table public.users
```
参数同 columns。返回 `data=[{...,indexes:[IndexInfo]}]`。
IndexInfo：`index_name`、`column_name`、`is_unique`、`is_primary`、可选 `index_method`/`index_definition`/`index_predicate`。

### 6. describe — 列+索引合并（推荐看表结构用）
内部合并 columns+indexes 两次调用｜缓存：是
```bash
python3 scripts/dbserve.py describe --db-id N --table public.users
```
参数同 columns。返回 `data=[{table_name,schema,dbname,columns,indexes}]`，一次拿全表结构，省配额。

### 7. query — 执行只读 SQL
`POST /api/v1/sql/execute`｜缓存：**否**
```bash
# 单库
python3 scripts/dbserve.py query --db-id 1827144 --sql "SELECT * FROM public.t WHERE id=1" --limit 10
# 分组批量
python3 scripts/dbserve.py query --mode group --db-ids 1,2,3 --sql "SELECT count(*) FROM t"
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--sql` | 是 | 只读 SQL（首词白名单预检） |
| `--db-id` | single 必填 | 目标库 ID |
| `--mode` | 否 | `single`(默认)/`group` |
| `--db-ids` | group 必填 | 库 ID 列表,逗号分隔 |
| `--limit` | 否 | 无 LIMIT 时自动追加的行数上限 |

返回 `data=[]`：single 1 个元素、group 每库 1 个。元素：`columns[]`、`rows[](每行 {列:值})`、`row_count`、`execution_time`、`dbname`、`alias_name`。

### 8. validate — SQL 语法/表结构预校验（不执行）
`POST /api/v1/sql/validate`｜缓存：否｜sql 自动 URL 编码
```bash
python3 scripts/dbserve.py validate --db-id N --sql "UPDATE t SET a=1 WHERE id=2"
python3 scripts/dbserve.py validate --group user_db_group --sql "SELECT 1"
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--sql` | 是 | 待校验 SQL(可多条,分号分隔) |
| `--db-id` | 二选一 | 定位目标库做表/列存在性校验 |
| `--group` | 二选一 | 分组名(与 --db-id 互斥,优先) |

**两层判断**：接口始终 HTTP 200；第 1 层看外层 `code`(0 通过/1 未通过或异常)，第 2 层遍历 `data.statements[].errors`。
`data={valid,msg,dbname?,db_type?,statements:[{index,sql,type,valid,errors[]}]}`；`statements` 为空=参数级错误；`type=SERVICE_ERROR`=服务层异常(如未找到目标库)。

### 9. pglogs — PG 运行日志（慢查询/报错排障）
`GET /api/v1/logs/pg`｜缓存：**否**（时效数据）
```bash
python3 scripts/dbserve.py pglogs --db-name a_jobhunt_hero \
  --start "2026-11-15 00:00:00" --end "2026-11-16 23:59:59" --min-duration-ms 1000 --size 20
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--db-name` | 是 | 数据库名 |
| `--start`/`--end` | 是 | `YYYY-MM-DD HH:MM:SS`，跨度 ≤7 天 |
| `--level` | 否 | 级别精确匹配 ERROR/WARNING/LOG |
| `--keyword` | 否 | 消息体模糊搜索 |
| `--hostname` | 否 | 主机名精确匹配 |
| `--source-ip` | 否 | 采集源物理 IP,逗号分隔多值 |
| `--client-ip` | 否 | 客户端 IP 精确匹配 |
| `--min-duration-ms` | 否 | 慢查询最小耗时(ms) |
| `--page`/`--size` | 否 | 分页；size 默认 20 最大 200 |

返回 `data={list:[PgLogRecord],total,page,size}`。PgLogRecord：`timestamp`、`level`、`db_name`、`db_user`、`hostname`、`ip`、`pid`、`source_ip`、`message`、`msgbody`(含执行计划)、`log_id`、`duration`。

### 10. pub-dbs — 公共库列表（不分授权，含归属）
`GET /api/v1/databases`｜缓存：是
```bash
python3 scripts/dbserve.py pub-dbs --keyword bilink --page-size 100
python3 scripts/dbserve.py pub-dbs --scope team
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--keyword` | 否 | 按 dbname 模糊搜索 |
| `--scope` | 否 | `all`(默认)/`team`(仅本人团队) |
| `--page`/`--page-size` | 否 | 分页；page_size 最大 100 |

返回 `data={list:[DatabaseBrief],total,page,size}`。DatabaseBrief：`dbname`、`domainname`、`source`(ztc/it)、`username`、`dbowner`、`dbownerteam`。
**用于发现"还不知道/没权限"的库、拿 dbname+domainname、找 owner。** 翻页：`page*page_size < total` 时取 `page+1`。

### 11. pub-tables — 公共表列表（含表注释）
`GET /api/v1/databases/tables`｜缓存：是
```bash
python3 scripts/dbserve.py pub-tables --dbname bilink02 --domainname pgdb-bilink02.zpidc.com --keyword order
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--dbname` | 是 | 数据库名 |
| `--domainname` | 是 | 域名(多环境同名库精确定位) |
| `--keyword` | 否 | 按表名模糊搜索 |

返回 `data=[TableBrief]`：`table_name`、`schema`、`dbname`、`row_count`、`table_size`、`table_comment`。**不需要 db_id**；自动过滤 `sqldba_` 工具表；库不存在/离线返回 404。

### 12. pub-schema — 公共单表结构（含列备注，建知识库）
`GET /api/v1/databases/schema`｜缓存：是
```bash
python3 scripts/dbserve.py pub-schema --dbname bilink02 --domainname pgdb-bilink02.zpidc.com --table public.users
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--dbname` | 是 | 数据库名 |
| `--domainname` | 是 | 域名 |
| `--table` | 是 | 表名,可含 schema 前缀 |

返回 `data=TableSchema` 对象：`table_name`、`schema`、`dbname`、`columns`(含 `column_comment` 字段备注)、`indexes`；`row_count` 恒 null、`table_size`/`table_comment` 恒空（表注释用 pub-tables）。**建数据字典/领域语言/知识库的最佳来源。** 表不存在返回 404。

### 13. dbname-check — 库名重名检测
`GET /api/v1/database-names/{env}/check`｜缓存：**否**（命名决策需实时）
```bash
python3 scripts/dbserve.py dbname-check --env qa --dbname a_jobhunt_hero
```
| 参数 | 必填 | 说明 |
|---|---|---|
| `--env` | 是 | `production`/`qa` |
| `--dbname` | 是 | 待检测库名 |

返回 `data={environment,db_name,exists}`；`exists=true` 表示元数据中已存在同名库。

## 推荐工作流

**查真实数据主线**：`databases`(拿 db_id) → `tables`(看表) → `describe`(看结构) → `query --limit`(取数)；复杂 SQL 先 `validate`。
**排障主线**：`pglogs --min-duration-ms`(找慢查询) / `--level ERROR`(找报错) → 结合 `describe` 看索引定位全表扫。
**发现/知识库主线**：`pub-dbs`(找库+domainname) → `pub-tables`(看表+表注释) → `pub-schema`(看列+列备注)。
**新建库**：`dbname-check` 先查重名。

## 安全与配额规则（务必遵守）

- **只读**：仅 SELECT 系；写操作/DDL 执行一律不做（`validate` 只校验不执行）。
- **限流 10 次/分钟**：脚本已节流+退避；仍应避免无意义重复调用。
  - 缓存类：databases/groups/tables/columns/indexes/describe/pub-dbs/pub-tables/pub-schema（10 分钟，`--no-cache` 可绕过）。
  - 不缓存类：query / pglogs / dbname-check（每次真实请求）。
- **必带 LIMIT**：查数据尽量显式写 LIMIT 或用 `--limit`，避免大表全扫拖垮线上库。
- **生产库**：pglogs 时间跨度 ≤7 天；query 精确 WHERE + LIMIT。

## 能力边界（明确不整合）

- `/api/v1/dump/tasks/execute`（执行 QA 治理任务）：真实写操作（SSH 远程导出），与只读定位冲突。
- ZFlow(`/zflow/*`)、DBAdmin(`/dbadmin/*`) 接口：仅认各自专属 API Key，普通外部 Key 401。
- IT 数据源只读镜像(`/it/sql/*`)、QA 治理只读列表(`/dump/tasks`、`/dump/logs`)：可选未加。
- `/ai/discoveries`：文档正文缺失、用途不清，暂缓。

## 故障排查

| 现象 | 处理 |
|---|---|
| `未找到 DBServe API Key` | 仅 `DBSERVE_AUTH=apikey` 时出现；配置 Key 或改回 `auto` 走 SSO 兜底 |
| `agent-browser 未安装` | `npm install -g agent-browser@latest`（需 Node.js >= 24） |
| `未找到 zpsso-login 的 ensure-login.sh` | 安装 zpsso-login skill 到同级目录，或设 `ZPSSO_ENSURE_LOGIN` 指定路径 |
| `宁盾OTP 挑战需人工完成` | 按 zpsso-login 的 MFA 流程输入 6 位令牌码后重试（安装 gopass 可自动化） |
| `没有 INNER_AUTHENTICATION` | SSO 未登录或会话过期，重跑命令触发登录 |
| `网络错误` | 确认已连内网/VPN |
| HTTP 401（Key 通道） | API Key 无效/过期（Key 不支持续期，重新创建），或设 `DBSERVE_AUTH=sso` |
| HTTP 401（SSO 通道） | SSO 会话过期，重跑命令触发重新登录 |
| HTTP 403 | 已认证但无权访问目标库 |
| HTTP 404 | 库/表不存在或离线（pub-* 接口） |
| 持续 429 | 已超 10 次/分钟，等待窗口滑过再试 |
| 元数据疑似过期 | 加 `--no-cache` 强制实时 |

## 统一配置

本技能的服务地址、凭据路径与会话名统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量（`DBSERVE_BASE_URL`、`DBSERVE_API_KEY`、`AGENT_BROWSER_SESSION` 等）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.dbserve` | DBServe 服务地址（`DBSERVE_BASE_URL` 可覆盖） |
| `credential_files.dbserve_api_key` | API Key 文件路径 |
| `db_zhaopin.session_name` | agent-browser 会话名（`AGENT_BROWSER_SESSION` 可覆盖；与 db-zhaopin 共用） |
