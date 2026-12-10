#!/usr/bin/env python3
"""report.py — 汇总本次上线步骤生成的执行结果，输出控制台总揽。

只做静态分析：读 release_data.json（含各核对脚本写入的 checks 段）与同目录产物存在性，
不访问任何平台、不修改数据文件、不做 schema 校验——数据残缺时更要能出报告，校验是
render.py 的职责。报告只打控制台、不落任何文件：待确认项不进产物是本 skill 的既有纪律。

「哪些没填」来自数据本身的空缺，「为什么没填」来自 checks 里的 status/reasons，
两者结合才能给出可执行的补救动作，而不是让人对着一堆空格猜。

用法：
    python3 report.py                        # 当前目录 release_data.json
    python3 report.py --input <文件或目录>    # 目录则取其中的 release_data.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DATA_FILE = "release_data.json"
ARTIFACTS = ("release_data.json", "page_body.xml", "preview.html")

STEP_LABELS = {
    "collect": "本地差异提取",
    "db": "PRE 库表结构核对（DBServe）",
    "apollo": "Apollo PRE 核对",
    "xxljob": "XXL-JOB PRE 核对",
    "requirement": "Teambition 需求补全",
    "publish": "wiki 发布",
}
# 会留下降级记录的步骤（publish 单独处理，它的结果属于发布状态而非降级）。
# collect 由 collect_diff.py 写入；数据文件存在即证明它跑过，故不参与 find_not_run。
CHECK_STEPS = ("collect", "db", "apollo", "xxljob", "requirement")

STATUS_LABELS = {
    "ok": "成功",
    "partial": "部分完成",
    "skipped": "整体降级",
    "not_run": "未执行",
    "created": "已新建页面",
    "updated": "已更新页面",
    "skipped_exists": "同名页面已存在，未发布",
}

# reason 枚举 → （说明, 补救动作）。与 schema checkResult.reasons 的 enum 是同一集合，
# 由 test_report.TestReasonEnumSync 守卫：加 reason 必须两处一起改，否则直接变红。
REASONS: Dict[str, Tuple[str, str]] = {
    "dirty_worktree": ("工作区存在未提交改动，这些改动未纳入差异分析",
                       "确认它们是否要一起上线：需要则提交后重跑 collect_diff.py"),
    "fetch_failed": ("git fetch origin 失败，差异基于本地已有的远端引用，可能缺少他人已推送的提交",
                     "联网/连内网后重跑 collect_diff.py 重新提取差异"),
    "no_db_config": ("源分支没有 PRE 环境的数据库配置文件，取不到库名与 host",
                     "确认源分支存在后缀为 env/preDocker/application-database.yml 的配置文件"
                     "（模块前缀不影响匹配），补上后重跑 db_schema_check.py"),
    "tool_missing": ("找不到 ztc-db-query 的 dbserve.py，未查 PRE 库",
                     "安装 ztc-db-query skill，或设环境变量 ZTC_DB_QUERY_SCRIPT 指向其"
                     " scripts/dbserve.py 后重跑 db_schema_check.py"),
    "db_not_authorized": ("源分支的库名不在 DBServe 授权库列表中，或同名库无法唯一定位",
                          "在 DBServe 平台为该库申请授权后重跑 db_schema_check.py；"
                          "同名多库时核对源分支配置里的 host"),
    "scope_limited": ("用 --app-id 限定了核对范围，其余服务的配置项本次未核对",
                      "需要全量核对时去掉 --app-id 重跑 apollo_check.py"),
    "auth_required": ("Apollo PRE 启用了访问密钥且未提供密钥",
                      "创建 ~/.zhaopin/apollo_secret（仅存密钥原文）后重跑 apollo_check.py"),
    "unreachable": ("平台网络不可达",
                    "确认已连内网/VPN 后重跑对应核对脚本"),
    "auth_failed": ("DBServe 认证失败：API Key 缺失/失效或 SSO 会话过期",
                    "按 ztc-db-query 的 SKILL.md 配置 DBSERVE_API_KEY 或重做 SSO 登录后"
                    "重跑 db_schema_check.py；告警与报告都不回显凭证与连接信息"),
    "table_not_found": ("PRE 库（DBServe）的 tables 清单里查不到该表，表结构未生成",
                        "核对表名/schema 与建表是否已在 PRE 执行；确实取不到则由上线负责人"
                        "在 wiki 补写该表 DDL"),
    "column_type_unresolved": ("PRE 库（DBServe）describe 结果里查不到该列的类型或长度，"
                               "该列未生成（不按 Java 类型猜）",
                               "由上线负责人在 wiki 补该列定义；长度与精度以库中实际为准，"
                               "猜错即生产事故"),
    "http_error": ("平台返回异常响应",
                   "按告警原文定位后重跑，持续失败则联系平台负责人"),
    "no_credential": ("缺少 ~/.zhaopin/credential",
                      "创建 ~/.zhaopin/credential 写入「用户名:密码」后重跑对应脚本"),
    "bad_credential": ("~/.zhaopin/credential 格式错误",
                       "文件内容应为「用户名:密码」，修正后重跑"),
    "sso_failed": ("SSO 登录失败",
                   "确认账号密码有效、未触发二次验证后重跑 xxljob_check.py"),
    "executor_unregistered": ("执行器未在 PRE 调度平台注册",
                              "注册执行器后重跑 xxljob_check.py"),
    "handler_not_found": ("PRE 平台按 handler 未匹配到该任务",
                          "视为新任务：与业务确认 cron 后补入数据文件，或由负责人在 wiki 填写"),
    "no_tb_link": ("未提供 Teambition 任务链接",
                   "需要补需求说明时带 TB 链接重跑 requirement_fill.py"),
    "dws_unavailable": ("dws 未安装",
                        "安装钉钉通讯录 CLI 后重跑 requirement_fill.py"),
    "dws_not_logged_in": ("dws 未登录",
                          "登录 dws 后重跑 requirement_fill.py"),
    "dws_resolve_failed": ("钉钉通讯录未解析到人员 ID",
                           "确认人员在职且在可见范围内，或改用 --names 直接提供姓名映射"),
    "wiki_unavailable": ("wiki 不可达或凭证缺失",
                         "确认 ~/.zhaopin/credential 后重跑 requirement_fill.py，已有姓名会升级为 @提及"),
    "wiki_name_not_found": ("wiki 搜不到该姓名",
                            "核对姓名写法，或用 --usernames 姓名=账号 指定"),
    "wiki_name_ambiguous": ("wiki 存在同名账号，无法自动定夺",
                            "从告警列出的候选账号中确认，加 --usernames 姓名=账号 重跑"),
    "no_wiki_flag": ("已指定 --no-wiki，人员写为纯文本姓名",
                     "去掉 --no-wiki 重跑 requirement_fill.py 即可升级为 @提及"),
    "no_parent_id": ("未提供 wiki 父页面 ID",
                     "需要发布时补 --parent-id 单独跑 publish.py"),
    "page_exists": ("父页面下已存在同名页面",
                    "确认要覆盖后加 --update 重跑 publish.py"),
    "publish_failed": ("发布请求失败，页面未写入 wiki",
                       "按告警原文排查（凭证 / 空间权限 / 父页面 ID / 内网连通）后重跑 publish.py"),
}

# 「一、需求说明」中 TB 无稳定来源、恒留空由负责人填的字段
ALWAYS_BLANK_REQ = (("价值", "value"), ("上线日期", "release_date"),
                    ("研发负责人", "dev_owner"))
# TB 有来源、应由 requirement_fill.py 写入的字段
TB_REQ_FIELDS = (("需求文档", "doc_url"), ("上线内容", "content"),
                 ("产品经理", "product_owner"), ("研发", "developers"),
                 ("测试", "testers"))
REQ_FIELD_COUNT = len(ALWAYS_BLANK_REQ) + len(TB_REQ_FIELDS)
NEEDS_ACTION = ("推测修改", "清理候选")
# 与 collect_diff.py / db_schema_check.py 的表变更类型字面量保持一致
DB_CHANGED_TABLE = "改表新增列"


# ─────────────────────────────────────────────
# 基础工具
# ─────────────────────────────────────────────

def resolve_input(arg: Optional[str]) -> Path:
    """入参可为文件或目录（目录取其中的 release_data.json），缺省当前目录。"""
    path = Path(arg) if arg else Path.cwd()
    if path.is_dir():
        path = path / DATA_FILE
    return path


def load_data(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _is_blank(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, dict)):
        return not value
    return False


def _person_name(person: object) -> str:
    if isinstance(person, dict):
        return str(person.get("name") or "").strip()
    return str(person or "").strip()


def _has_userkey(person: object) -> bool:
    return isinstance(person, dict) and bool(str(person.get("userkey") or "").strip())


def _all_persons(req: dict) -> List[object]:
    people: List[object] = []
    for field in ("product_owner", "dev_owner"):
        if req.get(field):
            people.append(req[field])
    for field in ("developers", "testers"):
        people.extend(req.get(field) or [])
    return people


def _steps_of(data: dict, step_type: str) -> List[dict]:
    return [s for s in data.get("steps") or [] if s.get("type") == step_type]


def _config_items(data: dict) -> List[Tuple[str, dict]]:
    """展开所有配置项，附带所属服务名（Apollo appId）用于定位。"""
    out = []
    for step in _steps_of(data, "config"):
        for svc in step.get("services") or []:
            for item in svc.get("items") or []:
                out.append((str(svc.get("name") or ""), item))
    return out


def _job_items(data: dict) -> List[dict]:
    return [j for s in _steps_of(data, "xxljob") for j in s.get("jobs") or []]


def _db_services(data: dict) -> List[dict]:
    return [svc for s in _steps_of(data, "sql") for svc in s.get("services") or []]


def _db_tables(data: dict) -> List[Tuple[str, dict]]:
    """展开所有表结构核对明细，附带所属服务名用于定位。"""
    out = []
    for svc in _db_services(data):
        for table in svc.get("tables") or []:
            out.append((str(svc.get("name") or ""), table))
    return out


def _dep_items(data: dict) -> List[dict]:
    return [d for s in _steps_of(data, "dependency") for d in s.get("deps") or []]


# ─────────────────────────────────────────────
# 分析：已填充 / 待补充 / 降级 / 未执行
# ─────────────────────────────────────────────

def count_filled(data: dict) -> List[dict]:
    """统计脚本已自动填充的内容；数量为 0 的类别不列出。"""
    filled: List[dict] = []

    tables = _db_tables(data)
    if tables:
        changed = sum(1 for _, t in tables if t.get("change_type") == DB_CHANGED_TABLE)
        checked = sum(1 for _, t in tables if t.get("checked_env"))
        filled.append({"label": "数据库变更",
                       "detail": (f"{len(tables)} 张表（新表 {len(tables) - changed}、"
                                  f"改表 {changed}、已核对 PRE {checked}）")})

    configs = _config_items(data)
    if configs:
        platform = sum(1 for _, i in configs if i.get("namespace_source") == "platform")
        inferred = sum(1 for _, i in configs if i.get("namespace_source") == "inferred")
        unchecked = len(configs) - platform - inferred
        filled.append({"label": "Apollo 配置",
                       "detail": (f"{len(configs)} 项（平台命中 {platform}、"
                                  f"推断 {inferred}、未核对 {unchecked}）")})

    deps = _dep_items(data)
    if deps:
        filled.append({"label": "上游依赖", "detail": f"{len(deps)} 项"})

    jobs = _job_items(data)
    if jobs:
        with_cron = sum(1 for j in jobs if not _is_blank(j.get("cron")))
        filled.append({"label": "定时任务",
                       "detail": f"{len(jobs)} 项（cron 已补 {with_cron}）"})

    req = data.get("requirement") or {}
    if req:
        fields = [f for _, f in ALWAYS_BLANK_REQ + TB_REQ_FIELDS]
        done = sum(1 for f in fields if not _is_blank(req.get(f)))
        people = _all_persons(req)
        mention = sum(1 for p in people if _has_userkey(p))
        filled.append({"label": "需求说明",
                       "detail": f"{done}/{REQ_FIELD_COUNT} 项（@提及 {mention} 人）"})

    return filled


def _req_pending(req: dict, checks: dict) -> List[dict]:
    items: List[dict] = []
    blank_always = [label for label, field in ALWAYS_BLANK_REQ if _is_blank(req.get(field))]
    if blank_always:
        items.append({"what": " / ".join(blank_always),
                      "why": "TB 无稳定来源，由上线负责人在 wiki 填写"})

    blank_tb = [label for label, field in TB_REQ_FIELDS if _is_blank(req.get(field))]
    if blank_tb:
        reasons = (checks.get("requirement") or {}).get("reasons") or []
        why = "；".join(_explains(reasons))
        items.append({"what": " / ".join(blank_tb),
                      "why": f"TB 补全未写入（{why}）" if why else "TB 补全未写入"})

    text_only = [_person_name(p) for p in _all_persons(req)
                 if _person_name(p) and not _has_userkey(p)]
    if text_only:
        items.append({"what": f"人员 {'、'.join(text_only)}",
                      "why": "写为纯文本，未成为 wiki @提及（无头像、不触发通知）"})
    return items


def _config_pending(configs: List[Tuple[str, dict]]) -> List[dict]:
    items: List[dict] = []
    for name, item in configs:
        where = f"[配置] {name} | {item.get('namespace')}:{item.get('key')}"
        action = str(item.get("action") or "")
        source = item.get("namespace_source")
        current = str(item.get("current_value") or "").strip()
        target = str(item.get("target_value") or "").strip()

        if action in NEEDS_ACTION:
            why = ("代码引用变化，平台值可能需调整；已保留 PRE 基线，由上线负责人在 wiki 定稿"
                   if action == "推测修改"
                   else "代码已不再引用，平台侧是否下线待上线负责人确认")
            items.append({"what": f"{where}（{action}）", "why": why})
        elif source == "platform" and current and target == current:
            items.append({"what": where,
                          "why": "修改值仍是 PRE 平台真值，生产环境需核对（域名/白名单/预发参数）"})
        elif source is None and not item.get("checked_env"):
            items.append({"what": where,
                          "why": "Apollo 未核对该项，namespace 与当前值均为代码推断"})
        elif source == "inferred" and _is_blank(item.get("default_value")):
            items.append({"what": where,
                          "why": "namespace 为代码推断，PRE 平台未命中且代码无默认值"})

        if _is_blank(item.get("desc")):
            items.append({"what": where, "why": "说明列为空，需补配置用途"})
    return items


def _db_pending(tables: List[Tuple[str, dict]]) -> List[dict]:
    """表结构缺口逐条点名。

    resolved=false 是唯一判据：表在 PRE 库查不到、列查不到类型/长度、索引建在未解析
    的列上，三种缺口在数据里都只表现为这一个布尔值，但补救动作不同，故分开措辞。
    """
    items: List[dict] = []
    for name, table in tables:
        where = f"[数据库变更] {name} | {table.get('table')}"
        if not table.get("resolved"):
            items.append({"what": where,
                          "why": "PRE 库（DBServe）的 tables 清单未查到该表，"
                                 "wiki 已渲染灰字占位；"
                                 "由上线负责人补写该表 DDL（表名/schema 是否有误一并核对）"})
            continue
        for col in table.get("columns") or []:
            if col.get("resolved"):
                continue
            items.append({"what": f"{where}.{col.get('name')}",
                          "why": "PRE 库（DBServe）describe 结果查不到类型/长度，该列未生成；"
                                 "不按 Java 类型猜（长度猜错即生产事故），"
                                 "由上线负责人补该列定义"})
        for idx in table.get("indexes") or []:
            if idx.get("resolved"):
                continue
            items.append({"what": f"{where} 索引 {idx.get('name')}",
                          "why": "建在未解析的列上，未生成 CREATE INDEX；"
                                 "补完列定义后重跑 db_schema_check.py"})
    return items


def _db_index_disclosure(tables: List[Tuple[str, dict]]) -> Optional[dict]:
    """新增表的索引取自 PRE 库当前全量，报告必须披露这一点。

    探针实测：参考页只写了 1 条索引，而库里排除主键索引后有 2 条——表建好后可能被
    别的上线追加过索引，「表新则索引必然新」不成立。`CREATE INDEX IF NOT EXISTS` 幂等，
    多输出无害而漏输出会造成生产缺索引，故仍全量取，但得让人知道多出来的那条未必属于
    本次上线。改表不生成索引 DDL，也就没有这条披露。
    """
    names = sorted({str(t.get("table") or "") for _, t in tables
                    if t.get("change_type") != DB_CHANGED_TABLE
                    and any(i.get("resolved") for i in t.get("indexes") or [])})
    if not names:
        return None
    return {"what": f"[自查] 新增表的 CREATE INDEX（{'、'.join(names)}）",
            "why": "索引取自 PRE 库当前全量（已排除主键索引），可能含非本次新增项；"
                   "IF NOT EXISTS 幂等，多输出无害而漏输出会造成生产缺索引，"
                   "由上线负责人核对哪几条属于本次上线"}


def find_pending(data: dict) -> List[dict]:
    """按 wiki 章节分组列出未填充项，每条带定位与原因。"""
    checks = data.get("checks") or {}
    groups: List[dict] = []

    req = data.get("requirement") or {}
    if req:
        items = _req_pending(req, checks)
        if items:
            groups.append({"section": "一、需求说明", "items": items})

    groups.append({"section": "二、上线通知", "items": [
        {"what": "钉钉群（产品经理 / 测试行）", "why": "恒留空，由上线负责人填写"}]})

    step_items: List[dict] = []
    # 零提问流程下唯一覆盖不到的风险：不改代码只改平台值的变更在 diff 里没有痕迹，
    # 无法从数据推断，故恒列一行自查提示放在最前，避免被逐项明细淹没。
    step_items.append({
        "what": "[自查] 不改代码、仅调整平台配置值的项",
        "why": "开关翻转/白名单增删/阈值调整在 diff 中无痕迹，本次未提取到；"
               "如存在需上线负责人手工追加条目"})
    # 数据库变更另有两处 PRE 库元数据反查原理上覆盖不到的缺口，同样恒列在最前：
    # DML 在代码与库结构里都不留痕迹；改表的新增索引无法与既有索引区分（需比对生产库）。
    step_items.append({
        "what": "[自查] 基础数据变更（DML）",
        "why": "字典/开关/初始化数据的 INSERT、UPDATE 在代码与库结构里都无痕迹，"
               "PRE 库（DBServe）反查只覆盖表结构；本次未提取到，"
               "如有需由上线负责人在 SQL 步骤补写"})
    step_items.append({
        "what": "[自查] 改表的新增索引",
        "why": "改表只生成 ALTER/COMMENT，不生成 CREATE INDEX——区分本次新增与既有索引"
               "需比对生产库，属只读红线；如改表需新增索引，由上线负责人在 SQL 步骤补写"})
    for step in _steps_of(data, "manual"):
        if _is_blank(step.get("content")):
            step_items.append({"what": f"[手动准备] {step.get('title')}",
                               "why": "内容为空，wiki 已渲染为待补充占位；"
                                      "由上线负责人填写，AI 不臆造内容"})
    step_items.extend(_config_pending(_config_items(data)))
    for job in _job_items(data):
        if _is_blank(job.get("cron")):
            step_items.append({
                "what": f"[定时任务] {job.get('service')} | {job.get('handler')}",
                "why": "cron 为空，未从 PRE 平台补到（新任务或 handler 未命中）"})
    db_tables = _db_tables(data)
    step_items.extend(_db_pending(db_tables))
    disclosure = _db_index_disclosure(db_tables)
    if disclosure:
        step_items.append(disclosure)
    if step_items:
        groups.append({"section": "三、上线步骤", "items": step_items})

    groups.append({"section": "五、可用性保障方案", "items": [
        {"what": "日志与监控链接", "why": "恒留空，由上线负责人填写"}]})
    groups.append({"section": "三、上线步骤 · 执行表", "items": [
        {"what": "负责人 / 完成情况 / 附加信息", "why": "恒留空，上线时在 wiki 勾选填写"}]})
    return groups


def _explains(reasons: List[str]) -> List[str]:
    """原因说明，与 reasons 一一对应。

    早先写成 `REASONS[r][0] for r in reasons if r in REASONS`：未登记的 reason 被静默
    跳过，报告只是少一行，既不报错也不失败——arch-issues 记的「schema↔脚本双写」违规
    正是这样长期不被发现。漏登记时必须可见地暴露出来。
    """
    return [REASONS[r][0] if r in REASONS
            else f"未识别的原因「{r}」（report.REASONS 未登记，请按告警原文处理）"
            for r in reasons]


def _remedies(reasons: List[str]) -> List[str]:
    out = []
    for reason in reasons:
        if reason in REASONS:
            out.append(REASONS[reason][1])
        else:
            out.append(f"未识别的原因「{reason}」，请按告警原文处理")
    return out or ["查看告警原文定位后重跑该步骤"]


def find_degraded(data: dict) -> List[dict]:
    """checks 中状态为 partial/skipped 的核对步骤，附原因说明与补救动作。"""
    checks = data.get("checks") or {}
    degraded = []
    for key in CHECK_STEPS:
        result = checks.get(key)
        if not isinstance(result, dict):
            continue
        status = str(result.get("status") or "")
        if status not in ("partial", "skipped"):
            continue
        reasons = [str(r) for r in result.get("reasons") or []]
        degraded.append({
            "step": STEP_LABELS.get(key, key),
            "status": status,
            "reasons": reasons,
            "explain": _explains(reasons),
            "warnings": [str(w) for w in result.get("warnings") or []],
            "remedies": _remedies(reasons),
            "stats": result.get("stats") or {},
        })
    return degraded


def _publish_state(data: dict) -> dict:
    """发布状态；checks.publish 缺失即未跑过 publish.py，按「只到本地预览」兜底。

    warnings 必须原样带出：发布失败时只有告警原文能说明是权限、网络还是父页面问题。
    """
    result = (data.get("checks") or {}).get("publish")
    if not isinstance(result, dict):
        return {"status": "not_run", "url": "", "reasons": ["no_parent_id"],
                "warnings": [], "note": "未提供 wiki 父页面 ID，仅生成本地预览"}
    status = str(result.get("status") or "not_run")
    return {"status": status, "url": str(result.get("url") or ""),
            "reasons": [str(r) for r in result.get("reasons") or []],
            "warnings": [str(w) for w in result.get("warnings") or []],
            "note": ""}


PUBLISH_CMD = ('uv run --with requests python3 "$SKILL/scripts/publish.py" '
               '--parent-id <父页面ID> --title "<title>"')


def _apollo_done(data: dict) -> bool:
    """数据里已有 PRE 读值痕迹：`namespace_source=platform` 与 `current_value`
    都只可能由平台核对写入（collect_diff 只产出 inferred 与代码默认值）。"""
    return any(item.get("namespace_source") == "platform"
               or not _is_blank(item.get("current_value"))
               for _, item in _config_items(data))


def _xxljob_done(data: dict) -> bool:
    """本次上线没有定时任务，或全部 cron 已就位时，这一步没有剩余工作。"""
    jobs = _job_items(data)
    return not jobs or all(not _is_blank(job.get("cron")) for job in jobs)


def _db_done(data: dict) -> bool:
    """本次上线没有数据库变更，或每个服务的 DDL 都已就位时，这一步没有剩余工作。"""
    services = _db_services(data)
    return (not _db_tables(data)
            or all(not _is_blank(svc.get("content")) for svc in services))


def _requirement_done(data: dict) -> bool:
    """TB 有来源的字段已有值，说明需求补全跑过；恒留空的三项不算证据。"""
    req = data.get("requirement") or {}
    return any(not _is_blank(req.get(field)) for _, field in TB_REQ_FIELDS)


def find_not_run(data: dict) -> List[dict]:
    """未执行或按流程跳过的步骤，附补救命令。

    checks 缺失不一定等于没跑：旧版数据文件根本没这个段。字段值本身就是证据，
    已见成效的步骤再报「未执行」会与同一份报告里的「平台命中 N」自相矛盾，
    并把人引向多余的重跑；真正的逐项缺口由【待人工补充】负责。
    """
    checks = data.get("checks") or {}
    not_run: List[dict] = []

    for key, why, action, done in (
        ("db", "未查 PRE 库（DBServe）核对表结构，DDL 未生成（wiki 渲染为灰字占位）",
         'python3 "$SKILL/scripts/db_schema_check.py" --input release_data.json',
         _db_done),
        ("apollo", "未执行平台核对，配置项没有 PRE 当前值",
         'python3 "$SKILL/scripts/apollo_check.py" --input release_data.json',
         _apollo_done),
        ("xxljob", "未执行平台核对，定时任务 cron 未补全",
         'python3 "$SKILL/scripts/xxljob_check.py" --input release_data.json',
         _xxljob_done),
        ("requirement", "未提供 TB 链接，需求说明与上线通知的人员字段未填充",
         'python3 "$SKILL/scripts/requirement_fill.py" --input release_data.json '
         "--task-id <24位ID> ...",
         _requirement_done),
    ):
        if isinstance(checks.get(key), dict) or done(data):
            continue
        not_run.append({"step": STEP_LABELS[key], "why": why, "action": action})

    publish = _publish_state(data)
    if publish["status"] in ("not_run", "skipped_exists"):
        reasons = publish["reasons"] or ["no_parent_id"]
        why = "；".join(_explains(reasons)) or publish["note"]
        entry = {"step": STEP_LABELS["publish"], "why": why,
                 "action": PUBLISH_CMD + ("（加 --update 覆盖同名页面）"
                                          if publish["status"] == "skipped_exists" else "")}
        if publish["url"]:
            entry["url"] = publish["url"]
        not_run.append(entry)
    return not_run


def detect_artifacts(base_dir: Path) -> List[str]:
    return [name for name in ARTIFACTS if (base_dir / name).is_file()]


def analyze(data: dict, base_dir: Optional[Path] = None) -> dict:
    """base_dir 仅用于产物存在性探测，缺省当前目录。"""
    base = Path(base_dir) if base_dir is not None else Path.cwd()
    projects = [{
        "service": str(p.get("service") or ""),
        "app_id": str(p.get("app_id") or ""),
        "source_branch": str(p.get("source_branch") or ""),
        "target_branch": str(p.get("target_branch") or ""),
    } for p in data.get("projects") or []]
    return {
        "title": str(data.get("title") or ""),
        "requirement_content": str((data.get("requirement") or {}).get("content") or ""),
        "projects": projects,
        "filled": count_filled(data),
        "pending": find_pending(data),
        "degraded": find_degraded(data),
        "not_run": find_not_run(data),
        "publish": _publish_state(data),
        "artifacts": detect_artifacts(base),
    }


# ─────────────────────────────────────────────
# 输出
# ─────────────────────────────────────────────

def _pad(label: str, width: int = 14) -> str:
    """中文标签按显示宽度补齐，让统计列对齐。"""
    shown = sum(2 if ord(c) > 0x2E80 else 1 for c in label)
    return label + " " * max(1, width - shown)


def format_report(a: dict) -> str:
    lines = ["===== 上线步骤生成 · 执行总揽 ====="]
    if a["title"]:
        lines.append(f"标题：{a['title']}")
    if a.get("requirement_content"):
        lines.append(f"上线内容：{a['requirement_content']}")
    for p in a["projects"]:
        branch = ""
        if p["source_branch"]:
            branch = f"；{p['source_branch']} ← {p['target_branch'] or 'origin/master'}"
        lines.append(f"项目：{p['service']}（appId {p['app_id']}{branch}）")

    lines += ["", "【已自动填充】"]
    lines += [f"  {_pad(f['label'])}{f['detail']}" for f in a["filled"]] \
        or ["  （无）"]

    lines += ["", "【待人工补充】"]
    for group in a["pending"]:
        lines.append(f"  {group['section']}")
        lines += [f"    · {i['what']} — {i['why']}" for i in group["items"]]

    lines += ["", "【降级事件】"]
    if not a["degraded"]:
        lines.append("  （无）")
    for d in a["degraded"]:
        lines.append(f"  {d['step']}：{STATUS_LABELS.get(d['status'], d['status'])}")
        lines += [f"    原因：{e}" for e in d["explain"]]
        lines += [f"    补救：{r}" for r in d["remedies"]]
        lines += [f"    告警：{w}" for w in d["warnings"]]

    lines += ["", "【未执行的步骤】"]
    if not a["not_run"]:
        lines.append("  （无）")
    for n in a["not_run"]:
        lines.append(f"  {n['step']} — {n['why']}")
        lines.append(f"    → {n['action']}")
        if n.get("url"):
            lines.append(f"    已有页面：{n['url']}")

    pub = a["publish"]
    lines += ["", "【发布状态】"]
    if pub["status"] in ("created", "updated", "skipped_exists"):
        # 后两者的补救命令已在【未执行的步骤】给出，这里不重复
        lines.append(f"  {STATUS_LABELS[pub['status']]}：{pub['url']}")
    elif pub["status"] == "skipped":
        # 跑过但失败：不能说成「仅生成本地预览」，那会把人引向错误的补救动作
        lines.append("  发布失败（页面未写入 wiki）")
        lines += [f"    原因：{e}" for e in _explains(pub["reasons"])]
        lines += [f"    告警：{w}" for w in pub["warnings"]]
        lines.append(f"    → {REASONS['publish_failed'][1]}")
    else:
        lines.append("  未发布（仅生成本地预览）")

    if a["artifacts"]:
        lines += ["", "【产物】", f"  {'、'.join(a['artifacts'])}"]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="汇总 release_data.json 的执行结果与缺口，输出控制台总揽")
    parser.add_argument("--input", help="release_data.json 文件或其所在目录（缺省：当前目录）")
    args = parser.parse_args(argv)

    input_path = resolve_input(args.input)
    if not input_path.is_file():
        print(
            f"Error: 未找到 {input_path}\n"
            f"请先运行 collect_diff.py 生成 release_data.json，并用 --input 指定正确路径。",
            file=sys.stderr,
        )
        return 1
    try:
        data = load_data(input_path)
    except json.JSONDecodeError as e:
        print(f"Error: {input_path.name} 不是合法 JSON：{e}", file=sys.stderr)
        return 1

    print(format_report(analyze(data, input_path.parent)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
