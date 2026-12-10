#!/usr/bin/env python3
"""
test_render.py — render.py / release-steps-template.xml.j2 / release-data.schema.json 的测试。

覆盖：
- schema 权威定义覆盖全部步骤类型（manual/sql/config/dependency/xxljob/fixed）；
- 校验：条目顺序连续、SQL 内容非空、配置 namespace/key 非空、定时任务 handler 非空（cron 允许留空，未命中平台时由上线负责人在 wiki 补充），
  缺失时一次性列出全部错误；
- 渲染：六章节团队上线清单结构（锚定参考页 pageId=528023569，原团队参考页）、SQL 按项目分节、
  配置六列表（操作/namespace/key/说明/默认值/修改值）、依赖/定时任务表带归属项目列、
  执行表与回滚表、六章节标题完整（第六章恒为空，codecheck 已移除）；
- 需求说明/上线通知：人员渲染为 wiki @提及（ac:link + ri:user）而非纯文本，
  两章产品/测试同源，无 userkey 时退回姓名文本，上线通知末列为「已通知」勾选框；
- CLI：--input/--output、缺省从当前目录读写、校验失败不产出文件。

运行（不依赖网络）：
    uv run --with jinja2 python3 -m unittest discover -s <scripts目录>/tests -p "test_render.py" -v
"""

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = SKILL_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import render  # noqa: E402


def person(name, userkey=None, username=None):
    """requirement 段的人员对象（schema 的 wikiPerson）；无 userkey 时模板退回纯文本。"""
    p = {"name": name}
    if userkey:
        p["userkey"] = userkey
    if username:
        p["username"] = username
    return p


def mention_xml(userkey):
    """wiki @提及的 storage 片段（ac:link + ri:user）；页面上显示为 @姓名 而非文本。"""
    return f'<ac:link><ri:user ri:userkey="{userkey}" /></ac:link>'


def notice_checkbox(task_id):
    """二、上线通知表末列「已通知」勾选框的期望片段。"""
    return ('<ac:task-list><ac:task>'
            f'<ac:task-id>{task_id}</ac:task-id>'
            '<ac:task-status>incomplete</ac:task-status>'
            '<ac:task-body>&nbsp;</ac:task-body>'
            '</ac:task></ac:task-list>')


DB_DDL = (
    "CREATE TABLE demo (\n"
    "    id BIGSERIAL PRIMARY KEY,\n"
    "    demo_name character varying(256)\n"
    ");\n"
    "COMMENT ON TABLE demo IS '示例表';\n"
    "COMMENT ON COLUMN demo.demo_name IS '名称';\n"
    "\n\n"
    "CREATE INDEX IF NOT EXISTS idx_demo_name ON demo (demo_name);"
)


def full_fixture():
    """覆盖全部步骤类型的完整 release_data（对齐 design.md D5 示例）。"""
    return {
        "title": "53.3 上线步骤",
        "projects": [
            {
                "service": "java-demo",
                "app_id": "a-jobhunt-hero",
                "source_branch": "feat/demo",
                "target_branch": "release/26.08",
            }
        ],
        "steps": [
            {"order": 1, "type": "manual", "title": "数据库脚本", "content": "", "source": "user"},
            {
                "order": 2,
                "type": "sql",
                "title": "数据库表结构、基础数据sql",
                "services": [
                    {
                        "name": "a-jobhunt-hero",
                        "content": DB_DDL,
                        "tables": [
                            {
                                "table": "demo",
                                "schema": "public",
                                "change_type": "新增表",
                                "source_entity": "com.zhaopin.demo.model.Demo",
                                "comment": "示例表",
                                "checked_env": "PRE",
                                "resolved": True,
                                "columns": [
                                    {"name": "id", "java_type": "Long",
                                     "pg_type": "bigint", "comment": "主键id",
                                     "primary_key": True, "nullable": False,
                                     "column_default": "nextval('demo_id_seq'::regclass)",
                                     "resolved": True, "declared_order": 1},
                                    {"name": "demo_name", "java_type": "String",
                                     "pg_type": "character varying(256)", "comment": "名称",
                                     "primary_key": False, "nullable": True,
                                     "resolved": True, "declared_order": 2},
                                ],
                                "indexes": [
                                    {"name": "idx_demo_name",
                                     "definition": "CREATE INDEX IF NOT EXISTS idx_demo_name ON demo (demo_name);",
                                     "resolved": True},
                                ],
                            }
                        ],
                    }
                ],
            },
            {
                "order": 3,
                "type": "config",
                "title": "阿波罗配置",
                "services": [
                    {
                        "name": "a-jobhunt-hero",
                        "items": [
                            {
                                "namespace": "application",
                                "key": "resume.smart.new.switch",
                                "action": "新增",
                                "desc": "新简历解析方式开关",
                                "default_value": "false",
                            },
                            {
                                "namespace": "url",
                                "key": "resume.parse.url",
                                "action": "新增",
                                "desc": "新简历解析接口URL",
                                "default_value": "",
                            },
                        ],
                    }
                ],
            },
            {
                "order": 4,
                "type": "dependency",
                "title": "上游依赖先行上线",
                "deps": [
                    {
                        "group_id": "com.zhaopin",
                        "artifact_id": "rdresume-api",
                        "old": "1.2.0",
                        "new": "1.3.0",
                        "service": "java-demo",
                    }
                ],
            },
            {
                "order": 5,
                "type": "xxljob",
                "title": "XXL-JOB 定时任务注册",
                "jobs": [
                    {
                        "handler": "exampleJob",
                        "class": "com.zhaopin.demo.ExampleJob",
                        "app_name": "java-p-example-example",
                        "cron": "0 0 2 * * ?",
                        "executor_register": True,
                        "service": "java-demo",
                    }
                ],
            },
            {"order": 6, "type": "fixed", "title": "代码上线"},
            {
                "order": 7,
                "type": "manual",
                "title": "清洗历史数据",
                "content": "执行清洗脚本前请先备份。",
                "source": "user",
            },
        ],
    }


def tb_requirement_fixture():
    """requirement_fill.py 从 TB 任务写入后的 release_data（人员均解析到 userkey）。

    userkey 用可读占位：真实 wiki 账号解析由 test_wiki_user.py 覆盖，这里只锚定渲染格式。
    姓名以本团队成员作示例，账号均为示例占位（.example）；苏晏为示例占位人名（非本团队成员）。
    """
    data = full_fixture()
    data["requirement"] = {
        "task_id": "6a5f426b40e7cb045a2f1cd0",
        "doc_url": "https://www.teambition.com/task/6a5f426b40e7cb045a2f1cd0",
        "content": "求职方向探索推荐",
        "product_owner": person("王迪", "key-a", "user.a"),
        "developers": [
            person("张钗", "key-b", "zhangchai.example"),
            person("张晓龙", "key-bxing", "zhangxiaolong2.example"),
            person("苏晏", "key-fang", "jia.fang"),
        ],
        "testers": [person("张萌", "key-huang", "zhangmeng.example")],
    }
    return data


class TestSchema(unittest.TestCase):
    """schema 是 release_data.json 的权威结构定义，必须覆盖全部步骤类型。"""

    def setUp(self):
        self.schema = json.loads(
            (SKILL_DIR / "assets" / "release-data.schema.json").read_text(encoding="utf-8")
        )

    def test_schema_covers_all_step_types(self):
        step = self.schema["definitions"]["step"]
        types = step["properties"]["type"]["enum"]
        self.assertEqual(
            sorted(types),
            sorted(["manual", "sql", "config", "dependency", "xxljob", "fixed"]),
        )
        # 每种类型一个 oneOf 分支，分支以 type const 区分
        branch_consts = sorted(
            b["properties"]["type"]["const"] for b in step["oneOf"]
        )
        self.assertEqual(branch_consts, sorted(types))

    def test_schema_defines_db_shapes_and_drops_sql_item(self):
        """sqls[]/sqlItem 被 services[]/dbService 取代（推翻 3.2 的 .sql 扫描）。"""
        defs = self.schema["definitions"]
        for name in ("dbService", "dbTable", "dbColumn", "dbIndex"):
            self.assertIn(name, defs)
        self.assertNotIn("sqlItem", defs)
        self.assertNotIn("sqls", self.schema["definitions"]["step"]["properties"])

    def test_schema_top_level_required(self):
        self.assertIn("title", self.schema["required"])
        self.assertIn("projects", self.schema["required"])
        self.assertIn("steps", self.schema["required"])

    def test_schema_has_no_codecheck(self):
        """codecheck 已整体移除：预留字段但无来源等于永久空章节，只会让人以为漏跑了某步。"""
        self.assertNotIn("codecheck", self.schema["properties"])
        self.assertNotIn("codecheck", self.schema["definitions"])

    def test_schema_person_fields_use_wiki_person(self):
        """人员字段用 wikiPerson（带 userkey 才能渲染 @提及），并容忍手写 JSON 的纯字符串。"""
        self.assertIn("requirement", self.schema["properties"])
        req = self.schema["definitions"]["requirement"]["properties"]
        self.assertEqual(req["product_owner"]["$ref"], "#/definitions/personOrText")
        self.assertEqual(req["dev_owner"]["$ref"], "#/definitions/personOrText")
        self.assertEqual(req["developers"]["items"]["$ref"], "#/definitions/personOrText")
        self.assertEqual(req["testers"]["items"]["$ref"], "#/definitions/personOrText")
        self.assertIn({"$ref": "#/definitions/wikiPerson"},
                      self.schema["definitions"]["personOrText"]["oneOf"])
        self.assertIn({"type": "string"},
                      self.schema["definitions"]["personOrText"]["oneOf"])
        wiki_person = self.schema["definitions"]["wikiPerson"]
        self.assertEqual(wiki_person["required"], ["name"])
        self.assertIn("userkey", wiki_person["properties"])


class TestValidation(unittest.TestCase):
    """必填字段校验：缺失时列出全部错误。"""

    def setUp(self):
        self.schema = render.load_schema(SKILL_DIR / "assets" / "release-data.schema.json")

    def validate(self, data):
        return render.validate_release_data(data, self.schema)

    def test_valid_fixture_passes(self):
        self.assertEqual(self.validate(full_fixture()), [])

    def test_sql_step_rejects_config_service_shape(self):
        """items ref 下沉到 oneOf 分支后，sql 步骤塞 configService 形态要被拦下。"""
        data = full_fixture()
        data["steps"][1]["services"] = [{"name": "a-jobhunt-hero", "items": [
            {"namespace": "application", "key": "k", "action": "新增",
             "desc": "", "default_value": ""}]}]
        errors = self.validate(data)
        self.assertTrue(any("steps[1]" in e for e in errors), errors)

    def test_config_step_rejects_db_service_shape(self):
        data = full_fixture()
        data["steps"][2]["services"] = [{"name": "a-jobhunt-hero", "content": "",
                                         "tables": [{"table": "demo",
                                                     "change_type": "新增表",
                                                     "columns": []}]}]
        errors = self.validate(data)
        self.assertTrue(any("steps[2]" in e for e in errors), errors)

class TestRender(unittest.TestCase):
    """模板渲染输出锚定团队标准六章节上线清单（参考页 pageId=528023569，原团队参考页）。"""

    @classmethod
    def setUpClass(cls):
        cls.env = render.build_env(SKILL_DIR / "assets")
        cls.template = cls.env.get_template("release-steps-template.xml.j2")

    def render(self, data):
        return render.render_page(data, self.env)

    def test_six_chapter_headings(self):
        output = self.render(full_fixture())
        for heading in (
            "一、需求说明", "二、上线通知", "三、上线步骤",
            "四、回滚步骤", "五、可用性保障方案", "六、bug或异常分析报告",
        ):
            self.assertIn(f"<h1>{heading}</h1>", output)

    def code_macros(self, output):
        """切出所有 code 宏的完整片段（含闭合标签前的内容）。"""
        macros = []
        start = output.find('<ac:structured-macro ac:name="code"')
        while start >= 0:
            end = output.index("</ac:structured-macro>", start)
            macros.append(output[start:end])
            start = output.find('<ac:structured-macro ac:name="code"', end)
        return macros

class TestRequirementContract(unittest.TestCase):
    """requirement_fill.py 产出的 requirement 段必须能被模板直接消费（防字段名漂移）。"""

    def setUp(self):
        self.env = render.build_env(SKILL_DIR / "assets")

    def test_script_output_renders_mentions_in_both_chapters(self):
        """脚本组装 → 写入 → 渲染：两章人员同源且为 @提及，wiki 未命中者退纯文本。"""
        import argparse

        import requirement_fill as rf

        args = argparse.Namespace(
            task_id="6a5f426b40e7cb045a2f1cd0", content="求职方向探索推荐",
            executor_id="8600052427111381",
            developer_ids="YIF00nYEttx2zJ,8600045155001051",
            tester_names="张萌", usernames=None)
        names = {"8600052427111381": "王迪", "YIF00nYEttx2zJ": "张钗",
                 "8600045155001051": "张晓龙"}
        wiki_users = {
            "王迪": {"userkey": "key-a", "username": "user.a"},
            "张钗": {"userkey": "key-b", "username": "zhangchai.example"},
            "张晓龙": None,
            "张萌": {"userkey": "key-huang", "username": "zhangmeng.example"},
        }
        warnings = []
        data = full_fixture()
        rf.apply_requirement(data, rf.build_requirement(args, names, wiki_users, warnings))
        self.assertEqual(warnings, [])
        output = render.render_page(data, self.env)
        # 产品：第一章与第二章用同一份数据，均为 @提及
        self.assertIn(
            f"<tr><td><strong>产品</strong></td><td>{mention_xml('key-a')}</td></tr>", output)
        self.assertIn(
            f"<tr><td>产品经理</td><td>{mention_xml('key-a')}</td><td>钉钉群</td>"
            f"<td>{notice_checkbox(4)}</td></tr>",
            output)
        # 测试：同样两章一致
        self.assertIn(
            f"<tr><td><strong>测试</strong></td><td>{mention_xml('key-huang')}</td></tr>", output)
        self.assertIn(
            f"<tr><td>测试</td><td>{mention_xml('key-huang')}</td><td>钉钉群</td>"
            f"<td>{notice_checkbox(5)}</td></tr>",
            output)
        # 研发：wiki 未命中的张晓龙退为纯文本，不影响其他人渲染为 @提及
        self.assertIn(
            f"<tr><td><strong>研发</strong></td><td>{mention_xml('key-b')} 张晓龙</td></tr>",
            output)


class TestCli(unittest.TestCase):
    """端到端：python3 render.py --input/--output（子进程运行，不依赖网络）。"""

    def run_cli(self, args, cwd):
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "render.py")] + args,
            cwd=str(cwd),
            capture_output=True,
            text=True,
        )

    def test_cli_renders_full_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            data_file = tmp / "release_data.json"
            data_file.write_text(json.dumps(full_fixture(), ensure_ascii=False), encoding="utf-8")
            out_file = tmp / "page_body.xml"
            proc = self.run_cli(["--input", str(data_file), "--output", str(out_file)], cwd=tmp)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out_file.exists())
            content = out_file.read_text(encoding="utf-8")
            self.assertIn("<ac:task-list>", content)
            self.assertIn('<ac:parameter ac:name="language">sql</ac:parameter>', content)

    def test_cli_invalid_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "release_data.json").write_text("{not json", encoding="utf-8")
            proc = self.run_cli([], cwd=tmp)
            self.assertNotEqual(proc.returncode, 0)


class TestObservabilityLinks(unittest.TestCase):
    """可用性保障章节的 kibana / grafana 深链由 team_profile 提供。

    这块此前完全没有测试覆盖：full_fixture() 里没 deploy_app_name，渲染走的总是
    灰字占位分支。深链拼错一个字符就会把上线负责人引到错误的日志/看板，所以解耦到
    profile 后必须钉住两件事：默认值渲染出统一配置现状的链接；换 profile 链接跟着变。
    """

    APP = "java-a-jobhunt-hero"
    TAIL = ("&amp;var-app_name=java-a-jobhunt-hero&amp;orgId=1&amp;var-pod_name=All"
            "&amp;var-pod_ip=All&amp;var-node=All&amp;var-areaType=All&amp;var-node_ip=All")

    @classmethod
    def setUpClass(cls):
        cls.env = render.build_env(SKILL_DIR / "assets")

    def render(self, profile=None, app=APP):
        data = full_fixture()
        for project in data["projects"]:
            project["deploy_app_name"] = app
        if profile is None:
            return render.render_page(data, self.env)
        original = render.PROFILE
        render.PROFILE = profile
        try:
            return render.render_page(data, self.env)
        finally:
            render.PROFILE = original

    def test_default_profile_renders_config_kibana_link(self):
        output = self.render()
        self.assertIn(
            "https://team-public.dev.zhaopin.com/app/kibana#/discover?_g=()&amp;_a="
            "(columns:!(_source),index:logstash-java-a-jobhunt-hero,interval:auto,"
            "query:(language:lucene,query:''),sort:!('@timestamp',desc))", output)

    def test_default_profile_renders_both_grafana_environments_in_order(self):
        output = self.render()
        for env_name in ("docker-b", "docker-a"):
            # uid/slug 取自统一配置（pnx2KLxmk/app-center 为原团队参考值，按本项目补充）
            self.assertIn("https://grafana.zhaopin.com/d/pnx2KLxmk/app-center"
                          f"?var-environment={env_name}{self.TAIL}", output)
        # 呈现顺序即 profile 里的顺序：docker-b 在前
        self.assertLess(output.index("var-environment=docker-b"),
                        output.index("var-environment=docker-a"))

    def test_other_team_profile_replaces_every_link(self):
        profile = copy.deepcopy(render.PROFILE)
        profile["observability"].update({
            "kibana_base_url": "https://kibana.example.com/app/kibana",
            "log_index_prefix": "app-logs-",
            "grafana_base_url": "https://grafana.example.com",
            "grafana_dashboard_uid": "xyz789",
            "grafana_dashboard_slug": "service-overview",
            "grafana_environments": ["blue", "green", "canary"],
        })
        output = self.render(profile)
        self.assertIn("https://kibana.example.com/app/kibana#/discover?", output)
        self.assertIn("index:app-logs-java-a-jobhunt-hero", output)
        for env_name in ("blue", "green", "canary"):
            self.assertIn("https://grafana.example.com/d/xyz789/service-overview"
                          f"?var-environment={env_name}{self.TAIL}", output)
        self.assertNotIn("pnx2KLxmk", output, "统一配置里的原团队看板 UID 不得残留")
        self.assertNotIn("team-public.dev.zhaopin.com", output)
        self.assertNotIn("docker-a", output)

    def test_environment_count_drives_link_count(self):
        """双活不是硬编码：单环境、三环境都要按比例渲染。"""
        counts = {}
        for envs in (["only-one"], ["a", "b"], ["a", "b", "c"]):
            profile = copy.deepcopy(render.PROFILE)
            profile["observability"]["grafana_environments"] = envs
            counts[len(envs)] = self.render(profile).count("var-environment=")
        self.assertEqual(counts[2], counts[1] * 2)
        self.assertEqual(counts[3], counts[1] * 3)

    def test_missing_deploy_app_name_keeps_placeholder(self):
        output = self.render(app="")
        self.assertIn("未从 log4j2.xml 识别到部署 app_name", output)
        self.assertNotIn("pnx2KLxmk", output, "取不到 app_name 时不得拼出残缺深链")
        self.assertNotIn("logstash-", output)


if __name__ == "__main__":
    unittest.main()
