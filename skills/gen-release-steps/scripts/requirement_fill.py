#!/usr/bin/env python3
"""
requirement_fill.py — 用 Teambition 任务信息补「一、需求说明」表。

TB 数据由 AI 通过 Teambition MCP 读取后以参数传入（本脚本不访问 TB API，也没有
可用 token）；姓名解析走本机 `dws contact user get`（钉钉通讯录）——TB 的
executorId 就是钉钉 orgUserId，可直接解析。

wiki 里的人员必须是 @提及而不是纯文本，所以姓名还要再换成 Confluence userKey
（由 wiki_user.py 查 wiki，拼音规则不可靠不能猜）；解析不到时降级为纯文本姓名。

字段映射（团队约定，固定）：

- 需求文档 `doc_url`       = 统一配置 `urls.teambition_task_prefix` + `<task-id>`
- 上线内容 `content`       = TB 任务标题（同时用作需求文档链接的显示文字）
- 产品     `product_owner` = TB 任务执行者（executorId → 姓名）
- 研发     `developers`    = TB 子任务执行人（executorId → 姓名，去重保序）
- 测试     `testers`       = TB「测试 owner」人员字段（lookup 自带姓名，无需解析）

人员字段统一写成 {"name", "userkey", "username"} 对象；「二、上线通知」的产品经理
与测试行直接复用同一份数据，无需二次填写。

价值 / 上线日期 / 研发负责人 在 TB 侧无稳定来源（上线日期尤其不能取 TB 截止时间，
那是需求截止日），本脚本不填，由 AI/用户在 `requirement` 段手工补充。

写入遵循「只填空缺」：`requirement` 中已有非空值的字段不覆盖；已有人员（对象或
旧版产物的纯姓名字符串）缺 userkey 时补上 userkey（把纯文本升级为 @提及），
姓名不同或已有 userkey 的一律不动，重跑安全。dws / wiki 不可用、未登录、ID 或姓名
解析不到一律降级：告警后对应字段留空或退为纯文本，不阻塞流程。

用法：
    python3 requirement_fill.py --input release_data.json --task-id <TB任务ID> \\
        [--content <任务标题>] [--executor-id <执行者ID>] \\
        [--developer-ids <ID,ID,...>] [--tester-names <姓名,姓名>] \\
        [--usernames <姓名=wiki账号名,...>] [--no-wiki] \\
        [--names <id到姓名映射.json>] [--output <路径>]

    --names 提供时跳过 dws 调用（离线/测试用）；--usernames 用于同名账号歧义时人工
    指定；--no-wiki 跳过 wiki 查询、人员一律写为纯文本；--output 缺省原地更新 --input。
"""

import argparse
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location(
    "wiki_user", _SCRIPT_DIR / "wiki_user.py")
wiki_user = importlib.util.module_from_spec(_spec)
sys.modules.setdefault("wiki_user", wiki_user)
_spec.loader.exec_module(wiki_user)

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

TASK_URL_PREFIX = cfg("urls.teambition_task_prefix")
TASK_ID_RE = re.compile(r"^[0-9a-fA-F]{24}$")
DWS_TIMEOUT = 180

# 字符串、单个人员、人员列表三类字段的「空缺」判定不同，分开处理
STRING_FIELDS = ("doc_url", "content", "task_id")
PERSON_FIELDS = ("product_owner",)
LIST_FIELDS = ("developers", "testers")
# 本脚本不填、始终提示由人工补充的字段
MANUAL_FIELDS = ("value", "release_date", "dev_owner")
MANUAL_LABELS = {"value": "价值", "release_date": "上线日期", "dev_owner": "研发负责人"}
FIELD_LABELS = {
    "doc_url": "需求文档", "content": "上线内容", "product_owner": "产品",
    "developers": "研发", "testers": "测试",
}
PERSON_LABEL_FIELDS = ("product_owner", "developers", "testers")


class DwsError(Exception):
    """dws 命令不可用、未登录或返回非法 JSON。"""


def split_list(raw: Optional[str]) -> List[str]:
    """按中/英文逗号切分并去重保序，丢弃空项。"""
    if not raw:
        return []
    out: List[str] = []
    for part in re.split(r"[,，]", raw):
        item = part.strip()
        if item and item not in out:
            out.append(item)
    return out


def run_dws(ids: List[str]) -> str:
    """调用 `dws contact user get --ids ...`，返回 stdout 原文。"""
    cmd = ["dws", "contact", "user", "get", "--ids", ",".join(ids), "--format", "json"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=DWS_TIMEOUT)
    except FileNotFoundError:
        raise DwsError("未找到 dws 命令（钉钉通讯录），无法把 TB 人员 ID 解析为姓名")
    except subprocess.TimeoutExpired:
        raise DwsError(f"dws contact user get 超过 {DWS_TIMEOUT}s 未返回")
    if proc.returncode != 0:
        detail = " ".join((proc.stderr or proc.stdout or "").split())[:200]
        raise DwsError(f"dws 返回非零状态码 {proc.returncode}：{detail or '无输出'}")
    return proc.stdout


def parse_dws_names(payload: str) -> Dict[str, str]:
    """从 dws 通讯录返回体提取 {orgUserId: orgUserName}。"""
    try:
        data = json.loads(payload)
    except ValueError as e:
        raise DwsError(f"dws 返回内容不是合法 JSON：{e}")
    names: Dict[str, str] = {}
    for entry in data.get("result") or []:
        model = (entry or {}).get("orgEmployeeModel") or {}
        uid = str(model.get("orgUserId") or "").strip()
        name = str(model.get("orgUserName") or "").strip()
        if uid and name:
            names[uid] = name
    return names


def resolve_names(ids: List[str], runner: Callable[[List[str]], str] = run_dws,
                  preloaded: Optional[Dict[str, str]] = None,
                  ) -> Tuple[Dict[str, str], List[str]]:
    """把 TB 人员 ID 解析为姓名，返回 (映射, 告警)。

    preloaded（--names 文件）命中即用；其余 ID 走 dws，解析不到的记入告警并丢弃，
    不阻塞流程。
    """
    warnings: List[str] = []
    names: Dict[str, str] = {}
    pending = []
    for uid in ids:
        if preloaded and uid in preloaded:
            names[uid] = preloaded[uid]
        else:
            pending.append(uid)
    if not pending:
        return names, warnings
    try:
        resolved = parse_dws_names(runner(pending))
    except DwsError as e:
        warnings.append(f"姓名解析失败，相关人员字段留空：{e}")
        return names, warnings
    # 只收本次请求的 ID，避免把通讯录返回的其他人带进映射
    for uid in pending:
        if uid in resolved:
            names[uid] = resolved[uid]
    missing = [uid for uid in pending if uid not in names]
    if missing:
        warnings.append("钉钉通讯录未解析到以下 TB 人员 ID（可能已离职或不在可见范围），"
                        "已从人员字段中丢弃：" + "、".join(missing))
    return names, warnings


def validate_args(args: argparse.Namespace) -> List[str]:
    """入参校验：一次性列出全部问题，避免逐个试错。"""
    errors: List[str] = []
    task_id = (args.task_id or "").strip()
    if not task_id:
        errors.append("--task-id 不能为空（需求文档链接由它拼出）")
    elif not TASK_ID_RE.match(task_id):
        errors.append(f"--task-id '{task_id}' 不是合法的 TB 任务 ID（应为 24 位十六进制，"
                      f"可从任务 URL {TASK_URL_PREFIX}<ID> 中提取）")
    for label, value in (("--executor-id", args.executor_id),):
        item = (value or "").strip()
        if item and re.search(r"[,，\s]", item):
            errors.append(f"{label} 只能是单个人员 ID，不含逗号与空白字符（当前 '{item}'）")
    for label, raw in (("--developer-ids", args.developer_ids),):
        for item in split_list(raw):
            if re.search(r"\s", item):
                errors.append(f"{label} 的人员 ID 不含空白字符（当前 '{item}'）")
    for item in split_list(args.usernames):
        parts = item.split("=")
        if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
            errors.append(f"--usernames 每一项应为 '姓名=wiki账号名'（当前 '{item}'）")
    return errors


def parse_username_overrides(raw: Optional[str]) -> Dict[str, str]:
    """把 --usernames 解析为 {姓名: wiki 账号名}，用于同名歧义时人工指定。"""
    overrides: Dict[str, str] = {}
    for item in split_list(raw):
        name, _sep, username = item.partition("=")
        if name.strip() and username.strip():
            overrides[name.strip()] = username.strip()
    return overrides


def is_blank(value: object) -> bool:
    """字段是否空缺：None/空串/空列表/无姓名的对象都算空。"""
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, dict):
        return not str(value.get("name") or "").strip()
    if isinstance(value, (list, tuple)):
        return not value
    return False


def build_person(name: str, resolved: Optional[Dict[str, str]]) -> Dict[str, str]:
    """组装人员对象：解析到 userkey 就带上（渲染为 @提及），否则只留姓名（渲染为文本）。"""
    person = {"name": name}
    if resolved and resolved.get("userkey"):
        person["userkey"] = resolved["userkey"]
        if resolved.get("username"):
            person["username"] = resolved["username"]
    return person


def person_name(value: object) -> str:
    """取人员字段的姓名（容忍手写 JSON 直接给字符串）。"""
    if isinstance(value, dict):
        return str(value.get("name") or "").strip()
    if isinstance(value, str):
        return value.strip()
    return ""


def upgrade_person(existing: object, incoming: Dict[str, str]) -> Optional[Dict[str, str]]:
    """已有人员缺 userkey 且姓名相同时返回升级后的人员对象，否则返回 None（不改写）。

    这是「只填空缺」在子字段层面的延伸：不改变已有姓名，也不覆盖已有 userkey。
    existing 可以是纯字符串（旧版产物或手写 JSON 直接给姓名），同样按姓名相同升级，
    否则这些人在 wiki 上永远是文本而非 @提及。
    """
    if not isinstance(incoming, dict) or not str(incoming.get("userkey") or "").strip():
        return None
    if not person_name(existing) or person_name(existing) != person_name(incoming):
        return None
    if not isinstance(existing, dict):
        return dict(incoming)
    if existing.get("userkey"):
        return None
    existing["userkey"] = incoming["userkey"]
    if incoming.get("username") and not existing.get("username"):
        existing["username"] = incoming["username"]
    return existing


def upgrade_persons(existing: object, incoming: List[Dict[str, str]]) -> bool:
    """按姓名逐个尝试升级列表中的人员（含纯字符串项），返回是否有变化。"""
    if not isinstance(existing, list):
        return False
    by_name = {person_name(p): p for p in incoming if person_name(p)}
    changed = False
    for i, item in enumerate(existing):
        target = by_name.get(person_name(item))
        if not target:
            continue
        upgraded = upgrade_person(item, target)
        if upgraded is not None:
            existing[i] = upgraded
            changed = True
    return changed


def collect_person_names(args: argparse.Namespace, names: Dict[str, str]) -> List[str]:
    """本次要写入的全部人员姓名（产品 + 研发 + 测试），去重保序。"""
    out: List[str] = []
    executor_id = (args.executor_id or "").strip()
    if executor_id and names.get(executor_id):
        out.append(names[executor_id])
    out.extend(names[uid] for uid in split_list(args.developer_ids) if uid in names)
    out.extend(split_list(args.tester_names))
    return list(dict.fromkeys(n for n in out if n))


def build_requirement(args: argparse.Namespace, names: Dict[str, str],
                      wiki_users: Dict[str, Optional[Dict[str, str]]],
                      warnings: List[str]) -> Dict[str, object]:
    """按团队约定的字段映射组装 requirement 段（只放本次能确定的字段）。"""
    task_id = (args.task_id or "").strip()
    req: Dict[str, object] = {"task_id": task_id,
                              "doc_url": TASK_URL_PREFIX + task_id}
    content = (args.content or "").strip()
    if content:
        req["content"] = content

    executor_id = (args.executor_id or "").strip()
    if executor_id:
        name = names.get(executor_id)
        if name:
            req["product_owner"] = build_person(name, wiki_users.get(name))
        else:
            warnings.append(f"产品经理未填：TB 执行者 ID {executor_id} 未解析到姓名")

    dev_ids = split_list(args.developer_ids)
    if dev_ids:
        # 同一人可能承接多个子任务，姓名去重一次保序
        devs = list(dict.fromkeys(names[uid] for uid in dev_ids if uid in names))
        if devs:
            req["developers"] = [build_person(n, wiki_users.get(n)) for n in devs]

    testers = split_list(args.tester_names)
    if testers:
        req["testers"] = [build_person(n, wiki_users.get(n)) for n in testers]
    return req


def apply_requirement(data: dict, req: Dict[str, object]) -> List[str]:
    """把 req 合并进 data['requirement']，只填空缺；返回跳过（已有值）的字段名。"""
    current = data.get("requirement")
    if not isinstance(current, dict):
        current = {}
    skipped: List[str] = []
    for field in STRING_FIELDS:
        if field not in req:
            continue
        if not is_blank(current.get(field)):
            skipped.append(field)
            continue
        current[field] = req[field]
    for field in PERSON_FIELDS:
        if field not in req:
            continue
        existing = current.get(field)
        if is_blank(existing):
            current[field] = req[field]
            continue
        upgraded = upgrade_person(existing, req[field])
        if upgraded is None:
            skipped.append(field)
        else:
            current[field] = upgraded
    for field in LIST_FIELDS:
        if field not in req:
            continue
        existing = current.get(field)
        if is_blank(existing):
            current[field] = req[field]
        elif not upgrade_persons(existing, req[field]):
            skipped.append(field)
    data["requirement"] = current
    return skipped


def load_preloaded_names(path: Optional[str]) -> Tuple[Dict[str, str], List[str]]:
    """读取 --names 映射文件；缺失或非法时告警并返回空映射（降级走 dws）。"""
    if not path:
        return {}, []
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return {}, [f"--names 文件读取失败，改走 dws 通讯录解析：{e}"]
    if not isinstance(raw, dict):
        return {}, ["--names 文件内容应为 {人员ID: 姓名} 对象，已忽略并改走 dws 解析"]
    return {str(k).strip(): str(v).strip() for k, v in raw.items()
            if str(k).strip() and str(v).strip()}, []


def summarize_persons(value: object) -> Tuple[str, List[str]]:
    """把人员字段转为控制台可读文本，返回 (展示文本, 未解析到 @人 的姓名)。"""
    if is_blank(value):
        return "—", []
    items = value if isinstance(value, list) else [value]
    names: List[str] = []
    plain: List[str] = []
    for item in items:
        name = person_name(item)
        if not name:
            continue
        names.append(name)
        if not (isinstance(item, dict) and str(item.get("userkey") or "").strip()):
            plain.append(name)
    return ("、".join(names) or "—"), plain


def print_summary(data: dict, skipped: List[str]) -> None:
    req = data.get("requirement") or {}
    print("===== 需求说明补全结果 =====")
    plain_all: List[str] = []
    for field in ("doc_url", "content", "product_owner", "developers", "testers"):
        value = req.get(field)
        if field in PERSON_LABEL_FIELDS:
            text, plain = summarize_persons(value)
            plain_all.extend(plain)
        else:
            text = str(value or "").strip() or "—"
        mark = "（已有值，未覆盖）" if field in skipped else ""
        print(f"  {FIELD_LABELS[field]:<5s}: {text}{mark}")
    if plain_all:
        print("  未解析到 wiki @人（已写为纯文本，需在 wiki 手工改成 @）："
              + "、".join(dict.fromkeys(plain_all)))
    manual = [MANUAL_LABELS[f] for f in MANUAL_FIELDS if is_blank(req.get(f))]
    if manual:
        print(f"  留空待人工补充：{'、'.join(manual)}（TB 无稳定来源）")


# 告警文本 → 机器可读原因；顺序从具体到宽泛（一条告警可能同时命中多个特征，
# 例如 dws 异常被包在「姓名解析失败」里），先匹配到的优先
WARNING_REASONS = (
    ("未找到 dws 命令", "dws_unavailable"),
    ("请先登录", "dws_not_logged_in"),
    ("未登录", "dws_not_logged_in"),
    ("钉钉通讯录未解析到以下 TB 人员 ID", "dws_resolve_failed"),
    ("姓名解析失败", "dws_unavailable"),
    ("未读到 wiki 凭证", "wiki_unavailable"),
    ("个同名账号且无法判定", "wiki_name_ambiguous"),
    ("wiki 未搜到显示名为", "wiki_name_not_found"),
    ("未返回 userKey", "wiki_name_not_found"),
    ("解析 @人 失败", "wiki_unavailable"),
)


def classify_reasons(warnings: List[str]) -> List[str]:
    """把告警文本归为机器可读原因（去重保序），供 checks.requirement 写入。

    只认表内特征：说明性告警（自动消歧成功、按指定账号解析）不算降级，
    未知文案也不猜测，避免报告给出错误的补救动作。
    """
    found: List[str] = []
    for text in warnings:
        for pattern, reason in WARNING_REASONS:
            if pattern in text:
                if reason not in found:
                    found.append(reason)
                break
    return found


def build_check_result(data: dict, warnings: List[str],
                       no_wiki: bool = False) -> dict:
    """整理为 checks.requirement；只写元数据，不动会被渲染的 requirement 段。

    人员只有姓名没有 userkey 也算不完整（在 wiki 上是文本而非 @提及），
    即使没有伴随告警——手写或旧版 JSON 就会是这种情况。
    """
    req = data.get("requirement") or {}
    fields = tuple(FIELD_LABELS) + MANUAL_FIELDS
    filled = sum(1 for f in fields if not is_blank(req.get(f)))
    people: List[object] = []
    for field in PERSON_LABEL_FIELDS:
        value = req.get(field)
        if isinstance(value, list):
            people.extend(value)
        elif value:
            people.append(value)
    named = [p for p in people if person_name(p)]
    mention = sum(1 for p in named
                  if isinstance(p, dict) and str(p.get("userkey") or "").strip())
    text_only = len(named) - mention
    reasons = classify_reasons(warnings)
    if no_wiki and "no_wiki_flag" not in reasons:
        reasons.insert(0, "no_wiki_flag")
    if not reasons and text_only == 0:
        status = "ok"
    elif filled == 0:
        status = "skipped"
    else:
        status = "partial"
    result = {"status": status, "reasons": reasons,
              "stats": {"filled": filled, "blank": len(fields) - filled,
                        "mention": mention, "text_only": text_only}}
    if warnings:
        result["warnings"] = list(warnings)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="用 Teambition 任务信息补 release_data.json 的「一、需求说明」表")
    parser.add_argument("--input", default="release_data.json",
                        help="collect_diff.py 输出的 release_data.json（默认同名）")
    parser.add_argument("--task-id", dest="task_id", required=True,
                        help="TB 任务 ID（24 位十六进制），用于拼需求文档链接")
    parser.add_argument("--content", default=None, help="上线内容，取 TB 任务标题")
    parser.add_argument("--executor-id", dest="executor_id", default=None,
                        help="TB 任务执行者 ID → 产品经理")
    parser.add_argument("--developer-ids", dest="developer_ids", default=None,
                        help="TB 子任务执行人 ID，逗号分隔 → 研发（去重保序）")
    parser.add_argument("--tester-names", dest="tester_names", default=None,
                        help="测试人员姓名，逗号分隔（取 TB「测试 owner」字段，已带姓名）")
    parser.add_argument("--usernames", default=None,
                        help="'姓名=wiki账号名' 列表，逗号分隔；同名账号歧义时人工指定，"
                             "命中则跳过模糊搜索")
    parser.add_argument("--no-wiki", dest="no_wiki", action="store_true",
                        help="不查 wiki，人员一律写为纯文本姓名（不渲染 @提及）")
    parser.add_argument("--names", default=None,
                        help="{人员ID: 姓名} 映射文件，提供时跳过 dws 通讯录调用")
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
    try:
        data = json.loads(Path(str(args.input)).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"Error: 读取 {args.input} 失败：{e}", file=sys.stderr)
        return 2

    preloaded, warnings = load_preloaded_names(args.names)
    ids = list(dict.fromkeys(
        ([args.executor_id.strip()] if (args.executor_id or "").strip() else [])
        + split_list(args.developer_ids)))
    names, name_warnings = resolve_names(ids, runner=run_dws,
                                         preloaded=preloaded or None)
    warnings.extend(name_warnings)

    # 姓名 → Confluence userKey：wiki 里的人员必须是 @提及而不是纯文本
    person_names = collect_person_names(args, names)
    wiki_users: Dict[str, Optional[Dict[str, str]]] = {}
    if args.no_wiki:
        if person_names:
            warnings.append("已指定 --no-wiki：人员写为纯文本姓名，不渲染 @提及")
    elif person_names:
        wiki_users, wiki_warnings = wiki_user.resolve_users(
            person_names, overrides=parse_username_overrides(args.usernames) or None)
        warnings.extend(wiki_warnings)

    req = build_requirement(args, names, wiki_users, warnings)
    skipped = apply_requirement(data, req)
    data.setdefault("checks", {})["requirement"] = build_check_result(
        data, warnings, no_wiki=bool(args.no_wiki and person_names))

    for w in warnings:
        print(f"Warning: {w}", file=sys.stderr)

    output = Path(str(args.output or args.input))
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")
    print_summary(data, skipped)
    print(f"Updated: {output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
