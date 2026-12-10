#!/usr/bin/env python3
"""
publish.py — 将渲染好的上线步骤页面（page_body.xml）发布到 Confluence（wiki.zhaopin.com）。

在指定父页面下按标题预检同名子页面：
- 不存在        → POST /rest/api/content 创建，输出新页面完整 URL；
- 存在且无 --update → 输出已有页面 URL 并跳过（非错误）；
- 存在且有 --update → PUT /rest/api/content/:id 更新（版本号 +1）。

用法（在工程根目录下执行，需先运行 render.py 产出 page_body.xml）：
    uv run --with requests python3 <skill_dir>/scripts/publish.py --parent-id <pageId>
    uv run --with requests python3 <skill_dir>/scripts/publish.py --parent-id <pageId> --update
    uv run --with requests python3 <skill_dir>/scripts/publish.py --parent-id <pageId> --title "自定义标题"

标题缺省自动取「当前日期 + 需求标题」（release_data.json 的 requirement.content），
如「2026-09-04 求职方向探索推荐」；--title 可显式覆盖。

凭证：~/.zhaopin/credential，内容为 wiki 用户名:密码（Basic Auth）。
入参校验与凭证预检在任何远端请求之前执行，校验失败一次性列出全部问题。

发布结果（新建 / 更新 / 同名跳过 / 失败）写入 release_data.json 的 checks.publish，
供 report.py 汇总；写入失败只告警，不改变发布本身的成败判定。
本脚本是可选步骤：不需要发 wiki 时不必运行，render.py + preview.py 的本地预览即为终点。
"""

import argparse
import importlib.util
import json
import sys
from datetime import date
from pathlib import Path

try:
    import requests
except ImportError:
    requests = None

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
CREDENTIAL_FILE = Path(PROFILE["wiki"]["credential_path"])
DEFAULT_INPUT = "page_body.xml"
DEFAULT_DATA = "release_data.json"
CHILD_PAGE_LIMIT = 500
HTTP_ERRORS = (requests.RequestException,) if requests is not None else (OSError,)


class PublishError(Exception):
    """发布流程中可预期的失败，携带面向用户的错误信息。"""


def build_page_title(data, now=None):
    """
    wiki 页面标题 = 当前日期 + 需求标题，如「2026-09-04 求职方向探索推荐」。

    需求标题取 requirement.content（Step 3.6 从 Teambition 写入）；缺失时回退
    data.title（如「master 上线步骤」）；两者皆无返回空串（视为不可推导）。

    @param data release_data.json 解析后的 dict
    @param now 日期（默认今天），测试可注入
    @return 标题字符串；无可用需求标题/回退标题时为空串
    """
    now = now or date.today()
    req = data.get("requirement")
    base = (req.get("content") or "").strip() if isinstance(req, dict) else ""
    if not base:
        base = (data.get("title") or "").strip()
    if not base:
        return ""
    return f"{now:%Y-%m-%d} {base}"


def derive_title(data_path, now=None):
    """
    从 release_data.json 推导页面标题（build_page_title）；文件缺失/损坏/非对象返回空串。

    @param data_path 数据文件路径
    @param now 日期（默认今天），测试可注入
    @return 标题字符串或空串
    """
    try:
        data = json.loads(Path(data_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    return build_page_title(data, now=now)


def validate_args(parent_id, title, input_file):
    """
    校验全部入参，返回错误信息列表（空列表表示全部合法）。

    @param parent_id 父页面 ID 原始字符串，可为 None
    @param title 页面标题原始字符串，可为 None
    @param input_file 待发布文件路径（有缺省值，不为 None）
    @return 错误信息列表，全部合法时为空列表
    """
    errors = []
    if parent_id is None:
        errors.append("--parent-id 为必填参数（父页面 ID，正整数）；"
                      "只需本地预览时不必运行本脚本，render.py + preview.py 即可")
    elif not (parent_id.isdigit() and int(parent_id) > 0):
        errors.append(f"--parent-id 必须为正整数，当前值：{parent_id!r}")
    if title is None:
        errors.append("--title 为必填参数（页面标题，非空）")
    elif not title.strip():
        errors.append("--title 不能为空（缺省自动取「当前日期 + 需求标题」；推导失败请检查 "
                      "release_data.json 的 requirement.content / title，或显式传 --title）")
    if not Path(input_file).is_file():
        errors.append(f"--input 文件不存在：{input_file}（请先运行 render.py 生成）")
    return errors


def load_credential(credential_file):
    """
    读取 wiki 凭证（格式 username:password），返回 (username, password)；
    缺失或格式错误时输出创建指引并返回 None。

    @param credential_file 凭证文件路径
    @return (username, password)；不可用时返回 None
    """
    if not credential_file.is_file():
        print(
            f"Error: 凭证文件 ~/.zhaopin/credential 不存在，请创建该文件并写入 wiki 用户名:密码，例如：\n"
            f"  mkdir -p ~/.zhaopin && echo 'your_username:your_password' > ~/.zhaopin/credential",
            file=sys.stderr,
        )
        return None
    cred = credential_file.read_text(encoding="utf-8").strip()
    if ":" not in cred:
        print("Error: ~/.zhaopin/credential 格式错误，内容应为 username:password", file=sys.stderr)
        return None
    username, password = cred.split(":", 1)
    return username, password


def _network_error(action, exc):
    """把网络层异常翻译为带指引的 PublishError。"""
    return PublishError(
        f"{action}时发生网络错误：{exc}。请确认已连接公司内网/VPN，且 wiki.zhaopin.com 可访问后重试"
    )


def _raise_for_status(resp, action):
    """
    统一处理 HTTP 状态码：401/403/404 等给出明确指引。

    @param resp HTTP 响应
    @param action 动作描述，用于拼装错误信息
    @throws PublishError 状态码表示失败时
    """
    if resp.status_code == 401:
        raise PublishError(
            f"{action}失败：认证失败（401），请检查 ~/.zhaopin/credential 中的 wiki 用户名:密码是否正确、是否过期"
        )
    if resp.status_code == 403:
        raise PublishError(
            f"{action}失败：权限不足（403），请确认该账号对父页面所在空间有读取/编辑权限"
        )
    if resp.status_code == 404:
        raise PublishError(f"{action}失败：资源不存在（404），请检查 --parent-id 是否正确")
    if resp.status_code >= 400:
        raise PublishError(f"{action}失败，HTTP {resp.status_code}: {resp.text[:300]}")


def _links_url(data, base_default):
    """从响应数据的 _links.webui 拼接完整页面 URL。"""
    links = data.get("_links") or {}
    base = links.get("base") or base_default
    webui = links.get("webui") or f"/pages/viewpage.action?pageId={data.get('id')}"
    return f"{base}{webui}"


def get_space_key(session, base, parent_id):
    """
    获取父页面所在空间 key。

    @param session HTTP 会话
    @param base wiki 基础 URL
    @param parent_id 父页面 ID
    @return 空间 key
    @throws PublishError 父页面不存在、认证/权限失败或网络错误时
    """
    url = f"{base}/rest/api/content/{parent_id}?expand=space"
    try:
        resp = session.get(url)
    except HTTP_ERRORS as exc:
        raise _network_error("获取父页面信息", exc)
    if resp.status_code == 404:
        raise PublishError(f"父页面不存在：pageId={parent_id}，请检查 --parent-id")
    _raise_for_status(resp, "获取父页面信息")
    return resp.json()["space"]["key"]


def find_child_page(session, base, parent_id, title):
    """
    分页查询父页面下同标题子页面。

    @param session HTTP 会话
    @param base wiki 基础 URL
    @param parent_id 父页面 ID
    @param title 目标页面标题
    @return 命中的子页面 dict（含 id 与 _links），不存在时返回 None
    @throws PublishError 父页面不存在、认证/权限失败或网络错误时
    """
    start = 0
    while True:
        url = f"{base}/rest/api/content/{parent_id}/child/page?limit={CHILD_PAGE_LIMIT}&start={start}"
        try:
            resp = session.get(url)
        except HTTP_ERRORS as exc:
            raise _network_error("获取子页面列表", exc)
        if resp.status_code == 404:
            raise PublishError(f"父页面不存在：pageId={parent_id}，请检查 --parent-id")
        _raise_for_status(resp, "获取子页面列表")
        data = resp.json()
        for result in data.get("results", []):
            if result.get("title") == title:
                return result
        size = data.get("size", 0)
        start += size
        if size == 0 or start >= data.get("totalSize", start):
            break
    return None


def create_page(session, base, space_key, parent_id, title, body):
    """
    在父页面下创建新页面。

    @param session HTTP 会话
    @param base wiki 基础 URL
    @param space_key 空间 key
    @param parent_id 父页面 ID
    @param title 页面标题
    @param body Confluence Storage Format 页面正文
    @return 新页面完整 URL
    @throws PublishError 创建失败时
    """
    payload = {
        "type": "page",
        "title": title,
        "space": {"key": space_key},
        "ancestors": [{"id": int(parent_id)}],
        "body": {"storage": {"value": body, "representation": "storage"}},
    }
    try:
        resp = session.post(f"{base}/rest/api/content", json=payload)
    except HTTP_ERRORS as exc:
        raise _network_error("创建页面", exc)
    _raise_for_status(resp, "创建页面")
    return _links_url(resp.json(), base)


def update_page(session, base, page_id, title, body):
    """
    更新已有页面内容，提交版本号为当前版本 +1。

    @param session HTTP 会话
    @param base wiki 基础 URL
    @param page_id 待更新页面 ID
    @param title 页面标题
    @param body Confluence Storage Format 页面正文
    @return 更新后页面完整 URL
    @throws PublishError 更新失败时
    """
    get_url = f"{base}/rest/api/content/{page_id}?expand=version"
    try:
        get_resp = session.get(get_url)
    except HTTP_ERRORS as exc:
        raise _network_error("获取页面版本", exc)
    _raise_for_status(get_resp, "获取页面版本")
    version = get_resp.json()["version"]["number"] + 1

    payload = {
        "id": page_id,
        "type": "page",
        "title": title,
        "version": {"number": version},
        "body": {"storage": {"value": body, "representation": "storage"}},
    }
    try:
        resp = session.put(f"{base}/rest/api/content/{page_id}", json=payload)
    except HTTP_ERRORS as exc:
        raise _network_error("更新页面", exc)
    _raise_for_status(resp, "更新页面")
    return _links_url(resp.json(), base)


def resolve_data_path(args):
    """
    checks.publish 的落盘位置：--data 优先，否则取 --input 同目录的 release_data.json。

    @param args 命令行参数（data 属性可缺失，兼容旧调用方）
    @return 数据文件路径（不保证存在）
    """
    explicit = getattr(args, "data", None)
    if explicit:
        return Path(explicit)
    return Path(args.input).parent / DEFAULT_DATA


def build_check_result(status, url="", reasons=(), warnings=()):
    """
    整理为 checks.publish。发布结果只有本脚本知道，不落盘的话 report.py
    只能按「未提供父页面 ID」兜底，发布真失败时会给出错的补救动作。

    @param status created / updated / skipped_exists / skipped
    @param url 页面完整 URL（无则不写该键）
    @param reasons 机器可读原因枚举
    @param warnings 人类可读告警原文
    @return checks.publish 的内容
    """
    result = {"status": status, "reasons": list(reasons)}
    if warnings:
        result["warnings"] = list(warnings)
    if url:
        result["url"] = url
    return result


def save_check(data_path, result):
    """
    将发布结果写入数据文件的 checks.publish；任何异常只告警，不抛出。

    页面已发布成功时，数据文件写不进去不该让整条命令判失败；但必须告警，
    否则报告会把已发布的页面说成未发布。

    @param data_path release_data.json 路径
    @param result build_check_result 的返回值
    """
    if not data_path.is_file():
        print(f"Warning: 未找到 {data_path}，发布结果未记录（report.py 会当作未发布）",
              file=sys.stderr)
        return
    try:
        data = json.loads(data_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"Warning: {data_path} 读取失败（{exc}），发布结果未记录", file=sys.stderr)
        return
    if not isinstance(data, dict):
        print(f"Warning: {data_path} 顶层不是 JSON 对象，发布结果未记录", file=sys.stderr)
        return
    checks = data.get("checks")
    if not isinstance(checks, dict):
        checks = {}
        data["checks"] = checks
    checks["publish"] = result
    try:
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
    except OSError as exc:
        print(f"Warning: {data_path} 写入失败（{exc}），发布结果未记录", file=sys.stderr)


def run(args, session, base=WIKI_BASE):
    """
    执行发布：同名预检 → 跳过 / 更新 / 新建，并将结果写入 checks.publish。
    入参校验与凭证预检已在 main 中完成。

    @param args 已通过校验的参数（parent_id / title / input / update / data）
    @param session 已配置 Basic Auth 的 HTTP 会话
    @param base wiki 基础 URL
    @return 进程退出码：0 成功（含同名跳过），1 失败
    """
    data_path = resolve_data_path(args)
    try:
        existing = find_child_page(session, base, args.parent_id, args.title)
        if existing is not None and not args.update:
            url = _links_url(existing, base)
            print(f"[SKIP] 同名页面「{args.title}」已存在（pageId={existing.get('id')}），跳过发布；"
                  f"如需更新请加 --update")
            print(url)
            save_check(data_path, build_check_result("skipped_exists", url=url,
                                                     reasons=["page_exists"]))
            return 0
        body = Path(args.input).read_text(encoding="utf-8")
        if existing is not None:
            url = update_page(session, base, existing["id"], args.title, body)
            print(f"[UPDATED] {args.title}")
            status = "updated"
        else:
            space_key = get_space_key(session, base, args.parent_id)
            url = create_page(session, base, space_key, args.parent_id, args.title, body)
            print(f"[OK] 已创建页面「{args.title}」")
            status = "created"
        print(url)
        save_check(data_path, build_check_result(status, url=url))
        return 0
    except PublishError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        save_check(data_path, build_check_result("skipped", reasons=["publish_failed"],
                                                 warnings=[str(exc)]))
        return 1


def main(argv=None):
    """
    命令行入口：解析参数 → 入参校验（一次性报全）→ 凭证预检 → 发布。

    @param argv 命令行参数（测试用），None 时取 sys.argv
    @return 进程退出码
    """
    parser = argparse.ArgumentParser(description="发布上线步骤页面到 Confluence wiki（wiki.zhaopin.com）")
    parser.add_argument("--parent-id", help="父页面 ID（必填，正整数）")
    parser.add_argument("--title",
                        help="页面标题（缺省自动取「当前日期 + 需求标题」，如 2026-09-04 求职方向探索推荐）")
    parser.add_argument("--input", default=DEFAULT_INPUT,
                        help=f"待发布的 Confluence XHTML 文件（缺省 {DEFAULT_INPUT}）")
    parser.add_argument("--update", action="store_true", help="同名页面已存在时更新而非跳过")
    parser.add_argument("--data",
                        help=f"记录发布结果的数据文件（缺省：--input 同目录的 {DEFAULT_DATA}）")
    args = parser.parse_args(argv)

    # --title 缺省时自动取「当前日期 + 需求标题」；推导不出则留空，交由 validate_args 与其它错误一次性报全
    if args.title is None:
        args.title = derive_title(resolve_data_path(args))

    errors = validate_args(args.parent_id, args.title, args.input)
    if errors:
        print("参数校验失败：", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    credential = load_credential(CREDENTIAL_FILE)
    if credential is None:
        return 1

    if requests is None:
        print("Error: 缺少 requests 依赖，请改用：uv run --with requests python3 publish.py ...",
              file=sys.stderr)
        return 1

    username, password = credential
    session = requests.Session()
    session.auth = (username, password)
    session.headers.update({"Content-Type": "application/json"})
    return run(args, session)


if __name__ == "__main__":
    sys.exit(main())
