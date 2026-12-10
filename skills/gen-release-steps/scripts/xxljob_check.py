#!/usr/bin/env python3
"""
xxljob_check.py — 从 PRE XXL-JOB 调度平台读取存量任务的 cron，自动补全 release_data.json。

代码 diff 只能提取 @JobHandler 注解与执行器 app-name；调度周期（cron）仅存在于
调度平台。本脚本用 ~/.zhaopin/credential（wiki 已有的账号密码）走 SSO 登录
xxljob-admin-pre.zhaopin.com，只读拉取任务列表并按 handler 匹配 jobCron。

流程：
    1. POST zpsso/login（username + base64(password) + path）→ SSO cookie
    2. GET zsg/nextJump.html?goto=<base64url(xxljob_url)> → CAS 中转，回跳目标站建 session
    3. GET /jobinfo → 解析执行器下拉框，按 app_name 反查 jobGroup
    4. POST /jobinfo/pageList → 拉任务，按 handler 匹配 jobCron
    5. 只填空 cron（不覆盖已有值），未命中输出信息性清单

安全边界：
    - 只发 GET /jobinfo 与 POST /jobinfo/pageList 只读接口，不修改任何平台数据
    - credential 不写入日志、不落任何缓存文件；进程结束即释放
    - SSO 会话 cookie 仅在内存中，进程退出即销毁

降级（任何失败均保留空 cron，不阻塞后续步骤）：
    - credential 缺失或格式错
    - SSO 登录被拒（账号密码错、二次验证）
    - app_name 在 PRE 执行器下拉框未找到
    - handler 在平台任务列表未匹配（新任务或名称不一致）

用法：
    python3 xxljob_check.py [--input release_data.json] [--output ...] [--host <xxljob-admin 地址>]
"""

import argparse
import base64
import http.cookiejar
import importlib.util
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_tp_spec = importlib.util.spec_from_file_location(
    "team_profile", _SCRIPT_DIR / "team_profile.py")
team_profile = importlib.util.module_from_spec(_tp_spec)
sys.modules.setdefault("team_profile", team_profile)
_tp_spec.loader.exec_module(team_profile)
PROFILE, PROFILE_WARNINGS = team_profile.load()
team_profile.warn_to_stderr(PROFILE_WARNINGS)

# 平台固定为 PRE（预上线）；下列地址与凭证路径来自 team_profile，
# 用于换团队，MUST NOT 用来换环境。
XXLJOB_PRE_HOST = PROFILE["xxljob"]["pre_host"]
ZPSSO_LOGIN_URL = PROFILE["xxljob"]["sso_login_url"]
ZSG_NEXT_JUMP_URL = PROFILE["xxljob"]["zsg_next_jump_url"]
DEFAULT_CREDENTIAL_PATH = Path(PROFILE["xxljob"]["credential_path"])
# 写入每个 job 的 checked_env，供模板在服务行渲染「已核对：PRE」（与 apollo_check.py 保持一致）
CHECK_ENV = "PRE"

# 执行器下拉框：<option value="259" ... project-name="java-a-jobhunt-hero" ...>求职侠服务</option>
OPTION_RE = re.compile(
    r'<option\s+value="(\d+)"[^>]*project-name="([^"]+)"[^>]*>([^<]+)</option>', re.IGNORECASE)


class SsoError(Exception):
    """SSO 登录失败（凭证缺失、格式错、服务端拒绝、CAS 中转异常）。"""


class FetchError(Exception):
    """网络异常或非预期状态码。"""


# ─────────────────────────────────────────────
# HTTP 会话（cookie jar 跨请求）
# ─────────────────────────────────────────────

class Session:
    """带 cookie jar 的 HTTP 会话，跟随重定向。测试可 monkey-patch 整个类。"""

    def __init__(self, timeout: int = 15):
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.timeout = timeout

    def request(self, method: str, url: str,
                data: Optional[bytes] = None,
                headers: Optional[Dict[str, str]] = None) -> Tuple[int, str, str]:
        """返回 (status, body, final_url)；HTTPError 也当成响应返回。"""
        req = urllib.request.Request(url, data=data, method=method,
                                     headers=headers or {})
        try:
            with self.opener.open(req, timeout=self.timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
                return resp.status, body, resp.geturl()
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
            return e.code, body, url


# ─────────────────────────────────────────────
# 凭证
# ─────────────────────────────────────────────

def load_credential(path: Path = DEFAULT_CREDENTIAL_PATH) -> Tuple[str, str]:
    """读取 ~/.zhaopin/credential，格式 username:password（与 wiki 凭证一致）。"""
    if not path.is_file():
        raise SsoError(
            f"未找到凭证文件 {path}；请创建该文件并写入 用户名:密码（与 wiki 凭证一致）")
    text = path.read_text(encoding="utf-8").strip()
    if ":" not in text:
        raise SsoError(f"{path} 格式错误，应为 用户名:密码")
    username, password = text.split(":", 1)
    if not username.strip() or not password.strip():
        raise SsoError(f"{path} 用户名或密码为空")
    return username.strip(), password.strip()


# ─────────────────────────────────────────────
# SSO 三步登录
# ─────────────────────────────────────────────

def _b64url_nopad(s: str) -> str:
    return base64.urlsafe_b64encode(s.encode("utf-8")).decode("ascii").rstrip("=")


def sso_login(session: Session, username: str, password: str,
              target_url: str) -> None:
    """SSO 三步：POST /login → GET /nextJump.html → 目标站建会话。

    成功后 session.jar 持有 xxljob-admin 的 cookie；失败抛 SsoError。
    密码 base64 编码后提交（与 zpsso 登录页 JS 的 i(password) 一致，非 RSA/AES 加密）。
    """
    pass_b64 = base64.b64encode(password.encode("utf-8")).decode("ascii")
    form = urllib.parse.urlencode({
        "username": username,
        "password": pass_b64,
        "path": target_url,
        "hideDing": "false",
        "loginthrid": "",
        "ct": "",
        "oidc_return": "",
    }).encode("utf-8")
    status, _body, final_url = session.request(
        "POST", ZPSSO_LOGIN_URL, data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    if status not in (200, 302):
        raise SsoError(f"SSO 登录失败：POST /login 返回 HTTP {status}")
    # 停留在登录页 → 凭证错误或需要二次验证；跳转到 zsg/目标站才是成功
    if "zpsso.zhaopin.com/login" in final_url:
        raise SsoError("SSO 登录失败：账号或密码错误，或该账号开启了短信二次验证")

    # CAS 中转：zsg → zpsso/cas → 回跳目标站建立 session
    goto = _b64url_nopad(target_url)
    status, _body, final_url = session.request(
        "GET", f"{ZSG_NEXT_JUMP_URL}?goto={goto}")
    if status != 200:
        raise SsoError(f"CAS 中转失败：GET /nextJump.html 返回 HTTP {status}")
    if not final_url.startswith(target_url.rstrip("/")):
        raise SsoError(
            f"目标站会话未建立：最终跳转 {final_url}，未回到 {target_url}")


# ─────────────────────────────────────────────
# 反查 jobGroup（app_name → group id）
# ─────────────────────────────────────────────

def resolve_job_groups(session: Session, base_url: str) -> Dict[str, Tuple[int, str]]:
    """GET /jobinfo 拉执行器下拉框，返回 {app_name: (job_group_id, executor_name)}。"""
    status, body, _ = session.request("GET", f"{base_url.rstrip('/')}/jobinfo")
    if status != 200:
        raise FetchError(f"GET /jobinfo 返回 HTTP {status}")
    result: Dict[str, Tuple[int, str]] = {}
    for m in OPTION_RE.finditer(body):
        gid, appname, executor_name = int(m.group(1)), m.group(2), m.group(3).strip()
        result.setdefault(appname, (gid, executor_name))
    return result


# ─────────────────────────────────────────────
# 拉任务列表
# ─────────────────────────────────────────────

def fetch_jobs(session: Session, base_url: str, job_group: int,
               page_size: int = 500) -> List[dict]:
    """POST /jobinfo/pageList 拉指定执行器的全部任务。"""
    form = urllib.parse.urlencode({
        "start": "0", "length": str(page_size),
        "jobGroup": str(job_group), "triggerStatus": "-1",
        "jobDesc": "", "executorHandler": "", "author": "",
    }).encode("utf-8")
    status, body, _ = session.request(
        "POST", f"{base_url.rstrip('/')}/jobinfo/pageList", data=form,
        headers={"Content-Type": "application/x-www-form-urlencoded"})
    if status != 200:
        raise FetchError(f"POST /jobinfo/pageList 返回 HTTP {status}")
    try:
        payload = json.loads(body)
    except ValueError as e:
        raise FetchError(f"/jobinfo/pageList 响应非 JSON：{e}")
    return payload.get("data") or []


# ─────────────────────────────────────────────
# 补 cron 逻辑
# ─────────────────────────────────────────────

def apply_cron(data: dict, groups: Dict[str, Tuple[int, str]],
               jobs_by_group: Dict[int, List[dict]]) -> List[dict]:
    """原地补 cron 与 executor_name；返回补全报告 [{app_name, handler, cron, status}]。

    status ∈ {"filled", "kept_existing", "handler_not_found", "group_not_found"}。
    只填空 cron（不覆盖已有值），未命中不改动数据。
    """
    report: List[dict] = []
    for step in data.get("steps", []):
        if step.get("type") != "xxljob":
            continue
        for job in step.get("jobs", []):
            app_name = job.get("app_name", "")
            handler = job.get("handler", "")
            existing = (job.get("cron") or "").strip()
            # 写入执行器中文名称（无论 cron 是否补全）
            group_info = groups.get(app_name)
            if group_info:
                job["executor_name"] = group_info[1]
            # 标记已核对环境，模板据此在服务行渲染「已核对：PRE」；
            # 未命中（handler_not_found / group_not_found）也标记，与 Apollo 一致：
            # 已发起核对但未命中 ≠ 未核对，避免误导上线负责人重复跑脚本
            job["checked_env"] = CHECK_ENV
            if existing:
                report.append({"app_name": app_name, "handler": handler,
                               "cron": existing, "status": "kept_existing"})
                continue
            if group_info is None:
                report.append({"app_name": app_name, "handler": handler,
                               "cron": "", "status": "group_not_found"})
                continue
            gid = group_info[0]
            matched = next((j for j in jobs_by_group.get(gid, [])
                            if j.get("executorHandler") == handler), None)
            cron = (matched.get("jobCron") or "").strip() if matched else ""
            if cron:
                job["cron"] = cron
                report.append({"app_name": app_name, "handler": handler,
                               "cron": cron, "status": "filled"})
            else:
                report.append({"app_name": app_name, "handler": handler,
                               "cron": "", "status": "handler_not_found"})
    return report


# ─────────────────────────────────────────────
# 核对结果元数据（写入 checks.xxljob，供 report.py 汇总）
# ─────────────────────────────────────────────

def credential_reason(message: str) -> str:
    """把凭证异常消息归为机器可读原因，供报告给出对应补救动作。"""
    return "no_credential" if "未找到凭证文件" in message else "bad_credential"


def build_check_result(report: List[dict], degraded: str = "",
                       warning: str = "") -> dict:
    """整理为 checks.xxljob；优先级：整体降级 > 未命中 > 成功。

    降级时也必须落盘：否则 report.py 无法区分「没跑这一步」与「跑了但失败」，
    前者无需处理，后者需要按原因补救。
    """
    stats = {
        "filled": sum(1 for r in report if r["status"] == "filled"),
        "kept_existing": sum(1 for r in report if r["status"] == "kept_existing"),
        "not_found": sum(1 for r in report
                         if r["status"] in ("handler_not_found", "group_not_found")),
    }
    reasons: List[str] = []
    if degraded:
        reasons.append(degraded)
    if any(r["status"] == "group_not_found" for r in report):
        reasons.append("executor_unregistered")
    if any(r["status"] == "handler_not_found" for r in report):
        reasons.append("handler_not_found")
    result = {"status": "skipped" if degraded else ("partial" if reasons else "ok"),
              "reasons": reasons, "stats": stats}
    if warning:
        result["warnings"] = [warning]
    return result


# ─────────────────────────────────────────────
# 收尾提示（仅控制台，不写入数据文件）
# ─────────────────────────────────────────────

STATUS_LABELS = {
    "filled": "[已补全] 以下任务从 PRE 平台读到 cron 并写入数据文件：",
    "kept_existing": "[已有值] 以下任务数据文件已有 cron，未覆盖：",
    "handler_not_found": ("[平台未命中] 以下任务在 PRE 平台按 handler 未匹配到"
                          "（新任务或名称不一致），cron 保留空，由 report.py 列出、上线负责人在 wiki 补充："),
    "group_not_found": ("[执行器未注册] 以下任务的 app_name 在 PRE 平台执行器下拉框未找到，"
                        "cron 保留空，由上线负责人在 wiki 补充："),
}
STATUS_ORDER = ("filled", "kept_existing", "handler_not_found", "group_not_found")


def build_report_groups(report: List[dict]) -> List[Tuple[str, List[str]]]:
    buckets: Dict[str, List[str]] = {}
    for r in report:
        line = f"{r['app_name']} | {r['handler']}"
        if r["cron"]:
            line += f"（cron: {r['cron']}）"
        buckets.setdefault(r["status"], []).append(line)
    return [(STATUS_LABELS[s], buckets[s]) for s in STATUS_ORDER if s in buckets]


def print_report(report: List[dict]) -> None:
    groups = build_report_groups(report)
    if not groups:
        return
    print("\n===== XXL-JOB 平台补全汇总（清单本身不落文件）=====")
    for title, lines in groups:
        print(title)
        for line in lines:
            print(f"  - {line}")


# ─────────────────────────────────────────────
# 入参校验
# ─────────────────────────────────────────────

def validate_args(args) -> List[str]:
    errors: List[str] = []
    if not Path(str(args.input)).is_file():
        errors.append(f"--input 文件不存在：{args.input}")
    if args.output is not None and not str(args.output).strip():
        errors.append("--output 不能为空")
    return errors


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="从 PRE XXL-JOB 调度平台读取存量任务 cron，自动补全 release_data.json")
    parser.add_argument("--input", default="release_data.json",
                        help="collect_diff.py 输出的 release_data.json（默认同名）")
    parser.add_argument("--output", default=None,
                        help="结果输出路径（缺省原地更新 --input）")
    parser.add_argument("--host", default=None,
                        help=f"自定义 xxljob-admin 地址（仅特殊场景使用，缺省 {XXLJOB_PRE_HOST}）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    errors = validate_args(args)
    if errors:
        for e in errors:
            print(f"Error: {e}", file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(str(args.input)).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"Error: 读取 {args.input} 失败：{e}", file=sys.stderr)
        return 2

    output = Path(str(args.output or args.input))

    def save_check(result: dict) -> None:
        """落盘核对元数据；只动 checks 段，业务数据（cron 等）不受影响。"""
        data.setdefault("checks", {})["xxljob"] = result
        output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")

    def degrade(reason: str, warning: str) -> int:
        print(f"Warning: {warning}", file=sys.stderr)
        save_check(build_check_result([], degraded=reason, warning=warning))
        return 0

    # 无 xxljob 步骤直接返回，不发起任何网络请求
    has_jobs = any(s.get("type") == "xxljob" and s.get("jobs")
                   for s in data.get("steps", []))
    if not has_jobs:
        save_check(build_check_result([]))
        print("===== 无定时任务步骤，跳过 XXL-JOB 平台核对 =====")
        return 0

    base = args.host or XXLJOB_PRE_HOST

    # 凭证读取失败：降级（显式传 DEFAULT_CREDENTIAL_PATH，便于测试 monkey-patch）
    try:
        username, password = load_credential(DEFAULT_CREDENTIAL_PATH)
    except SsoError as e:
        return degrade(credential_reason(str(e)),
                       f"{e}；本次跳过 XXL-JOB 平台补全，全部 cron 保留空")

    # 登录与拉数分开捕获：两者的补救动作不同（改凭证 vs 查网络）
    session = Session()
    try:
        sso_login(session, username, password, f"{base}/jobinfo")
    except Exception as e:  # SsoError / 网络异常
        return degrade("sso_failed",
                       f"{e}；本次跳过 XXL-JOB 平台补全，全部 cron 保留空")

    try:
        groups = resolve_job_groups(session, base)
        # 只拉数据中涉及的执行器任务，避免无谓请求
        needed = {groups[job["app_name"]][0]  # 取 job_group_id
                  for step in data.get("steps", [])
                  if step.get("type") == "xxljob"
                  for job in step.get("jobs", [])
                  if job.get("app_name") in groups}
        jobs_by_group = {gid: fetch_jobs(session, base, gid) for gid in needed}
    except (SsoError, FetchError) as e:
        return degrade("unreachable",
                       f"{e}；本次跳过 XXL-JOB 平台补全，全部 cron 保留空")
    except Exception as e:  # URLError / 解析异常兜底
        return degrade("unreachable",
                       f"平台补全异常（{e}）；本次跳过，全部 cron 保留空")

    report = apply_cron(data, groups, jobs_by_group)
    save_check(build_check_result(report))

    filled = sum(1 for r in report if r["status"] == "filled")
    print(f"===== XXL-JOB 平台核对完成（PRE）：已补全 {filled} 项 cron，"
          f"结果写入 {output} =====")
    print_report(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
