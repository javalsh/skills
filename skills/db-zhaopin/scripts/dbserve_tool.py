#!/usr/bin/env python3
"""dbserve 生产库只读查询内核。"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

DEFAULT_TIMEOUT_SECONDS = 30.0

SITE_PREFIX = {"ops": "/api/v1/sql", "it": "/api/v1/it/sql"}
SITES = ("ops", "it")

# 允许的只读语句首关键字（对齐 dbserve 服务端策略）
_READ_ONLY_HEADS = {"SELECT", "WITH", "SHOW", "DESCRIBE", "EXPLAIN"}

# 明确禁止的写 / 管理类关键字（词边界匹配）
_WRITE_KEYWORDS = {
    "INSERT", "UPDATE", "DELETE", "MERGE", "REPLACE", "UPSERT",
    "DROP", "ALTER", "CREATE", "TRUNCATE", "RENAME",
    "GRANT", "REVOKE", "SET", "CALL", "EXEC", "EXECUTE",
    "LOCK", "UNLOCK", "COMMIT", "ROLLBACK", "SAVEPOINT",
    "INTO",  # SELECT ... INTO 写出
}

_LINE_COMMENT_RE = re.compile(r"--[^\n]*")
_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
# 单/双引号字符串字面量（含 SQL 的 '' / "" 转义）：字面量内容不是语法，判定前先摘掉
_STRING_LITERAL_RE = re.compile(r"'(?:[^']|'')*'|\"(?:[^\"]|\"\")*\"")
_HEAD_RE = re.compile(r"^\(*\s*([A-Za-z]+)")
_WORD_RE = re.compile(r"[A-Za-z_]+")

# 输出预算
_CELL_MAX_CHARS = 80
_LIST_RESULT_LIMIT = 20
_TABLE_ROWS_LIMIT = 300
_QUERY_ROWS_LIMIT = 200
_SIMILAR_LIMIT = 10
_SIMILAR_THRESHOLD = 0.3

_AUTH_HINT = (
    "可用凭证：① 标准 apikey 文件 ~/.zhaopin/api_key；② dbserve 专用文件 "
    "~/.zhaopin/dbApiKey；③ 环境变量 ZHAOPIN_DB_APIKEY；④ 用 zpsso-login 登录后走 SSO Bearer。"
)

# dbserve 把凭证问题也放在 2xx + code!=0 里返回，需按 msg 归一到鉴权失败（退出码 2）
_AUTH_FAILURE_MARKERS = ("API Key 认证失败", "SSO 认证失败", "请提供 X-API-Key")

# 标准 apikey 被 dbserve 拒时切到专用文件；once 切换后本进程内沿用，避免每次请求都多打一轮
_CREDENTIAL_STATE = {"use_fallback": False}


def _credential(use_fallback: bool) -> Tuple[str, str]:
    if use_fallback:
        return (
            os.environ.get("DBSERVE_AUTH_FALLBACK_HEADER", ""),
            os.environ.get("DBSERVE_AUTH_FALLBACK_VALUE", ""),
        )
    return os.environ.get("DBSERVE_AUTH_HEADER", ""), os.environ.get("DBSERVE_AUTH_VALUE", "")


def _has_fallback_credential() -> bool:
    header, value = _credential(True)
    primary_header, primary_value = _credential(False)
    return bool(value) and (header, value) != (primary_header, primary_value)


def _is_auth_failure(status: int, parsed: Optional[Mapping[str, Any]]) -> bool:
    if status == 401:
        return True
    if isinstance(parsed, Mapping) and parsed.get("code"):
        message = str(parsed.get("msg") or "")
        return any(marker in message for marker in _AUTH_FAILURE_MARKERS)
    return False


def _auth_message(detail: str) -> str:
    tried = "标准 Key 与 dbserve 专用 Key 均被拒" if _CREDENTIAL_STATE["use_fallback"] else ""
    return f"{detail}{'（' + tried + '）' if tried else ''}。{_AUTH_HINT}"


class DbError(Exception):
    """dbserve 调用失败（基类）。"""


class AuthError(DbError):
    """凭证缺失或已过期（401）。"""


class PermissionDenied(DbError):
    """已认证但对目标库无授权（403）。"""


class RateLimited(DbError):
    """触发 dbserve 限流（429）。"""


class EndpointUnavailable(DbError):
    """接口不可用：端点不存在（2xx + HTML）或通道已下线（3xx）。"""


# --------------------------------------------------------------------------- #
# 缓存
# --------------------------------------------------------------------------- #

# 清单 / 表 / 字段的落盘缓存位置（~/.cache 在部分机器上不可写，故落在 ~/.zhaopin 下）
_CACHE_DIR = Path(
    os.environ.get("ZHAOPIN_DB_CACHE_DIR") or (Path.home() / ".zhaopin" / "cache" / "db-zhaopin")
)

CACHE_TTL_SECONDS = float(os.environ.get("ZHAOPIN_DB_CACHE_TTL", "600"))


def cache_key(name: str) -> str:
    """缓存名附凭证指纹：库清单随凭证权限而变，不同凭证不得共用缓存。"""
    header, value = _credential(_CREDENTIAL_STATE["use_fallback"])
    fingerprint = hashlib.sha256(f"{header}\n{value}".encode()).hexdigest()[:8]
    stem, _, ext = name.rpartition(".")
    return f"{stem}-{fingerprint}.{ext}" if stem else f"{name}-{fingerprint}"


def cache_get(name: str) -> Optional[Any]:
    path = _CACHE_DIR / cache_key(name)
    try:
        if time.time() - path.stat().st_mtime > CACHE_TTL_SECONDS:
            return None
        return json.loads(path.read_text())
    except Exception:  # noqa: BLE001 - 缓存不可用即视为未命中
        return None


def cache_put(name: str, data: Any) -> None:
    try:
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
        (_CACHE_DIR / cache_key(name)).write_text(json.dumps(data, ensure_ascii=False))
    except Exception:  # noqa: BLE001 - 写缓存失败不影响查询
        pass


# --------------------------------------------------------------------------- #
# HTTP 传输
# --------------------------------------------------------------------------- #


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """不跟随重定向：3xx 是「通道已下线」的信号，跟到登录页会掩盖真实原因。"""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D102
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def _truncate(text: str, limit: int = 300) -> str:
    return text if len(text) <= limit else text[:limit] + "…"


def _looks_like_html(body: str) -> bool:
    head = body.lstrip()[:64].lower()
    return head.startswith("<!doctype html") or head.startswith("<html") or "<title>" in head


def _send_once(method: str, url: str, data: Optional[bytes], header_name: str, header_value: str) -> Tuple[int, str, str]:
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header(header_name, header_value)
    if data is not None:
        req.add_header("content-type", "application/json")
    try:
        with _OPENER.open(req, timeout=DEFAULT_TIMEOUT_SECONDS) as resp:
            return resp.status, resp.read().decode(errors="replace"), resp.headers.get("content-type", "")
    except urllib.error.HTTPError as e:
        headers = e.headers
        return e.code, e.read().decode(errors="replace"), (headers.get("content-type", "") if headers else "")
    except urllib.error.URLError as e:
        raise DbError(f"dbserve 网络不可达：{e}") from e


def _parse_body(status: int, body: str) -> Optional[Any]:
    if not 200 <= status < 300:
        return None
    try:
        return json.loads(body)
    except ValueError:
        return None


def _request(
    method: str,
    path: str,
    params: Optional[Mapping[str, Any]] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> Any:
    """发起 dbserve 请求并返回信封中的 data；标准 Key 被拒时切到专用 Key 重试一次。"""
    use_fallback = _CREDENTIAL_STATE["use_fallback"]
    base = (os.environ.get("DBSERVE_BASE_URL") or cfg("urls.dbserve")).rstrip("/")
    url = base + path
    if params:
        url += "?" + urllib.parse.urlencode(dict(params))

    data = json.dumps(payload).encode() if payload is not None else None

    while True:
        header_name, header_value = _credential(use_fallback)
        if not header_name or not header_value:
            raise AuthError(_auth_message("缺少活数据凭证"))

        status, body, ctype = _send_once(method, url, data, header_name, header_value)
        parsed = _parse_body(status, body)

        if (not use_fallback) and _has_fallback_credential() and _is_auth_failure(status, parsed):
            use_fallback = True
            _CREDENTIAL_STATE["use_fallback"] = True
            continue
        break

    if 300 <= status < 400:
        raise EndpointUnavailable(
            f"活数据接口不可用（HTTP {status}，{_truncate(body.strip()) or '无响应体'}）："
            "端点发生重定向，通道可能已下线"
        )
    if status == 403:
        raise PermissionDenied(
            "活数据权限不足（403）：当前账号对目标数据库没有访问授权。"
            "请在 dbserve 上申请该库权限（重复登录无法解决）"
        )
    if status == 429:
        raise RateLimited(
            "dbserve 触发限流（所有接口合计 10 次/分钟）：请勿立即重试，"
            "减少探查轮次（先定准库名再查表结构），缓存 10 分钟内有效"
        )
    if status == 401 or _is_auth_failure(status, parsed):
        raise AuthError(_auth_message("活数据鉴权失败：凭证无效、已过期或无对应库权限"))
    if status >= 400:
        raise DbError(f"dbserve 调用失败（HTTP {status}）：{_truncate(body.strip())}")

    if parsed is None:
        if "text/html" in ctype or _looks_like_html(body):
            raise EndpointUnavailable(
                f"活数据接口不可用（HTTP {status}，返回 HTML 外壳而非 JSON）："
                "端点不存在或通道已下线"
            )
        raise DbError(f"dbserve 响应非合法 JSON（HTTP {status}，Content-Type={ctype or '未知'}）")

    if not isinstance(parsed, Mapping):
        raise DbError("dbserve 响应格式异常：非 JSON 对象")
    code = parsed.get("code", 0)
    if code != 0:
        msg = _truncate(str(parsed.get("msg") or "").strip())
        raise DbError(f"dbserve 返回错误（code={code}）" + (f"：{msg}" if msg else ""))
    return parsed.get("data")


# --------------------------------------------------------------------------- #
# 库清单与路由
# --------------------------------------------------------------------------- #


class Entry:
    """库清单条目：``(site, db_id)`` 成对命名空间。"""

    __slots__ = ("site", "db_id", "dbname", "alias_name", "dbtype", "dbversion")

    def __init__(self, site: str, raw: Mapping[str, Any]):
        self.site = site
        self.db_id = raw.get("id")
        self.dbname = str(raw.get("dbname") or "")
        self.alias_name = str(raw.get("alias_name") or "")
        self.dbtype = str(raw.get("dbtype") or "")
        self.dbversion = str(raw.get("dbversion") or "")

    def line(self) -> str:
        alias = f"（{self.alias_name}）" if self.alias_name and self.alias_name != self.dbname else ""
        version = self.dbversion
        if self.dbtype and version.lower().startswith(self.dbtype.lower()):
            version = version[len(self.dbtype):].strip()
        tail = " ".join(t for t in (self.dbtype, version) if t)
        return f"- {self.dbname}{alias} | site={self.site}" + (f" | {tail}" if tail else "")

    def detail(self) -> str:
        return (
            f"site={self.site}，dbname={self.dbname}，dbversion={self.dbversion}，"
            f"alias_name={self.alias_name or '（无）'}"
        )


def load_databases(site: str) -> List[Mapping[str, Any]]:
    """列举某源可访问库清单（落盘缓存）。"""
    cached = cache_get(f"databases-{site}.json")
    if isinstance(cached, list):
        return cached
    data = _request("GET", f"{SITE_PREFIX[site]}/databases")
    entries = data if isinstance(data, list) else []
    cache_put(f"databases-{site}.json", entries)
    return entries


def collect_entries(sites: Sequence[str]) -> Tuple[List[Entry], Dict[str, DbError]]:
    """聚合多源清单；单源失败不拖垮另一源，失败原因交给调用方展示。"""
    entries: List[Entry] = []
    failures: Dict[str, DbError] = {}
    for site in sites:
        try:
            raw = load_databases(site)
        except DbError as e:
            failures[site] = e
            continue
        entries.extend(Entry(site, item) for item in raw if isinstance(item, Mapping))
    return entries, failures


def _failures_text(failures: Mapping[str, DbError]) -> str:
    return "；".join(f"{site}：{err}" for site, err in failures.items())


def _raise_if_all_failed(entries: Sequence[Entry], failures: Mapping[str, DbError]) -> None:
    """全部源都失败时把真实原因抛出，避免被"未命中库"的文案掩盖（如 401 鉴权）。"""
    if not entries and failures:
        raise next(iter(failures.values()))


def _extract_dbname(database: str) -> str:
    """容忍连接串形态入参（jdbc url / ``IP|dbname|port|version``），取出纯库名。"""
    name = (database or "").strip()
    if "|" in name:
        parts = name.split("|")
        if len(parts) >= 2 and parts[1].strip():
            return parts[1].strip()
    if "/" in name:
        name = name.rsplit("/", 1)[-1]
    return name.split("?", 1)[0].strip()


def _similar(name: str, entries: Sequence[Entry]) -> List[Entry]:
    scored = [
        (difflib.SequenceMatcher(None, name.lower(), e.dbname.lower()).ratio(), i, e)
        for i, e in enumerate(entries)
    ]
    scored = [t for t in scored if t[0] >= _SIMILAR_THRESHOLD]
    scored.sort(key=lambda t: (-t[0], t[1]))
    picked: List[Entry] = []
    seen = set()
    for _, _, entry in scored:
        key = (entry.dbname, entry.site)
        if key in seen:
            continue
        seen.add(key)
        picked.append(entry)
        if len(picked) >= _SIMILAR_LIMIT:
            break
    return picked


def resolve(database: str, site: Optional[str]) -> Entry:
    """库名必须解析到唯一的 (site, db_id)。"""
    name = _extract_dbname(database)
    if not name:
        raise DbError("未指定库名（--db）")
    sites = [site] if site else list(SITES)
    entries, failures = collect_entries(sites)
    _raise_if_all_failed(entries, failures)
    if site is None and failures:
        raise DbError(
            "部分源清单不可用，无法确认库名是否跨机房重复；请用 --site ops 或 --site it 指定："
            + _failures_text(failures)
        )

    matches = [e for e in entries if e.dbname == name]
    if matches:
        if len(matches) == 1:
            return matches[0]
        sites_hit = sorted({e.site for e in matches})
        detail = "；".join(e.detail() for e in matches)
        if len(sites_hit) > 1:
            raise DbError(
                f"库 {name!r} 在 ops / it 两个机房同时存在，请用 --site ops 或 --site it 指定：{detail}"
            )
        raise DbError(
            f"库 {name!r} 在 {sites_hit[0]} 源内有多条同名实例，"
            f"请结合源码数据源配置按 dbversion / alias 区分：{detail}"
        )

    lines = [
        f"库 {name!r} 不在当前凭证可访问的库清单中（也可能因无该库权限而不可见）。"
        "库名必须来自源码中的数据源配置，不得猜测。"
    ]
    nearby = _similar(name, entries)
    if nearby:
        lines.append("相近的库名候选（仅供核对，非完整清单）：")
        lines.extend(e.line() for e in nearby)
    if failures:
        lines.append("部分源清单拉取失败：" + _failures_text(failures))
    lines.append("提示：先用 `dbserve.sh list <关键字>` 搜到确切库名。")
    raise DbError("\n".join(lines))


# --------------------------------------------------------------------------- #
# 只读守卫
# --------------------------------------------------------------------------- #


def is_read_only_sql(sql: str) -> Tuple[bool, str]:
    """校验 SQL 是否为单条只读查询，规则与服务端一致。"""
    if not sql or not sql.strip():
        return False, "SQL 为空"
    if re.search(r"/\*(?:!|M!)", sql, re.IGNORECASE):
        return False, "不允许可执行注释"
    s = _LINE_COMMENT_RE.sub(" ", _BLOCK_COMMENT_RE.sub(" ", sql))
    s = _STRING_LITERAL_RE.sub("''", s).strip()
    s = s.rstrip().rstrip(";").strip()
    if not s:
        return False, "SQL 为空"
    if ";" in s:
        return False, "不允许多条语句（检测到分号分隔）"

    head = _HEAD_RE.match(s)
    if not head:
        return False, "无法识别语句类型"
    keyword = head.group(1).upper()
    if keyword not in _READ_ONLY_HEADS:
        return False, f"仅允许只读查询（SELECT/WITH/SHOW/DESCRIBE/EXPLAIN），检测到 {keyword}"

    bad = {w.upper() for w in _WORD_RE.findall(s)} & _WRITE_KEYWORDS
    if bad:
        return False, f"检测到禁止的关键字：{', '.join(sorted(bad))}"
    return True, ""


# --------------------------------------------------------------------------- #
# 渲染
# --------------------------------------------------------------------------- #


def _dwidth(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _clip(text: str, limit: int = _CELL_MAX_CHARS) -> str:
    text = text.replace("\n", "\\n")
    if _dwidth(text) <= limit:
        return text
    out, width = "", 0
    for ch in text:
        w = 2 if unicodedata.east_asian_width(ch) in "WF" else 1
        if width + w > limit - 1:
            break
        out += ch
        width += w
    return out + "…"


def _pad(text: str, width: int) -> str:
    return text + " " * max(0, width - _dwidth(text))


def render_table(columns: Sequence[str], rows: Sequence[Mapping[str, Any]], row_limit: int) -> str:
    """等宽表格渲染（按东亚字符显示宽度对齐）；行数超限截断。"""
    if not rows:
        return "（无数据）"
    total = len(rows)
    shown = list(rows[:row_limit])
    body = [[_clip("" if r.get(c) is None else str(r.get(c))) for c in columns] for r in shown]
    widths = [
        max([_dwidth(str(c))] + [_dwidth(b[i]) for b in body])
        for i, c in enumerate(columns)
    ]
    head = "  ".join(_pad(str(c), widths[i]) for i, c in enumerate(columns))
    sep = "  ".join("-" * w for w in widths)
    lines = [head, sep] + ["  ".join(_pad(v, widths[i]) for i, v in enumerate(b)) for b in body]
    lines.append(f"（{total} 行" + (f"，仅显示前 {row_limit} 行" if total > row_limit else "") + "）")
    return "\n".join(lines)


def render_result_sets(data: Any, as_json: bool) -> str:
    """渲染 execute 返回的结果集数组（group 模式下每成员库一个结果集）。"""
    if as_json:
        return json.dumps(data, ensure_ascii=False, indent=2)
    if not isinstance(data, list):
        return json.dumps(data, ensure_ascii=False, indent=2)
    blocks: List[str] = []
    for item in data:
        if not isinstance(item, Mapping):
            blocks.append(str(item))
            continue
        dbname = item.get("dbname") or "?"
        alias = str(item.get("alias_name") or "")
        title = f"库 {dbname}" + (f"（{alias}）" if alias and alias != dbname else "")
        title += f" | {item.get('row_count', '?')} 行 | {item.get('execution_time') or ''}".rstrip()
        cols = [str(c) for c in (item.get("columns") or [])]
        rows = item.get("rows") or []
        if not cols and rows and isinstance(rows[0], Mapping):
            cols = list(rows[0].keys())
        blocks.append(f"--- {title} ---\n" + render_table(cols, rows, _QUERY_ROWS_LIMIT))
    return "\n\n".join(blocks)


def _emit(text: str) -> None:
    print(text)


# --------------------------------------------------------------------------- #
# 子命令
# --------------------------------------------------------------------------- #


def _site_or_fail(site: Optional[str]) -> Optional[str]:
    if site is None:
        return None
    norm = site.strip().lower()
    if norm not in SITES:
        raise DbError(f"无效的 --site {site!r}：只能取 ops 或 it")
    return norm


def cmd_list(args: argparse.Namespace) -> int:
    site = _site_or_fail(args.site)
    sites = [site] if site else list(SITES)
    entries, failures = collect_entries(sites)
    _raise_if_all_failed(entries, failures)
    keyword = (args.keyword or "").strip().lower()

    if not keyword:
        if args.json:
            summary = {
                s: (
                    {"error": str(failures[s])} if s in failures else
                    {
                        "count": sum(1 for e in entries if e.site == s),
                        "dbtype": dict(Counter(e.dbtype or "未知" for e in entries if e.site == s)),
                    }
                )
                for s in sites
            }
            _emit(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        lines = ["活数据库统计摘要（未带关键字，不列库名）："]
        for s in sites:
            if s in failures:
                lines.append(f"- {s} 源：清单拉取失败——{failures[s]}")
                continue
            subset = [e for e in entries if e.site == s]
            dist = Counter(e.dbtype or "未知" for e in subset)
            dist_text = "、".join(f"{t} {n}" for t, n in dist.most_common()) or "（空）"
            lines.append(f"- {s} 源：{len(subset)} 个库；dbtype 分布：{dist_text}")
        if site is None:
            lines.append("请带关键字重新调用（匹配库名与别名），例如 `dbserve.sh list zcandidate`。")
        else:
            lines.append(f"请带关键字重新调用（匹配库名与别名），例如 `dbserve.sh list <关键字> --site {site}`。")
        _emit("\n".join(lines))
        return 0

    def rank(e: Entry) -> Optional[int]:
        db, alias = e.dbname.lower(), e.alias_name.lower()
        if keyword in (db, alias):
            return 0
        if db.startswith(keyword) or alias.startswith(keyword):
            return 1
        if keyword in db or keyword in alias:
            return 2
        return None

    ranked = sorted(
        ((r, i, e) for i, e in enumerate(entries) if (r := rank(e)) is not None),
        key=lambda t: (t[0], t[1]),
    )
    if not ranked:
        lines = [f"关键字 {args.keyword!r} 未命中任何库。"]
        nearby = _similar(keyword, entries)
        if nearby:
            lines.append("相近的库名候选（仅供核对，非完整清单）：")
            lines.extend(e.line() for e in nearby)
        if failures:
            lines.append("部分源清单拉取失败：" + _failures_text(failures))
        lines.append("库名应取自源码中的数据源配置；可换业务前缀/后缀再搜。")
        _emit("\n".join(lines))
        return 0

    matched = [e for _, _, e in ranked]
    total = len(matched)
    if args.json:
        _emit(json.dumps(
            [
                {
                    "site": e.site,
                    "dbname": e.dbname,
                    "alias_name": e.alias_name,
                    "dbtype": e.dbtype,
                    "dbversion": e.dbversion,
                }
                for e in matched
            ],
            ensure_ascii=False,
            indent=2,
        ))
        return 0
    lines = [f"关键字 {args.keyword!r} 命中 {total} 个库："]
    lines.extend(e.line() for e in matched[:_LIST_RESULT_LIMIT])
    if total > _LIST_RESULT_LIMIT:
        lines.append(
            f"…共 {total} 条，仅列出前 {_LIST_RESULT_LIMIT} 条，请收窄关键字后重搜。"
        )
    if failures:
        lines.append("部分源清单拉取失败：" + _failures_text(failures))
    _emit("\n".join(lines))
    return 0


def cmd_tables(args: argparse.Namespace) -> int:
    entry = resolve(args.database, _site_or_fail(args.site))
    cached = cache_get(f"tables-{entry.site}-{entry.db_id}.json")
    if isinstance(cached, list):
        data = cached
    else:
        data = _request("GET", f"{SITE_PREFIX[entry.site]}/tables", params={"db_id": entry.db_id})
        data = data if isinstance(data, list) else []
        cache_put(f"tables-{entry.site}-{entry.db_id}.json", data)

    if args.json:
        _emit(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    if not data:
        _emit(f"库 {entry.dbname}（site={entry.site}）没有可见的表。")
        return 0

    rows: List[Mapping[str, Any]] = []
    for item in data:
        if isinstance(item, Mapping):
            rows.append(
                {
                    "表名": item.get("table_name") or item.get("name") or "?",
                    "行数": item.get("row_count"),
                    "大小": item.get("table_size") or "",
                }
            )
        else:
            rows.append({"表名": str(item), "行数": None, "大小": ""})
    rows.sort(key=lambda r: str(r["表名"]))
    _emit(f"库 {entry.dbname}（site={entry.site}）共 {len(rows)} 张表：")
    _emit(render_table(["表名", "行数", "大小"], rows, _TABLE_ROWS_LIMIT))
    return 0


def cmd_columns(args: argparse.Namespace) -> int:
    entry = resolve(args.database, _site_or_fail(args.site))
    table = (args.table or "").strip()
    if not table:
        raise DbError("未指定表名")
    key = f"columns-{entry.site}-{entry.db_id}-{table}.json"
    cached = cache_get(key)
    if isinstance(cached, list):
        data = cached
    else:
        data = _request(
            "GET",
            f"{SITE_PREFIX[entry.site]}/table/columns",
            params={"db_id": entry.db_id, "table_name": table},
        )
        data = data if isinstance(data, list) else []
        cache_put(key, data)

    if args.json:
        _emit(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    flat: List[Mapping[str, Any]] = []
    for item in data:
        if isinstance(item, Mapping) and isinstance(item.get("columns"), list):
            flat.extend(c for c in item["columns"] if isinstance(c, Mapping))
        elif isinstance(item, Mapping):
            flat.append(item)
    if not flat:
        _emit(
            f"表 {table!r} 未返回字段信息：表可能不存在，或表名需带 schema 前缀"
            "（如 public.xxx，可先用 tables 子命令确认真实表名）。"
        )
        return 0
    rows = [
        {
            "字段": c.get("column_name") or c.get("name") or "?",
            "类型": c.get("data_type") or c.get("type") or "?",
            "可空": c.get("is_nullable") or "?",
            "默认值": c.get("column_default"),
            "注释": c.get("column_comment") or c.get("comment") or "",
        }
        for c in flat
    ]
    _emit(f"库 {entry.dbname}（site={entry.site}）表 {table} 共 {len(rows)} 个字段：")
    _emit(render_table(["字段", "类型", "可空", "默认值", "注释"], rows, _TABLE_ROWS_LIMIT))
    return 0


def cmd_groups(args: argparse.Namespace) -> int:
    """列举 ops 逻辑分库组（分片库批量查询的目标）。"""
    cached = cache_get("groups.json")
    if isinstance(cached, list):
        data = cached
    else:
        data = _request("GET", f"{SITE_PREFIX['ops']}/groups")
        data = data if isinstance(data, list) else []
        cache_put("groups.json", data)

    if args.json:
        _emit(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    members: Dict[str, List[str]] = {}
    for item in data:
        if not isinstance(item, Mapping):
            continue
        group = str(item.get("source_dbname") or "").strip()
        if group:
            members.setdefault(group, []).append(str(item.get("dbname") or ""))
    keyword = (args.keyword or "").strip().lower()
    names = sorted(n for n in members if not keyword or keyword in n.lower())
    if not names:
        _emit(f"未匹配到分库组{f'（关键字 {args.keyword!r}）' if keyword else ''}。")
        return 0
    lines = [f"ops 分库组共 {len(names)} 个" + (f"（关键字 {args.keyword!r}）" if keyword else "") + "："]
    for name in names[:_LIST_RESULT_LIMIT]:
        members_text = "、".join(sorted(set(members[name])))
        lines.append(f"- {name}（{len(set(members[name]))} 个成员库）：{_clip(members_text, 160)}")
    if len(names) > _LIST_RESULT_LIMIT:
        lines.append(f"…共 {len(names)} 个，仅列出前 {_LIST_RESULT_LIMIT} 个，请收窄关键字。")
    lines.append("用 `dbserve.sh query \"<sql>\" --group <组名>` 对该组各成员库执行同一条只读 SQL。")
    _emit("\n".join(lines))
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    ok, reason = is_read_only_sql(args.sql)
    if not ok:
        raise DbError(f"拒绝执行：{reason}。仅允许只读查询。")

    site = _site_or_fail(args.site)
    database = (args.db or "").strip()
    group = (args.group or "").strip()
    if database and group:
        raise DbError("--db 与 --group 互斥，请只指定其一")
    if not database and not group:
        raise DbError("需指定 --db <库名> 或 --group <分库组名>")
    if group and site == "it":
        raise DbError("分库组查询仅支持 ops，不能指定 --site it")

    if group:
        cached = cache_get("groups.json")
        data = cached if isinstance(cached, list) else _request("GET", f"{SITE_PREFIX['ops']}/groups")
        if not isinstance(cached, list):
            cache_put("groups.json", data)
        db_ids = [
            item.get("id")
            for item in data
            if isinstance(item, Mapping) and str(item.get("source_dbname") or "").strip() == group
        ]
        if not db_ids:
            raise DbError(f"分库组 {group!r} 未命中，可先用 `dbserve.sh groups <关键字>` 查看组名")
        result = _request(
            "POST",
            f"{SITE_PREFIX['ops']}/execute",
            payload={"sql": args.sql, "mode": "group", "group": group, "db_ids": db_ids},
        )
        _emit(render_result_sets(result, args.json))
        return 0

    entry = resolve(database, site)
    result = _request(
        "POST",
        f"{SITE_PREFIX[entry.site]}/execute",
        payload={"sql": args.sql, "mode": "single", "db_id": entry.db_id},
    )
    _emit(render_result_sets(result, args.json))
    return 0


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="dbserve.sh",
        description="dbserve 只读活数据查询（ops / it 双机房，生产库；QA 库不在此平台）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("list", help="搜索可访问的库；不带关键字只给统计摘要")
    p.add_argument("keyword", nargs="?", help="库名或别名关键字")
    p.add_argument("--site", choices=list(SITES), help="仅搜索指定机房（默认两源都搜）")
    p.add_argument("--json", action="store_true", help="输出原始 JSON")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("tables", help="列举某库的表清单")
    p.add_argument("database", help="库名（取自源码数据源配置）")
    p.add_argument("--site", choices=list(SITES), help="跨源同名库必填")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_tables)

    p = sub.add_parser("columns", help="列举某表的字段清单")
    p.add_argument("database")
    p.add_argument("table", help="表名（含 schema 前缀，如 public.user）")
    p.add_argument("--site", choices=list(SITES))
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_columns)

    p = sub.add_parser("groups", help="列举 ops 逻辑分库组")
    p.add_argument("keyword", nargs="?", help="组名关键字")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_groups)

    p = sub.add_parser("query", help="执行只读 SQL")
    p.add_argument("sql", help="只读查询语句（SELECT/WITH/SHOW/DESCRIBE/EXPLAIN）")
    p.add_argument("--db", help="目标库名（与 --group 互斥）")
    p.add_argument("--group", help="ops 分库组名，对该组全部成员库执行（与 --db 互斥）")
    p.add_argument("--site", choices=list(SITES))
    p.add_argument("--json", action="store_true", help="输出原始 JSON")
    p.set_defaults(func=cmd_query)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except AuthError as e:
        print(f"[鉴权失败] {e}", file=sys.stderr)
        return 2
    except PermissionDenied as e:
        print(f"[权限不足] {e}", file=sys.stderr)
        return 3
    except RateLimited as e:
        print(f"[限流] {e}", file=sys.stderr)
        return 4
    except DbError as e:
        print(f"[查询未执行] {e}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
