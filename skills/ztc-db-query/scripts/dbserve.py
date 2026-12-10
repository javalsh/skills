#!/usr/bin/env python3
"""DBServe ZTC 数据源只读查询 CLI。

封装 DBServe 外部 API 的 ZTC 数据源接口（库列表/分组/表/列/索引/执行SQL/校验SQL），
内置双通道认证（API Key / SSO Bearer）、只读预检、限流节流(10次/分钟)、429 退避重试与元数据本地缓存。

鉴权通道由 DBSERVE_AUTH=auto|apikey|sso 控制（默认 auto）：
auto 按 环境变量 DBSERVE_API_KEY -> ~/.zhaopin/dbserve_api_key -> SSO(agent-browser+zpsso-login) 兜底。
绝不打印凭证。
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

BASE_URL = os.environ.get("DBSERVE_BASE_URL") or cfg("urls.dbserve")
API = BASE_URL + "/api/v1"
CACHE_DIR = Path(os.environ.get("DBSERVE_CACHE_DIR", str(Path.home() / ".cache" / "dbserve")))
RATE_STATE = CACHE_DIR / "ratelimit.json"
CACHE_TTL = int(os.environ.get("DBSERVE_CACHE_TTL", "600"))
RATE_PER_MIN = 10
HTTP_TIMEOUT = 60

READONLY_KEYWORDS = {"select", "show", "describe", "desc", "explain", "with", "table", "values"}


def die(msg, code=1):
    sys.stderr.write("错误: %s\n" % msg)
    sys.exit(code)


_AUTH = None  # 进程内缓存 (header_name, header_value)


def _api_key():
    key = os.environ.get("DBSERVE_API_KEY", "").strip()
    if key:
        return key
    path = Path(cfg("credential_files.dbserve_api_key")).expanduser()
    if path.exists():
        key = path.read_text().strip()
        if key:
            return key
    return ""


def find_login_script():
    """定位 zpsso-login 的 ensure-login.sh：环境变量覆盖 > 安装同级布局 > 仓库布局。"""
    override = os.environ.get("ZPSSO_ENSURE_LOGIN", "").strip()
    if override:
        p = Path(override)
        return p if p.is_file() else None
    root = Path(__file__).resolve().parents[1]
    for cand in (root.parent / "zpsso-login" / "scripts" / "ensure-login.sh",
                 root.parents[1] / "general" / "zpsso-login" / "scripts" / "ensure-login.sh"):
        if cand.is_file():
            return cand
    return None


def _browser_env():
    return dict(os.environ,
                AGENT_BROWSER_SESSION=os.environ.get("AGENT_BROWSER_SESSION")
                or cfg("db_zhaopin.session_name"))


def read_cookie_token():
    """从 agent-browser 会话读取 dbserve 页面的 INNER_AUTHENTICATION Cookie 值。

    token 是凭证：只经返回值传递，任何输出/日志都不落。
    """
    js = ("location.origin === new URL(%s).origin ? "
          '(document.cookie.split("; ").find(c => c.startsWith("INNER_AUTHENTICATION=")) || "")'
          '.slice("INNER_AUTHENTICATION=".length) : ""' % json.dumps(BASE_URL))
    try:
        proc = subprocess.run(["agent-browser", "eval", "--stdin"], input=js,
                              capture_output=True, text=True, env=_browser_env(), timeout=30)
    except Exception:
        return ""
    try:
        value = json.loads(proc.stdout)
    except ValueError:
        return ""
    return value if isinstance(value, str) else ""


def load_sso_token():
    if not shutil.which("agent-browser"):
        die("agent-browser 未安装（npm install -g agent-browser@latest，需 Node.js >= 24）")
    env = _browser_env()
    # open 可能因 SSO 重定向超时，忽略退出码，以能否读到 Cookie 为准
    try:
        subprocess.run(["agent-browser", "open", BASE_URL + "/"],
                       capture_output=True, env=env, timeout=90)
    except Exception:
        pass
    token = read_cookie_token()
    if not token:
        script = find_login_script()
        if script is None:
            die("未找到 zpsso-login 的 ensure-login.sh：请安装 zpsso-login skill，"
                "或用 ZPSSO_ENSURE_LOGIN 指定脚本路径")
        try:
            # stderr 透传便于定位卡点；stdout（可能含敏感回显）丢弃
            proc = subprocess.run([str(script), BASE_URL + "/"], env=env,
                                  stdout=subprocess.DEVNULL, timeout=300)
        except Exception as e:
            die("执行 ensure-login.sh 失败: %s" % e)
        if proc.returncode == 2:
            die("宁盾OTP 挑战需人工完成（gopass 未安装）：请按 zpsso-login 的 MFA 流程"
                "输入 6 位令牌码后重试")
        if proc.returncode != 0:
            die("zpsso-login 登录失败（exit=%d），请检查 zpsso-login skill 与内网连接" % proc.returncode)
        token = read_cookie_token()
    if not token:
        die("dbserve 页面中没有 INNER_AUTHENTICATION（SSO 未登录或会话过期）")
    return token


def auth_mode():
    mode = os.environ.get("DBSERVE_AUTH", "auto").strip().lower()
    if mode not in ("auto", "apikey", "sso"):
        die("无效的 DBSERVE_AUTH=%s（可选 auto/apikey/sso）" % mode)
    return mode


def resolve_auth():
    """返回 (header_name, header_value)，进程内解析一次并缓存。"""
    global _AUTH
    if _AUTH:
        return _AUTH
    mode = auth_mode()
    key = _api_key()
    if mode == "sso":
        _AUTH = ("Authorization", "Bearer " + load_sso_token())
    elif key:
        _AUTH = ("X-API-Key", key)
    elif mode == "apikey":
        die("未找到 DBServe API Key。请设置环境变量 DBSERVE_API_KEY，"
            "或将 Key 写入 ~/.zhaopin/dbserve_api_key（可在 DBServe 管理平台 Create API Key 申请）")
    else:
        _AUTH = ("Authorization", "Bearer " + load_sso_token())
    return _AUTH


def throttle():
    """客户端令牌桶：滑动 60s 窗口内最多 RATE_PER_MIN 次请求。"""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    now = time.time()
    stamps = []
    if RATE_STATE.exists():
        try:
            stamps = [t for t in json.loads(RATE_STATE.read_text()) if now - t < 60]
        except Exception:
            stamps = []
    if len(stamps) >= RATE_PER_MIN:
        wait = 60 - (now - stamps[0]) + 0.2
        sys.stderr.write("[throttle] 已达 %d 次/分钟 限流，等待 %.1fs\n" % (RATE_PER_MIN, wait))
        time.sleep(wait)
        now = time.time()
        stamps = [t for t in stamps if now - t < 60]
    stamps.append(now)
    RATE_STATE.write_text(json.dumps(stamps))


def request(method, path, params=None, body=None):
    url = API + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    auth_header, auth_value = resolve_auth()
    headers = {auth_header: auth_value, "Content-Type": "application/json"}
    for attempt in range(4):
        throttle()
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429:
                wait = 2 ** attempt * 2
                sys.stderr.write("[429] 服务端限流，%ds 后重试\n" % wait)
                time.sleep(wait)
                continue
            if e.code == 401:
                if auth_header == "X-API-Key":
                    die("HTTP 401: API Key 无效/过期（Key 不支持续期，请在 DBServe 管理平台重建），"
                        "或设 DBSERVE_AUTH=sso 改走 SSO 登录")
                die("HTTP 401: SSO 会话过期，重新执行命令触发登录，或检查 zpsso-login skill")
            die("HTTP %d: %s" % (e.code, e.read().decode("utf-8", "replace")[:500]))
        except urllib.error.URLError as e:
            die("网络错误: %s（确认已连内网/VPN）" % e)
    die("重试次数用尽（持续 429）")


def unwrap(envelope):
    if envelope.get("code") != 0:
        die("业务错误 code=%s msg=%s" % (envelope.get("code"), envelope.get("msg")))
    return envelope.get("data")


def cached(key, fetch, use_cache=True):
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    f = CACHE_DIR / (key + ".json")
    if use_cache and f.exists() and time.time() - f.stat().st_mtime < CACHE_TTL:
        return json.loads(f.read_text())
    data = fetch()
    f.write_text(json.dumps(data, ensure_ascii=False))
    return data


def strip_leading_comments(sql):
    s = sql.strip()
    while True:
        if s.startswith("/*"):
            end = s.find("*/")
            s = s[end + 2:].strip() if end != -1 else ""
        elif s.startswith("--") or s.startswith("#"):
            nl = s.find("\n")
            s = s[nl + 1:].strip() if nl != -1 else ""
        else:
            return s


def first_keyword(sql):
    s = strip_leading_comments(sql)
    m = re.match(r"[A-Za-z]+", s)
    return m.group(0).lower() if m else ""


def assert_readonly(sql):
    kw = first_keyword(sql)
    if kw not in READONLY_KEYWORDS:
        die("只读护栏：仅允许 %s 开头的查询语句，收到 '%s'" % ("/".join(sorted(READONLY_KEYWORDS)), kw or sql[:20]))


def apply_limit(sql, limit):
    if not limit:
        return sql
    if re.search(r"\blimit\b", sql, re.I):
        return sql
    if first_keyword(sql) != "select":
        return sql
    return sql.rstrip().rstrip(";") + " LIMIT %d" % limit


def out(data, raw=False, envelope=None):
    payload = envelope if raw else data
    print(json.dumps(payload, ensure_ascii=False, indent=2))


# ---------- 子命令 ----------

def cmd_databases(args):
    data = cached("databases", lambda: unwrap(request("GET", "/sql/databases")), not args.no_cache)
    out(data, args.raw)


def cmd_groups(args):
    data = cached("groups", lambda: unwrap(request("GET", "/sql/groups")), not args.no_cache)
    out(data, args.raw)


def cmd_tables(args):
    data = cached("tables_%d" % args.db_id,
                  lambda: unwrap(request("GET", "/sql/tables", {"db_id": args.db_id})),
                  not args.no_cache)
    out(data, args.raw)


def cmd_columns(args):
    data = cached("cols_%d_%s" % (args.db_id, args.table),
                  lambda: unwrap(request("GET", "/sql/table/columns",
                                         {"db_id": args.db_id, "table_name": args.table})),
                  not args.no_cache)
    out(data, args.raw)


def cmd_indexes(args):
    data = cached("idx_%d_%s" % (args.db_id, args.table),
                  lambda: unwrap(request("GET", "/sql/table/indexes",
                                         {"db_id": args.db_id, "table_name": args.table})),
                  not args.no_cache)
    out(data, args.raw)


def cmd_describe(args):
    cols = cached("cols_%d_%s" % (args.db_id, args.table),
                  lambda: unwrap(request("GET", "/sql/table/columns",
                                         {"db_id": args.db_id, "table_name": args.table})),
                  not args.no_cache)
    idx = cached("idx_%d_%s" % (args.db_id, args.table),
                 lambda: unwrap(request("GET", "/sql/table/indexes",
                                        {"db_id": args.db_id, "table_name": args.table})),
                 not args.no_cache)
    merged = []
    for c, i in zip(cols, idx):
        merged.append({
            "table_name": c.get("table_name"),
            "schema": c.get("schema"),
            "dbname": c.get("dbname"),
            "columns": c.get("columns", []),
            "indexes": i.get("indexes", []),
        })
    out(merged, args.raw)


def cmd_query(args):
    assert_readonly(args.sql)
    sql = apply_limit(args.sql, args.limit)
    body = {"sql": sql, "mode": args.mode}
    if args.mode == "single":
        if args.db_id is None:
            die("single 模式必须提供 --db-id")
        body["db_id"] = args.db_id
    else:
        if not args.db_ids:
            die("group 模式必须提供 --db-ids（逗号分隔）")
        body["db_ids"] = [int(x) for x in args.db_ids.split(",") if x.strip()]
    envelope = request("POST", "/sql/execute", body=body)
    out(unwrap(envelope), args.raw, envelope)


def cmd_validate(args):
    body = {"sql": urllib.parse.quote(args.sql)}
    if args.group:
        body["groupname"] = args.group
    elif args.db_id is not None:
        dbs = cached("databases", lambda: unwrap(request("GET", "/sql/databases")), True)
        hit = next((d for d in dbs if d.get("id") == args.db_id), None)
        if not hit:
            die("db_id=%d 不在有权限的数据库列表中" % args.db_id)
        body["dbname"] = hit["dbname"]
        body["domainname"] = hit["domainname"]
    envelope = request("POST", "/sql/validate", body=body)
    # validate 始终 HTTP 200，需两层判断：外层 code + data.statements
    out(envelope.get("data"), args.raw, envelope)


def slug(s):
    return re.sub(r"[^A-Za-z0-9_.-]", "_", s)


def cmd_pglogs(args):
    params = {"db_name": args.db_name, "start_time": args.start, "end_time": args.end}
    if args.level:
        params["level"] = args.level
    if args.keyword:
        params["keyword"] = args.keyword
    if args.hostname:
        params["hostname"] = args.hostname
    if args.source_ip:
        params["source_ip"] = args.source_ip
    if args.client_ip:
        params["client_ip"] = args.client_ip
    if args.min_duration_ms is not None:
        params["min_duration_ms"] = args.min_duration_ms
    if args.page is not None:
        params["page"] = args.page
    if args.size is not None:
        params["size"] = args.size
    # 时效数据，不缓存
    out(unwrap(request("GET", "/logs/pg", params)), args.raw)


def cmd_pub_dbs(args):
    params = {"page": args.page or 1, "page_size": args.page_size or 20}
    if args.keyword:
        params["keyword"] = args.keyword
    if args.scope:
        params["scope"] = args.scope
    key = "pubdbs_%s" % slug(json.dumps(params, sort_keys=True))
    out(cached(key, lambda: unwrap(request("GET", "/databases", params)), not args.no_cache), args.raw)


def cmd_pub_tables(args):
    params = {"dbname": args.dbname, "domainname": args.domainname}
    if args.keyword:
        params["keyword"] = args.keyword
    key = "pubtables_%s" % slug(json.dumps(params, sort_keys=True))
    out(cached(key, lambda: unwrap(request("GET", "/databases/tables", params)), not args.no_cache), args.raw)


def cmd_pub_schema(args):
    params = {"dbname": args.dbname, "domainname": args.domainname, "tablename": args.table}
    key = "pubschema_%s" % slug(json.dumps(params, sort_keys=True))
    out(cached(key, lambda: unwrap(request("GET", "/databases/schema", params)), not args.no_cache), args.raw)


def cmd_dbname_check(args):
    # 命名决策必须取实时结果，不缓存
    out(unwrap(request("GET", "/database-names/%s/check" % args.env, {"dbname": args.dbname})), args.raw)


def build_parser():
    p = argparse.ArgumentParser(prog="dbserve.py", description="DBServe ZTC 只读查询 CLI")
    p.add_argument("--raw", action="store_true", help="打印完整响应信封(code/data/msg)")
    p.add_argument("--no-cache", action="store_true", help="绕过元数据本地缓存")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("databases", help="获取有权限的数据库列表(含 db_id)").set_defaults(fn=cmd_databases)
    sub.add_parser("groups", help="获取同构分库分组列表").set_defaults(fn=cmd_groups)

    t = sub.add_parser("tables", help="获取表列表(含行数/大小/注释)")
    t.add_argument("--db-id", type=int, required=True)
    t.set_defaults(fn=cmd_tables)

    c = sub.add_parser("columns", help="获取表列定义")
    c.add_argument("--db-id", type=int, required=True)
    c.add_argument("--table", required=True, help="表名(含 schema 前缀, 如 public.users)")
    c.set_defaults(fn=cmd_columns)

    i = sub.add_parser("indexes", help="获取表索引列表")
    i.add_argument("--db-id", type=int, required=True)
    i.add_argument("--table", required=True)
    i.set_defaults(fn=cmd_indexes)

    d = sub.add_parser("describe", help="合并列+索引, 一次拿全表结构")
    d.add_argument("--db-id", type=int, required=True)
    d.add_argument("--table", required=True)
    d.set_defaults(fn=cmd_describe)

    q = sub.add_parser("query", help="执行只读 SQL")
    q.add_argument("--sql", required=True)
    q.add_argument("--db-id", type=int, help="single 模式目标库 ID")
    q.add_argument("--mode", choices=["single", "group"], default="single")
    q.add_argument("--db-ids", help="group 模式库 ID 列表, 逗号分隔")
    q.add_argument("--limit", type=int, help="SQL 无 LIMIT 时自动追加的行数上限")
    q.set_defaults(fn=cmd_query)

    v = sub.add_parser("validate", help="SQL 语法/表结构预校验(不执行)")
    v.add_argument("--sql", required=True)
    v.add_argument("--db-id", type=int, help="定位目标库做表结构校验(与 --group 互斥)")
    v.add_argument("--group", help="同构分库分组名(与 --db-id 互斥, 优先)")
    v.set_defaults(fn=cmd_validate)

    pg = sub.add_parser("pglogs", help="查询 PG 运行日志(慢查询/报错排障, 不缓存)")
    pg.add_argument("--db-name", required=True)
    pg.add_argument("--start", required=True, help="开始时间 YYYY-MM-DD HH:MM:SS")
    pg.add_argument("--end", required=True, help="结束时间 YYYY-MM-DD HH:MM:SS(与start间隔<=7天)")
    pg.add_argument("--level", help="日志级别精确匹配, 如 ERROR/WARNING/LOG")
    pg.add_argument("--keyword", help="消息体模糊搜索")
    pg.add_argument("--hostname", help="主机名精确匹配")
    pg.add_argument("--source-ip", help="采集源物理IP, 逗号分隔多值")
    pg.add_argument("--client-ip", help="客户端IP精确匹配")
    pg.add_argument("--min-duration-ms", type=float, help="慢查询最小耗时(ms)")
    pg.add_argument("--page", type=int)
    pg.add_argument("--size", type=int, help="每页条数, 默认20 最大200")
    pg.set_defaults(fn=cmd_pglogs)

    pd = sub.add_parser("pub-dbs", help="公共库列表(不分授权, ZTC+IT, 含归属人/团队)")
    pd.add_argument("--keyword", help="按 dbname 模糊搜索")
    pd.add_argument("--scope", choices=["all", "team"], help="team=仅本人所属团队")
    pd.add_argument("--page", type=int)
    pd.add_argument("--page-size", type=int, help="每页数量, 最大100")
    pd.set_defaults(fn=cmd_pub_dbs)

    pt = sub.add_parser("pub-tables", help="公共表列表(dbname+domainname定位, 含表注释)")
    pt.add_argument("--dbname", required=True)
    pt.add_argument("--domainname", required=True)
    pt.add_argument("--keyword", help="按表名模糊搜索")
    pt.set_defaults(fn=cmd_pub_tables)

    ps = sub.add_parser("pub-schema", help="公共单表结构(含列备注, 适合建知识库)")
    ps.add_argument("--dbname", required=True)
    ps.add_argument("--domainname", required=True)
    ps.add_argument("--table", required=True, help="表名, 可含 schema 前缀")
    ps.set_defaults(fn=cmd_pub_schema)

    dn = sub.add_parser("dbname-check", help="库名重名检测(不缓存)")
    dn.add_argument("--env", choices=["production", "qa"], required=True)
    dn.add_argument("--dbname", required=True)
    dn.set_defaults(fn=cmd_dbname_check)
    return p


def main():
    auth_mode()  # fail-fast：缓存命中也不放过非法的 DBSERVE_AUTH
    args = build_parser().parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
