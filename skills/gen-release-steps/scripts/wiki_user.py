#!/usr/bin/env python3
"""
wiki_user.py — 把中文姓名解析为 Confluence @人 所需的 userkey。

wiki 文档里的人员必须是 @提及（`<ac:link><ri:user ri:userkey="…" /></ac:link>`），
纯文本姓名既没有头像也不会触发通知。userkey 无法从姓名推出——拼音规则不可靠
（如张钗对应 zhangchai.example、张晓龙却是带重名后缀的 zhangxiaolong2.example；
此处账号均为示例占位，真实账号以 wiki 查询为准），必须查 wiki：

1. `GET /rest/prototype/1/search/user?query=<姓名>`（Accept: application/json）
   → 候选账号，`result[].title` 是显示名、`result[].wikiLink` 形如 `[~zhangchai.example]`
2. `GET /rest/api/user?username=<username>` → `userKey`

同名消歧：姓名精确命中多个账号时（如「张萌」有 zhangmeng.example 与 zhang.meng.example，示例占位账号），
用 `GET /rest/api/content/search?cql=creator="<username>"&limit=1` 判断哪个是活跃
账号——从未在 wiki 建过内容的是空账号。若多候选都有内容或都无内容，无法定夺，
返回歧义交由调用方告警、由人工确认后显式指定，绝不猜测。

凭证与 publish.py 同源：`~/.zhaopin/credential`（内容为 `用户名:密码`）。凭证缺失、
网络异常、姓名搜不到一律降级：返回空 userkey + 告警，不阻塞文档生成。
"""

import base64
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_tp_spec = importlib.util.spec_from_file_location(
    "team_profile", _SCRIPT_DIR / "team_profile.py")
team_profile = importlib.util.module_from_spec(_tp_spec)
sys.modules.setdefault("team_profile", team_profile)
_tp_spec.loader.exec_module(team_profile)
PROFILE, PROFILE_WARNINGS = team_profile.load()
team_profile.warn_to_stderr(PROFILE_WARNINGS)

# wiki 站点与凭证位置由 team_profile 提供，其他团队改配置即可，不必改源码
WIKI_BASE = PROFILE["wiki"]["base_url"]
CREDENTIAL_PATH = Path(PROFILE["wiki"]["credential_path"])
HTTP_TIMEOUT = 60
WIKI_LINK_RE = re.compile(r"\[~([^\]]+)\]")
# 并行解析姓名 → userkey 时的最大线程数：上线文档人员一般 <10，8 已足够，
# 也避免对 wiki 造成突发压力
MAX_PARALLELISM = 8

# fetcher(url, headers) -> 响应体文本；测试以替身注入，不触达真实 wiki
Fetcher = Callable[[str, Dict[str, str]], str]


class WikiUserError(Exception):
    """wiki 接口不可达、凭证缺失或返回非法内容。"""


def read_credential(path: Path = CREDENTIAL_PATH) -> Optional[str]:
    """读取 wiki 凭证并拼成 Basic Auth 头值；文件缺失或为空返回 None。"""
    try:
        raw = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw or ":" not in raw:
        return None
    token = base64.b64encode(raw.encode("utf-8")).decode("ascii")
    return f"Basic {token}"


def urlopen_text(url: str, headers: Dict[str, str],
                 timeout: int = HTTP_TIMEOUT) -> str:
    """GET 取响应体文本；网络与 HTTP 错误统一包成 WikiUserError。"""
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        raise WikiUserError(f"wiki 返回 HTTP {e.code}：{url}")
    except (urllib.error.URLError, OSError) as e:
        raise WikiUserError(f"wiki 不可达：{getattr(e, 'reason', e)}")


def parse_json(payload: str, url: str) -> dict:
    try:
        data = json.loads(payload)
    except ValueError as e:
        raise WikiUserError(f"wiki 返回内容不是合法 JSON（{url}）：{e}")
    if not isinstance(data, dict):
        raise WikiUserError(f"wiki 返回结构异常（{url}）：期望对象")
    return data


def search_usernames(name: str, auth: str, fetcher: Fetcher) -> List[str]:
    """按姓名搜 wiki 账号，只保留显示名与姓名**完全一致**的候选 username。

    prototype 搜索是模糊匹配（搜「张晓龙」会带回「张钗」），必须精确过滤，
    否则会把同名前缀的同事错填进上线文档。
    """
    query = urllib.parse.quote(name)
    url = f"{WIKI_BASE}/rest/prototype/1/search/user?query={query}"
    data = parse_json(fetcher(url, {"Accept": "application/json",
                                    "Authorization": auth}), url)
    usernames: List[str] = []
    for item in data.get("result") or []:
        if not isinstance(item, dict):
            continue
        if str(item.get("title") or "").strip() != name:
            continue
        match = WIKI_LINK_RE.search(str(item.get("wikiLink") or ""))
        username = (match.group(1).strip() if match
                    else str(item.get("username") or "").strip())
        if username and username not in usernames:
            usernames.append(username)
    return usernames


def get_userkey(username: str, auth: str, fetcher: Fetcher) -> Optional[str]:
    """username → userKey；账号不存在时返回 None。"""
    url = (f"{WIKI_BASE}/rest/api/user?username="
           f"{urllib.parse.quote(username)}")
    data = parse_json(fetcher(url, {"Accept": "application/json",
                                    "Authorization": auth}), url)
    key = str(data.get("userKey") or "").strip()
    return key or None


def has_content(username: str, auth: str, fetcher: Fetcher) -> bool:
    """该账号在 wiki 是否建过内容，用于同名时区分活跃账号与空账号。"""
    cql = urllib.parse.quote(f'creator="{username}"')
    url = f"{WIKI_BASE}/rest/api/content/search?cql={cql}&limit=1"
    data = parse_json(fetcher(url, {"Accept": "application/json",
                                    "Authorization": auth}), url)
    return bool(data.get("results"))


def pick_username(name: str, candidates: List[str], auth: str,
                  fetcher: Fetcher) -> Tuple[Optional[str], Optional[str]]:
    """从候选里定夺 username，返回 (username 或 None, 说明或 None)。

    唯一候选直接采用；多候选只在「恰好一个账号有 wiki 内容」时采用它，其余情况
    判定为歧义并说明原因，由调用方交人工确认。
    """
    if len(candidates) == 1:
        return candidates[0], None
    active = [u for u in candidates if has_content(u, auth, fetcher)]
    if len(active) == 1:
        others = "、".join(u for u in candidates if u != active[0])
        return active[0], (f"「{name}」在 wiki 有 {len(candidates)} 个同名账号"
                           f"（{others} 从未建过内容），取有内容的 {active[0]}")
    detail = "、".join(f"{u}（{'有' if u in active else '无'} wiki 内容）"
                       for u in candidates)
    return None, (f"「{name}」在 wiki 有 {len(candidates)} 个同名账号且无法判定："
                  f"{detail}；请用 --usernames 显式指定后重跑")


def resolve_userkey(name: str, auth: Optional[str] = None,
                    fetcher: Fetcher = urlopen_text,
                    overrides: Optional[Dict[str, str]] = None,
                    ) -> Tuple[Optional[str], Optional[str], List[str]]:
    """姓名 → (userkey, username, 告警)。

    overrides（--usernames）命中时跳过搜索直接查 userKey；任何环节失败都只记告警
    并返回空 userkey，调用方据此把该人降级为纯文本姓名。
    """
    warnings: List[str] = []
    if not name:
        return None, None, warnings
    if auth is None:
        auth = read_credential()
    if not auth:
        warnings.append(f"未读到 wiki 凭证（{CREDENTIAL_PATH}），"
                        f"「{name}」无法解析为 @人，将写为纯文本姓名")
        return None, None, warnings

    username = (overrides or {}).get(name)
    try:
        if username:
            warnings.append(f"「{name}」按指定账号 {username} 解析")
        else:
            candidates = search_usernames(name, auth, fetcher)
            if not candidates:
                warnings.append(f"wiki 未搜到显示名为「{name}」的账号，"
                                f"将写为纯文本姓名；可核实姓名或用 --usernames 指定")
                return None, None, warnings
            username, note = pick_username(name, candidates, auth, fetcher)
            if note:
                warnings.append(note)
            if not username:
                return None, None, warnings
        userkey = get_userkey(username, auth, fetcher)
    except WikiUserError as e:
        warnings.append(f"「{name}」解析 @人 失败，将写为纯文本姓名：{e}")
        return None, None, warnings
    if not userkey:
        warnings.append(f"wiki 账号 {username} 未返回 userKey，"
                        f"「{name}」将写为纯文本姓名")
        return None, username, warnings
    return userkey, username, warnings


def resolve_users(names: List[str], auth: Optional[str] = None,
                  fetcher: Fetcher = urlopen_text,
                  overrides: Optional[Dict[str, str]] = None,
                  ) -> Tuple[Dict[str, Optional[Dict[str, str]]], List[str]]:
    """批量解析：{姓名: {"userkey":…, "username":…} 或 None}，附全部告警。

    凭证只读一次、同名只查一次；多人时用 ThreadPoolExecutor 并行发起 wiki
    请求，避免串行等待（每人 2-3 次 HTTPS，5 人串行动辄 10s+）。并发上限
    MAX_PARALLELISM，防止对 wiki 造成突发压力。按提交顺序收集结果与告警，
    保证与原串行实现同样的稳定性。解析失败的姓名映射为 None，调用方据此
    把该人降级为纯文本姓名。
    """
    if auth is None:
        auth = read_credential()
    unique_names = list(dict.fromkeys(n for n in names if n))
    cache: Dict[str, Optional[Dict[str, str]]] = {}
    warnings: List[str] = []
    if not unique_names:
        return cache, warnings
    # auth 为空时传 ""（而非 None），避开 resolve_userkey 重复读凭证文件
    effective_auth = auth or ""

    def _resolve(name: str):
        return resolve_userkey(name, auth=effective_auth, fetcher=fetcher,
                               overrides=overrides)

    def _collect(name: str, result) -> None:
        userkey, username, warns = result
        cache[name] = ({"userkey": userkey, "username": username or ""}
                       if userkey else None)
        warnings.extend(warns)

    if len(unique_names) == 1:
        # 单个姓名无需入池，避免 ThreadPoolExecutor 创建/销毁开销
        _collect(unique_names[0], _resolve(unique_names[0]))
        return cache, warnings

    # resolve_userkey 内部已 try/except WikiUserError 并降级为告警，
    # future.result() 不会重抛异常
    with ThreadPoolExecutor(max_workers=min(len(unique_names),
                                             MAX_PARALLELISM)) as executor:
        futures = [(name, executor.submit(_resolve, name))
                   for name in unique_names]
        # 按提交顺序收集，保证告警顺序与原串行实现一致
        for name, future in futures:
            _collect(name, future.result())
    return cache, warnings
