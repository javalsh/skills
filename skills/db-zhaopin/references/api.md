# dbserve /api/v1 接口参考

服务地址：`https://dbserve.dev.zhaopin.com`。

## 鉴权

| 通道 | 请求头 |
|------|--------|
| 本人 API Key | `X-API-Key: <个人 Key>` |
| SSO | `Authorization: Bearer <INNER_AUTHENTICATION>` |

- 只认 `X-API-Key` 与 `Authorization` 两个头；平台标准的 `x-zp-apikey` 在此端点被忽略，返回 `请提供 X-API-Key 或 Authorization 认证信息`。
- API Key 在 apikey 平台（apikey.dev.zhaopin.com）对应 `dbserve-api` scope；key 不含该 scope 时以 `API Key 认证失败` 拒绝。
- API Key 取用顺序：`ZHAOPIN_DB_APIKEY`（显式指定，不再回落）> `~/.zhaopin/api_key` > `~/.zhaopin/dbApiKey`。标准文件被拒（2xx + `API Key 认证失败`）时自动回落到专用文件，并在本进程后续请求中沿用回落凭证。
- 401，以及 2xx 下 `API Key 认证失败` / `SSO 认证失败` / `请提供 X-API-Key` 等 msg，均归一为鉴权失败（退出码 2）。
- 使用 SSO 时可通过纯 Bearer 请求，不再要求在浏览器中执行全部 HTTP 调用。Key 权限取决于申请人，不得借用他人凭证绕过授权。

## 端点

前缀：ops = `/api/v1/sql`，it = `/api/v1/it/sql`。

| 端点 | 方法 | 参数 |
|------|------|------|
| `{前缀}/databases` | GET | 无 |
| `{前缀}/tables` | GET | `db_id` |
| `{前缀}/table/columns` | GET | `db_id`, `table_name` |
| `{前缀}/execute` | POST | 以下 JSON 请求体 |
| `/api/v1/sql/groups` | GET | 无；仅 ops |

```json
{"sql": "select 1", "mode": "single", "db_id": 123}
```

```json
{"sql": "select 1", "mode": "group", "group": "asset01-16", "db_ids": [1, 2, 3]}
```

单库查询必须有 `db_id`，没有默认库。编号只在本机房内有效，禁止把 ops 的编号传给 it。

## 响应

```json
{"code": 0, "data": [], "msg": "success"}
```

`code != 0` 表示业务失败，`msg` 为原因。各端点的 `data` 形态：

- `databases`：`[{id, dbname, alias_name, domainname, dbtype, dbversion, vip}]`。`dbtype` 使用 `PostgreSQL` / `MySQL` / `SqlServer` / `Oracle`；`dbversion` 可含类型前缀。
- `groups`：库条目加 `source_dbname`（逻辑组名），成员 `id` 即单库 `db_id`。
- `tables`：`[{table_name, schema, dbname, columns, indexes, row_count, table_size}]`。`table_name` 包含 schema，字段详情另查 `table/columns`。`row_count` 是统计估算值，未更新统计时可能为 0，真实行数须用 `select count(*)`。
- `table/columns`：`[{table_name, schema, columns: [{column_name, data_type, column_default, is_nullable, char_max_length, numeric_precision, numeric_scale, column_comment, ordinal_position}]}]`。精确传递带 schema 的 `table_name`，否则可能得到空字段列表。
- `execute`：`[{columns: [...], rows: [{列名: 值}], row_count, execution_time, dbname, alias_name}]`。分组查询每个成员库各有一个结果集。

## 错误与限制

| 现象 | 处置 |
|------|------|
| 401 | 更新凭证或重新登录；不能当作权限问题 |
| 403 | 申请数据库授权，重新登录不能解决 |
| 429 | 所有接口合计 10 次/分钟；至少等一分钟，不立即重试 |
| 3xx | 检查通道与端点变化；客户端不跟随重定向 |
| 2xx + HTML | 端点不存在或返回 SPA 外壳；不要当成查询成功 |
| 400 `单库模式必须指定 db_id` | 校验 `mode=single` 请求体 |

库清单、分组、表与字段允许短时缓存；查询结果不缓存。两个机房可能存在同名库，名称和编号均不能跨源直接复用。
