#!/usr/bin/env python3
"""report.py 单元测试：执行总揽的静态分析（不触达任何平台，只读数据文件）。"""

import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("report", SCRIPT_DIR / "report.py")
rp = importlib.util.module_from_spec(spec)
sys.modules["report"] = rp
spec.loader.exec_module(rp)


# ─────────────────────────────────────────────
# 夹具
# ─────────────────────────────────────────────

def base_data(**over):
    d = {
        "title": "53.3 上线步骤",
        "projects": [{
            "service": "java-a-jobhunt-hero",
            "app_id": "a-jobhunt-hero",
            "source_branch": "feature/job-direction",
            "target_branch": "origin/master",
        }],
        "steps": [],
    }
    d.update(over)
    return d


DB_DDL = "CREATE TABLE demo (\n    id BIGSERIAL PRIMARY KEY\n);"


def db_column(name, resolved=True, java_type="String"):
    return {"name": name, "java_type": java_type, "resolved": resolved}


def db_table(name, change_type="新增表", resolved=True, columns=None, checked_env="PRE"):
    """一张表的核对结果；resolved=False / checked_env 缺省即降级留下的缺口。"""
    table = {"table": name, "schema": "public", "change_type": change_type,
             "source_entity": f"com.x.model.{name}", "resolved": resolved,
             "columns": columns if columns is not None else [db_column("id")]}
    if checked_env:
        table["checked_env"] = checked_env
    return table


def db_step(tables, content=DB_DDL, name="a-jobhunt-hero"):
    return {"order": 1, "type": "sql", "title": "数据库表结构、基础数据sql",
            "services": [{"name": name, "content": content, "tables": tables}]}


def config_step(items, name="a-jobhunt-hero"):
    return {"order": 2, "type": "config", "title": "阿波罗配置",
            "services": [{"name": name, "items": items}]}


def dep_step(deps):
    return {"order": 3, "type": "dependency", "title": "上游依赖",
            "deps": [{"service": "java-a-jobhunt-hero", "group_id": "com.zhaopin",
                      "artifact_id": a, "old": o, "new": n} for a, o, n in deps]}


def job_step(jobs):
    return {"order": 4, "type": "xxljob", "title": "XXL-JOB 定时任务注册",
            "jobs": [{"service": "java-a-jobhunt-hero", "handler": h,
                      "class": "com.x.Job", "app_name": "jobhunt-executor",
                      "cron": c, "desc": "同步简历"} for h, c in jobs]}


def manual_step(title="清洗历史数据", content=""):
    return {"order": 5, "type": "manual", "title": title, "content": content}


def person(name, userkey=None):
    p = {"name": name}
    if userkey:
        p["userkey"] = userkey
    return p


def full_requirement():
    return {
        "doc_url": "https://www.teambition.com/task/6a5f426b40e7cb045a2f1cd0",
        "content": "求职方向探索推荐",
        "value": "",
        "release_date": "",
        "dev_owner": "",
        "product_owner": person("王迪", "key-a"),
        "developers": [person("张钗", "key-b")],
        "testers": [person("张萌", "key-huang")],
        "task_id": "6a5f426b40e7cb045a2f1cd0",
    }


def write_data(tmp, data, name="release_data.json"):
    path = Path(tmp) / name
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


def pending_texts(analysis, section=None):
    """把待补项拍平成 '章节 | 什么 — 为什么' 文本列表，便于断言。"""
    out = []
    for group in analysis["pending"]:
        if section and group["section"] != section:
            continue
        for item in group["items"]:
            out.append(f"{group['section']} | {item['what']} — {item['why']}")
    return out


# ─────────────────────────────────────────────
# 入参解析与错误路径
# ─────────────────────────────────────────────

class TestResolveInput(unittest.TestCase):
    def test_file_path_used_as_is(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_data(tmp, base_data())
            self.assertEqual(rp.resolve_input(str(p)), p)

class TestMainErrors(unittest.TestCase):
    def test_missing_file_exits_nonzero_with_hint(self):
        err = io.StringIO()
        with redirect_stderr(err):
            code = rp.main(["--input", "/nonexistent/dir"])
        self.assertEqual(code, 1)
        self.assertIn("未找到", err.getvalue())
        self.assertIn("collect_diff.py", err.getvalue())

    def test_invalid_json_exits_nonzero(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "release_data.json"
            p.write_text("{not json", encoding="utf-8")
            err = io.StringIO()
            with redirect_stderr(err):
                code = rp.main(["--input", str(p)])
        self.assertEqual(code, 1)
        self.assertIn("不是合法 JSON", err.getvalue())

    def test_report_does_not_validate_schema(self):
        """数据残缺也要能出报告——校验是 render 的职责，报告的价值恰在暴露缺口。"""
        data = base_data()
        data.pop("projects")
        with tempfile.TemporaryDirectory() as tmp:
            p = write_data(tmp, data)
            out = io.StringIO()
            with redirect_stdout(out):
                code = rp.main(["--input", str(p)])
        self.assertEqual(code, 0)
        self.assertIn("执行总揽", out.getvalue())

# ─────────────────────────────────────────────
# 已自动填充统计
# ─────────────────────────────────────────────

class TestFilled(unittest.TestCase):
    def test_counts_each_category(self):
        data = base_data(steps=[
            db_step([db_table("demo", "新增表"),
                     db_table("job_direction_preference", "改表新增列")]),
            config_step([{"namespace": "common", "key": "a.b", "action": "新增",
                          "namespace_source": "platform", "checked_env": "PRE"}]),
            dep_step([("resume-api", "1.0", "1.1")]),
            job_step([("syncJob", "0 0 2 * * ?")]),
        ])
        filled = {f["label"]: f["detail"] for f in rp.analyze(data, Path("."))["filled"]}
        self.assertIn("2 张表", filled["数据库变更"])
        self.assertIn("新表 1", filled["数据库变更"])
        self.assertIn("改表 1", filled["数据库变更"])
        self.assertIn("已核对 PRE 2", filled["数据库变更"])
        self.assertIn("1 项", filled["Apollo 配置"])
        self.assertIn("平台命中 1", filled["Apollo 配置"])
        self.assertIn("1 项", filled["上游依赖"])
        self.assertIn("1 项", filled["定时任务"])
        self.assertIn("cron 已补 1", filled["定时任务"])

# ─────────────────────────────────────────────
# 待人工补充
# ─────────────────────────────────────────────

class TestPending(unittest.TestCase):
    def test_requirement_blank_fields_listed(self):
        data = base_data(requirement=full_requirement())
        texts = pending_texts(rp.analyze(data, Path(".")), "一、需求说明")
        joined = "\n".join(texts)
        self.assertIn("价值", joined)
        self.assertIn("上线日期", joined)
        self.assertIn("研发负责人", joined)
        self.assertNotIn("上线内容", joined)

    def test_unresolved_db_table_listed_as_pending(self):
        """PRE 库没核对到结构时，wiki 渲染灰字占位，报告必须指出是哪张表。"""
        data = base_data(steps=[db_step([db_table("demo", resolved=False,
                                                  checked_env="")], content="")])
        joined = "\n".join(pending_texts(rp.analyze(data, Path(".")), "三、上线步骤"))
        self.assertIn("[数据库变更]", joined)
        self.assertIn("demo", joined)
        self.assertIn("上线负责人", joined)

    def test_unresolved_column_listed_without_guessing(self):
        """红线：查不到类型的列不生成 DDL，报告要指名是哪一列、并说清没有按 Java 类型猜。"""
        data = base_data(steps=[db_step([db_table("demo", columns=[
            db_column("id"), db_column("weird_col", resolved=False)])])])
        joined = "\n".join(pending_texts(rp.analyze(data, Path(".")), "三、上线步骤"))
        self.assertIn("weird_col", joined)
        self.assertIn("查不到类型", joined)
        self.assertIn("不按 Java 类型猜", joined)

# ─────────────────────────────────────────────
# 降级事件与未执行步骤
# ─────────────────────────────────────────────

class TestDegraded(unittest.TestCase):
    def test_apollo_auth_required_gives_remedy(self):
        data = base_data(checks={"apollo": {
            "status": "partial", "reasons": ["auth_required"],
            "warnings": ["[a-jobhunt-hero] 该环境启用了访问密钥；本次跳过平台核对"],
            "stats": {"matched": 0, "total": 16}}})
        deg = rp.analyze(data, Path("."))["degraded"]
        self.assertEqual(len(deg), 1)
        self.assertEqual(deg[0]["step"], "Apollo PRE 核对")
        self.assertEqual(deg[0]["status"], "partial")
        self.assertIn("apollo_secret", deg[0]["remedies"][0])
        self.assertIn("该环境启用了访问密钥", deg[0]["warnings"][0])

    def test_ok_status_is_not_a_degradation(self):
        data = base_data(checks={"apollo": {"status": "ok", "reasons": [],
                                            "stats": {"matched": 16, "total": 16}},
                                 "xxljob": {"status": "ok", "reasons": []}})
        analysis = rp.analyze(data, Path("."))
        self.assertEqual(analysis["degraded"], [])
        # 跑过且成功的步骤不得再被列为未执行（requirement/publish 确实没跑，仍应列出）
        steps = [n["step"] for n in analysis["not_run"]]
        self.assertNotIn("Apollo PRE 核对", steps)
        self.assertNotIn("XXL-JOB PRE 核对", steps)

    def test_handler_not_found_explains_and_remedies(self):
        data = base_data(checks={"xxljob": {"status": "partial",
                                            "reasons": ["handler_not_found"]}})
        deg = rp.analyze(data)["degraded"][0]
        self.assertIn("handler", deg["explain"][0])
        self.assertIn("cron", deg["remedies"][0])

    def test_collect_ok_is_neither_degraded_nor_not_run(self):
        """数据文件存在即证明 collect 跑过：ok 不算降级，也不得列进未执行。"""
        data = base_data(checks={"collect": {"status": "ok", "reasons": [],
                                             "stats": {"files": 2}}})
        analysis = rp.analyze(data, Path("."))
        self.assertEqual(analysis["degraded"], [])
        self.assertNotIn("本地差异提取", [n["step"] for n in analysis["not_run"]])

class TestNotRun(unittest.TestCase):
    def test_missing_requirement_check_means_no_tb_link(self):
        analysis = rp.analyze(base_data(), Path("."))
        steps = [n["step"] for n in analysis["not_run"]]
        self.assertIn("Teambition 需求补全", steps)
        entry = next(n for n in analysis["not_run"]
                     if n["step"] == "Teambition 需求补全")
        self.assertIn("TB 链接", entry["why"])
        self.assertIn("requirement_fill.py", entry["action"])

    # 旧数据文件没有 checks 段，但字段值本身就是证据；照「键缺失即未执行」
    # 硬报会与同一份报告里的「平台命中 N」自相矛盾，并给出多余的重跑建议。

# ─────────────────────────────────────────────
# 产物探测与输出
# ─────────────────────────────────────────────

class TestArtifacts(unittest.TestCase):
    def test_detects_existing_artifacts_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_data(tmp, base_data())
            (Path(tmp) / "page_body.xml").write_text("<p />", encoding="utf-8")
            found = rp.analyze(base_data(), p.parent)["artifacts"]
            self.assertIn("release_data.json", found)
            self.assertIn("page_body.xml", found)
            self.assertNotIn("preview.html", found)


class TestFormatAndMain(unittest.TestCase):
    def test_report_has_all_sections(self):
        data = base_data(
            steps=[config_step([{"namespace": "common", "key": "a.b", "action": "新增",
                                 "namespace_source": "platform", "checked_env": "PRE",
                                 "current_value": "1", "target_value": "1", "desc": "x"}])],
            requirement=full_requirement(),
            checks={"apollo": {"status": "ok", "stats": {"matched": 1, "total": 1}}})
        text = rp.format_report(rp.analyze(data, Path(".")))
        self.assertIn("===== 上线步骤生成 · 执行总揽 =====", text)
        self.assertIn("53.3 上线步骤", text)
        self.assertIn("java-a-jobhunt-hero", text)
        self.assertIn("【已自动填充】", text)
        self.assertIn("【待人工补充】", text)
        self.assertIn("【降级事件】", text)
        self.assertIn("【未执行的步骤】", text)
        self.assertIn("【发布状态】", text)

    def test_no_degradation_section_says_none(self):
        data = base_data(checks={"apollo": {"status": "ok"}, "xxljob": {"status": "ok"},
                                 "requirement": {"status": "ok"},
                                 "publish": {"status": "created", "url": "https://wiki/x"}})
        text = rp.format_report(rp.analyze(data, Path(".")))
        self.assertIn("【降级事件】", text)
        self.assertIn("无", text)

# ─────────────────────────────────────────────
# PRE 库核对（DBServe）：降级原因与未执行
# ─────────────────────────────────────────────

DB_REASONS = ("no_db_config", "tool_missing", "db_not_authorized", "unreachable",
              "auth_failed", "table_not_found", "column_type_unresolved")


class TestDbDegraded(unittest.TestCase):
    def deg(self, reasons, status="skipped", warnings=()):
        data = base_data(checks={"db": {"status": status, "reasons": list(reasons),
                                        "warnings": list(warnings)}})
        return rp.analyze(data, Path("."))["degraded"][0]

    def test_db_step_has_a_label(self):
        self.assertEqual(self.deg(["no_db_config"])["step"],
                         "PRE 库表结构核对（DBServe）")

    def test_no_db_config_explains_and_remedies(self):
        deg = self.deg(["no_db_config"])
        self.assertIn("数据库配置", deg["explain"][0])
        self.assertIn("env/preDocker/application-database.yml", deg["remedies"][0])
        self.assertIn("db_schema_check.py", deg["remedies"][0])

    def test_no_db_config_never_offers_a_path_override(self):
        """数据库环境锁死 PRE：补救动作 MUST NOT 提供指定配置路径的出口。"""
        deg = self.deg(["no_db_config"])
        self.assertNotIn("--db-config", deg["remedies"][0])

    def test_tool_missing_names_ztc_db_query_and_the_env_var(self):
        """软依赖缺失要有可执行的补救出口，而不是笼统的「工具没装」。"""
        deg = self.deg(["tool_missing"])
        blob = deg["explain"][0] + deg["remedies"][0]
        self.assertIn("ztc-db-query", blob)
        self.assertIn("ZTC_DB_QUERY_SCRIPT", blob)

    def test_db_not_authorized_points_to_dbserve_authorization(self):
        deg = self.deg(["db_not_authorized"])
        self.assertIn("授权", deg["explain"][0])
        self.assertIn("DBServe", deg["remedies"][0])

    def test_unreachable_reuses_shared_reason(self):
        deg = self.deg(["unreachable"])
        self.assertIn("不可达", deg["explain"][0])

    def test_auth_failed_never_echoes_secret_or_dsn(self):
        """红线：告警只说认证失败，说明与补救都不得引导回显连接串或密码。"""
        deg = self.deg(["auth_failed"],
                       warnings=["数据源 db1: DBServe 认证失败（API Key 缺失/失效"
                                 "或 SSO 会话过期）"])
        blob = json.dumps(deg, ensure_ascii=False)
        self.assertIn("认证失败", deg["explain"][0])
        self.assertNotIn("postgresql://", blob)
        self.assertNotIn("jdbc:", blob)
        self.assertNotIn("密码是", blob)

    def test_table_not_found_points_to_manual_fallback(self):
        deg = self.deg(["table_not_found"], status="partial")
        self.assertIn("PRE 库", deg["explain"][0])
        self.assertIn("上线负责人", deg["remedies"][0])

    def test_column_type_unresolved_states_no_guessing(self):
        """红线：查不到类型就跳过该列，报告要说清没有按 Java 类型猜。"""
        deg = self.deg(["column_type_unresolved"], status="partial")
        self.assertIn("Java", deg["explain"][0])
        self.assertIn("猜", deg["explain"][0])

class TestDbNotRun(unittest.TestCase):
    def test_listed_when_tables_exist_without_content(self):
        data = base_data(steps=[db_step([db_table("demo")], content="")])
        entry = next(n for n in rp.analyze(data, Path("."))["not_run"]
                     if n["step"] == "PRE 库表结构核对（DBServe）")
        self.assertIn("DDL", entry["why"])
        self.assertIn("db_schema_check.py", entry["action"])

    def test_action_no_longer_needs_pg8000_or_uv(self):
        """改走 DBServe 子进程后 db_schema_check.py 是纯标准库：补救命令不得再要求 uv。"""
        data = base_data(steps=[db_step([db_table("demo")], content="")])
        entry = next(n for n in rp.analyze(data, Path("."))["not_run"]
                     if n["step"] == "PRE 库表结构核对（DBServe）")
        self.assertNotIn("pg8000", entry["action"])
        self.assertNotIn("uv run", entry["action"])

class TestReasonEnumSync(unittest.TestCase):
    """arch-issues 残留实例：reason 枚举在 schema 与 report.REASONS 两处手工双写、
    无守卫。这组用例把两边钉死为同一集合，漏改任一侧都会直接变红。"""

    def setUp(self):
        schema_path = SCRIPT_DIR.parent / "assets" / "release-data.schema.json"
        self.schema = json.loads(schema_path.read_text(encoding="utf-8"))
        self.enum = self.schema["definitions"]["checkResult"]["properties"]["reasons"]["items"]

    def test_schema_enum_equals_report_reasons(self):
        self.assertIn("enum", self.enum, "reasons.items 仍是裸 string，无机器可读约束")
        self.assertEqual(set(self.enum["enum"]), set(rp.REASONS))

    def test_schema_enum_covers_all_db_reasons(self):
        for reason in DB_REASONS:
            self.assertIn(reason, self.enum["enum"])

    def test_schema_checks_cover_check_steps(self):
        props = self.schema["definitions"]["checks"]["properties"]
        for key in rp.CHECK_STEPS:
            self.assertIn(key, props, f"schema checks 缺 {key}")


if __name__ == "__main__":
    unittest.main()
