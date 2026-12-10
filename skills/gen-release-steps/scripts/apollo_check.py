#!/usr/bin/env python3
"""
apollo_check.py — 读取 PRE Apollo 平台已发布配置，为配置项补充当前值。

新增/修改等动作由代码差异判定（针对 PROD 环境），本脚本不改变任何 action，
仅通过 PRE config-service 只读接口（仅 GET /configs/{appId}/{cluster}/{namespace}，
返回已发布生效值）逐项读取：

- 命中声明 namespace → namespace_source=platform，记录 current_value；
- 声明 namespace 未命中、其他已拉取 namespace 命中 → 纠正 namespace 归属并记录当前值；
- 均未命中 → namespace_source=inferred，其余字段保持代码推断；
- 「清理候选」不查询、不修改。

命中项的 target_value（修改值）以平台真值为基线覆盖：仅当原值为空或等于代码
默认值（即 collect_diff 写入的自动基线）时才覆盖，AI/用户已定稿的值不动。

平台固定为 PRE（预上线），不向用户询问环境；401（启用访问密钥）时读取
~/.zhaopin/apollo_secret 按 signature = md5(timestamp + "\\n" + secret) 签名重试；
无密钥文件则降级。网络异常一律降级：保留代码推断结果并告警，不阻塞流程。
安全边界：只发 GET，无任何写操作。

用法：
    python3 apollo_check.py --input release_data.json \
        [--app-id <服务名>] [--cluster default] [--host <config-service 地址>] \
        [--output release_data.json]

    --host 仅作为特殊场景的逃生口（如需临时指向其他 config-service）；
    --output 缺省为原地更新 --input。
"""

import argparse
import hashlib
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.request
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

# 平台固定为 PRE（预上线），不提供 QA/PRO 选项；--host 仅作为特殊场景的逃生口。
# 下列地址与凭证路径来自 team_profile，用于换团队，MUST NOT 用来换环境。
PRE_HOST = PROFILE["apollo"]["pre_host"]
CHECK_ENV = "PRE"
DEFAULT_CLUSTER = PROFILE["apollo"]["default_cluster"]
DEFAULT_SECRET_PATH = Path(PROFILE["apollo"]["secret_path"])
# application 是 Apollo 默认 namespace，代码推断可能漏判归属，始终拉取用于纠正
ALWAYS_FETCH = ("application",)
# 参与平台读取的动作；清理候选原归属未知且不属本次上线新增，不查询
CHECK_ACTIONS = ("新增", "修改", "推测修改", "已存在")

Fetch = Callable[[str, Dict[str, str]], Tuple[int, str]]


class AuthRequired(Exception):
    """环境启用了访问密钥且无法签名（无密钥文件或签名后仍 401）。"""


class FetchError(Exception):
    """网络异常或非预期状态码。"""


# ─────────────────────────────────────────────
# 入参校验
# ─────────────────────────────────────────────

def validate_args(args) -> List[str]:
    errors: List[str] = []
    if not Path(str(args.input)).is_file():
        errors.append(f"--input 文件不存在：{args.input}")
    if args.cluster is not None and not str(args.cluster).strip():
        errors.append("--cluster 不能为空")
    if args.output is not None and not str(args.output).strip():
        errors.append("--output 不能为空")
    return errors


# ─────────────────────────────────────────────
# HTTP 与签名
# ─────────────────────────────────────────────

def http_get(url: str, headers: Dict[str, str]) -> Tuple[int, str]:
    """只读 GET；HTTP 错误码连同响应体一并返回，网络异常向上抛出。"""
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, body


def sign_headers(secret: str, timestamp_ms: Optional[str] = None) -> Dict[str, str]:
    """Apollo 访问密钥签名：signature = md5(timestamp + "\\n" + secret)。"""
    ts = timestamp_ms or str(int(time.time() * 1000))
    signature = hashlib.md5(f"{ts}\n{secret}".encode("utf-8")).hexdigest()
    return {"Timestamp": ts, "Authorization": signature}


def fetch_namespace_configs(url: str, fetch: Fetch,
                            secret_path: Path) -> Dict[str, str]:
    """拉取单个 namespace 的已发布配置；401 时按密钥签名重试一次。"""
    try:
        status, body = fetch(url, {})
        if status == 401:
            if not Path(secret_path).is_file():
                raise AuthRequired(
                    f"该环境启用了访问密钥，请创建 {secret_path}（仅存密钥原文）后重试")
            secret = Path(secret_path).read_text(encoding="utf-8").strip()
            status, body = fetch(url, sign_headers(secret))
        if status != 200:
            raise FetchError(f"HTTP {status}: {body[:200]}")
    except (AuthRequired, FetchError):
        raise
    except Exception as e:  # URLError / ConnectionError 等
        raise FetchError(str(e))
    data = json.loads(body)
    return data.get("configurations") or {}


# ─────────────────────────────────────────────
# 核对逻辑
# ─────────────────────────────────────────────

def _locate(item: dict, ns_map: Dict[str, Dict[str, str]]) -> Optional[str]:
    """返回 key 命中的 namespace；先查声明值，再遍历纠正归属。"""
    ns, key = item["namespace"], item["key"]
    if ns in ns_map and key in ns_map[ns]:
        return ns
    for other, configs in ns_map.items():
        if key in configs:
            return other
    return None


def _apply_check(item: dict, ns_map: Dict[str, Dict[str, str]], env: str) -> None:
    """只补当前值与归属信息；action 由代码判定（针对 PROD），绝不改写。"""
    found_ns = _locate(item, ns_map)
    item["checked_env"] = env
    if found_ns is None:
        item["namespace_source"] = "inferred"
        return
    if found_ns != item["namespace"]:
        item["namespace"] = found_ns
    item["namespace_source"] = "platform"
    current = ns_map[found_ns][item["key"]]
    item["current_value"] = current
    # 修改值以平台真值为基线；只覆盖自动基线（空值或等于代码默认值），
    # 已由 AI/用户定稿的值不动，保证重跑本脚本不会洗掉人工结果
    baseline = str(item.get("default_value") or "").strip()
    previous = str(item.get("target_value") or "").strip()
    if not previous or previous == baseline:
        item["target_value"] = current


def check_release_data(data: dict, env: str, app_id: Optional[str], cluster: str,
                       base: str, fetch: Fetch, secret_path: Path,
                       reasons: Optional[List[str]] = None) -> List[str]:
    """原地核对所有 config 步骤；返回告警列表，任何失败均降级不抛出。

    reasons 为可选出参：收集机器可读的降级原因（auth_required / http_error /
    unreachable / scope_limited），供 checks.apollo 写入后由 report.py 给出补救动作。
    """
    warnings: List[str] = []
    base = base.rstrip("/")
    out_of_scope: List[Tuple[str, int]] = []
    for step in data.get("steps", []):
        if step.get("type") != "config":
            continue
        for service in step.get("services", []):
            name = service.get("name", "")
            if app_id and name != app_id:
                # 静默跳过会让 checks.apollo 报 ok：total 统计全部配置项而 reasons 为空，
                # 报告于是说「核对成功」，而这些条目根本没发起过请求
                skipped = sum(1 for i in service.get("items", [])
                              if i.get("action") in CHECK_ACTIONS)
                if skipped:
                    out_of_scope.append((name, skipped))
                continue
            items = [i for i in service.get("items", [])
                     if i.get("action") in CHECK_ACTIONS]
            if not items:
                continue
            namespaces = sorted({i["namespace"] for i in items} | set(ALWAYS_FETCH))
            ns_map: Dict[str, Dict[str, str]] = {}
            auth_blocked = False
            for ns in namespaces:
                url = f"{base}/configs/{name}/{cluster}/{ns}"
                try:
                    ns_map[ns] = fetch_namespace_configs(url, fetch, secret_path)
                except AuthRequired as e:
                    warnings.append(f"[{name}] {e}；本次跳过平台核对")
                    if reasons is not None:
                        reasons.append("auth_required")
                    auth_blocked = True
                    break
                except FetchError as e:
                    warnings.append(f"[{name}] namespace={ns} 拉取失败（{e}），"
                                    f"相关项保留代码推断")
                    if reasons is not None:
                        reasons.append("http_error" if str(e).startswith("HTTP")
                                       else "unreachable")
            if auth_blocked:
                continue
            for item in items:
                if item["namespace"] not in ns_map and _locate(item, ns_map) is None:
                    continue  # 所属 namespace 拉取失败，无法判定，保留原样
                _apply_check(item, ns_map, env)
    if out_of_scope:
        detail = "、".join(f"{n}（{c} 项）" for n, c in out_of_scope)
        warnings.append(f"--app-id 限定只核对 {app_id}，以下服务的配置项本次未核对：{detail}")
        if reasons is not None:
            reasons.append("scope_limited")
    return warnings


def build_check_result(data: dict, warnings: List[str],
                       reasons: List[str]) -> dict:
    """整理为 checks.apollo；优先级：整体降级 > 部分命中 > 成功。

    降级时也必须落盘：否则 report.py 无法区分「没跑核对」与「跑了但失败」，
    两者的补救动作完全不同。只写元数据，不夹带任何待确认清单。
    """
    items = [item for step in data.get("steps", [])
             if step.get("type") == "config"
             for svc in step.get("services", [])
             for item in svc.get("items", [])]
    total = sum(1 for i in items if i.get("action") in CHECK_ACTIONS)
    matched = sum(1 for i in items if i.get("namespace_source") == "platform")
    uniq = list(dict.fromkeys(reasons))
    if not uniq:
        status = "ok"
    elif matched == 0 and total > 0:
        status = "skipped"
    else:
        status = "partial"
    result = {"status": status, "reasons": uniq,
              "stats": {"matched": matched, "total": total}}
    if warnings:
        result["warnings"] = list(warnings)
    return result


# ─────────────────────────────────────────────
# 收尾风险清单（仅控制台提示，不写入数据文件）
# ─────────────────────────────────────────────

def _one_line(value: str, limit: int = 40) -> str:
    """值压成单行并截断，供控制台清单展示。"""
    one = " ".join(str(value).split())
    return one if len(one) <= limit else one[:limit] + "…"


def build_followups(data: dict, env: str) -> List[Tuple[str, List[str]]]:
    """按平台读值结果生成风险分组 (标题, 逐项定位行)。
    只纳入已核对（有 checked_env）且 target_value 为自动基线的项；
    清理候选与未核对项不进清单（前者由 collect_diff 提示，后者无判定依据）。"""
    modify, with_value, without_value = [], [], []
    for step in data.get("steps", []):
        if step.get("type") != "config":
            continue
        for svc in step.get("services", []):
            for item in svc.get("items", []):
                if "checked_env" not in item or item.get("action") not in CHECK_ACTIONS:
                    continue
                ref = f"{svc.get('name', '')} | {item['namespace']}:{item['key']}"
                if item["action"] == "推测修改":
                    cur = (f"（{env} 当前值：{_one_line(item['current_value'])}）"
                           if item.get("current_value") else "")
                    modify.append(ref + cur)
                elif item.get("current_value"):
                    with_value.append(
                        f"{ref}（{env} 当前值：{_one_line(item['current_value'])}）")
                else:
                    without_value.append(ref)
    groups: List[Tuple[str, List[str]]] = []
    baseline_note = ("target_value 已按自动基线填入（平台命中取 " + env +
                     " 真值，否则取代码默认值）；保留基线不改写、不提问，"
                     "跨环境差异（域名、测试白名单/测试公司 ID 等 " + env +
                     " 与生产常不一致）由备注列标注、report.py 汇总，"
                     "由上线负责人在 wiki 定稿：")
    if modify:
        groups.append(("[推测修改] 以下项的代码引用在本次变更中被修改；" + baseline_note,
                       modify))
    if with_value:
        groups.append((f"[已存在-有当前值] 以下项 {env} 平台已存在并读到当前值；" + baseline_note,
                       with_value))
    if without_value:
        groups.append((f"[平台暂无] 以下项 {env} 平台尚未配置、属本次上线新增；" + baseline_note,
                       without_value))
    return groups


def print_followups(data: dict, env: str) -> None:
    groups = build_followups(data, env)
    if not groups:
        return
    print("\n===== AI 补充提示（target_value 已填自动基线并保留，跨环境差异由备注列与 report.py 汇总；清单本身不落文件）=====")
    for title, lines in groups:
        print(title)
        for line in lines:
            print(f"  - {line}")


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="用 PRE Apollo 平台真值核对配置提取结果")
    parser.add_argument("--input", default="release_data.json",
                        help="collect_diff.py 输出的 release_data.json（默认同名）")
    parser.add_argument("--app-id", dest="app_id", default=None,
                        help="仅核对该服务（Apollo app.id）；缺省核对全部服务")
    parser.add_argument("--cluster", default=DEFAULT_CLUSTER,
                        help=f"集群名（默认 {DEFAULT_CLUSTER}）")
    parser.add_argument("--host", default=None,
                        help=f"自定义 config-service 地址（仅特殊场景使用，缺省 {PRE_HOST}）")
    parser.add_argument("--output", default=None,
                        help="结果输出路径（缺省原地更新 --input）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    errors = validate_args(args)
    if errors:
        for e in errors:
            print(f"Error: {e}", file=sys.stderr)
        return 2
    base = args.host or PRE_HOST
    secret_path = DEFAULT_SECRET_PATH
    try:
        data = json.loads(Path(str(args.input)).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"Error: 读取 {args.input} 失败：{e}", file=sys.stderr)
        return 2

    reasons: List[str] = []
    warnings = check_release_data(
        data, env=CHECK_ENV, app_id=args.app_id, cluster=args.cluster,
        base=base, fetch=http_get, secret_path=secret_path, reasons=reasons)
    for w in warnings:
        print(f"Warning: {w}", file=sys.stderr)
    data.setdefault("checks", {})["apollo"] = build_check_result(data, warnings, reasons)

    output = Path(str(args.output or args.input))
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")

    checked = sum(1 for step in data.get("steps", [])
                  if step.get("type") == "config"
                  for svc in step.get("services", [])
                  for item in svc.get("items", []) if "checked_env" in item)
    print(f"===== 平台核对完成（{CHECK_ENV}）：已核对 {checked} 项，"
          f"结果写入 {output} =====")
    print_followups(data, CHECK_ENV)
    return 0


if __name__ == "__main__":
    sys.exit(main())
