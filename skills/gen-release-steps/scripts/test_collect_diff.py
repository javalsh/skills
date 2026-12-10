#!/usr/bin/env python3
"""collect_diff.py 单元测试：本地 git diff + 四类准备项提取。

git 层全部使用 FakeRunner mock，严禁调用真实远端或在真实仓库执行写操作。
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "collect_diff", SCRIPT_DIR / "collect_diff.py")
cd = importlib.util.module_from_spec(spec)
sys.modules["collect_diff"] = cd
spec.loader.exec_module(cd)

OrigGitRepo = cd.GitRepo  # TestMainEndToEnd 替换后用于还原


def make_diff(new_path, diff_text, new_file=False, deleted_file=False, old_path=None):
    return {"old_path": old_path or new_path, "new_path": new_path,
            "new_file": new_file, "deleted_file": deleted_file, "diff": diff_text}


def make_args(**overrides):
    defaults = {"source": "feat/x", "target": None, "output": None}
    defaults.update(overrides)

    class Args:
        pass

    args = Args()
    for key, value in defaults.items():
        setattr(args, key, value)
    return args


class FakeRunner:
    """git 命令替身：按命令元组查表返回（returncode, stdout, stderr）。"""

    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def __call__(self, args):
        self.calls.append(tuple(args))
        key = tuple(args)
        for pattern, result in self.responses.items():
            if tuple(pattern) == key[:len(pattern)]:
                return _Result(*result)
        return _Result(1, "", f"unhandled: {args}")


class _Result:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class TempCwdTestCase(unittest.TestCase):
    """在临时目录中运行（模拟工程根目录）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="grs-test-"))
        self._old_cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self._old_cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)


# ─────────────────────────────────────────────
# 入参校验
# ─────────────────────────────────────────────

class TestValidation(unittest.TestCase):
    def test_missing_source(self):
        errors = cd.validate_args(make_args(source=None))
        self.assertTrue(any("--source 必填" in e for e in errors))

# ─────────────────────────────────────────────
# GitRepo 与 build_diffs
# ─────────────────────────────────────────────

class TestGitRepo(unittest.TestCase):
    def ok_repo(self, extra=None):
        responses = {
            ("rev-parse", "--is-inside-work-tree"): (0, "true\n", ""),
            ("status", "--porcelain"): (0, "", ""),
            ("fetch", "origin"): (0, "", ""),
            ("rev-parse", "--verify", "--quiet", "origin/master"): (0, "abc", ""),
            ("rev-parse", "--verify", "--quiet", "origin/feat/x"): (0, "def", ""),
        }
        if extra:
            responses.update(extra)
        return cd.GitRepo(Path("/tmp/x"), runner=FakeRunner(responses))

    def test_preflight_ok(self):
        repo = self.ok_repo()
        errors, base, head = repo.preflight("feat/x", "origin/master")
        self.assertEqual(errors, [])
        self.assertEqual(base, "origin/master")
        self.assertEqual(head, "origin/feat/x")

class TestBuildDiffs(unittest.TestCase):
    def test_new_file_diff_hydration(self):
        """新增文件 git diff 为空时经 git show 补全文 + 行。"""
        repo = cd.GitRepo(Path("/tmp/x"), runner=FakeRunner({
            ("diff", "--name-status", "base", "head"): (0, "A\tsrc/New.java\n", ""),
            ("diff", "base", "head", "--", "src/New.java"): (0, "", ""),
            ("show", "head:src/New.java"): (0, '@Value("${new.key}")\nclass C {}\n', ""),
        }))
        diffs = cd.build_diffs(repo, "base", "head")
        self.assertEqual(len(diffs), 1)
        self.assertTrue(diffs[0]["new_file"])
        self.assertIn('+@Value("${new.key}")', diffs[0]["diff"])

# ─────────────────────────────────────────────
# diff 文本工具
# ─────────────────────────────────────────────

class TestDiffTextTools(unittest.TestCase):
    DIFF = ("--- a/A.java\n+++ b/A.java\n@@ -1,3 +1,3 @@\n"
            " ctx\n-old.line\n+new.line\n")

    def test_added_lines(self):
        self.assertEqual(cd.added_lines(self.DIFF), ["new.line"])

# ─────────────────────────────────────────────
# 数据库表结构提取（Entity 反查，不扫描 .sql）
# ─────────────────────────────────────────────

NEW_ENTITY = '''package com.zhaopin.a.jobhunt.repository.model;

import javax.persistence.Column;
import javax.persistence.Id;
import javax.persistence.Table;
import javax.persistence.Transient;

/**
 * 求职方向推荐流水
 */
@Table(name = "public.job_direction_recommend")
public class JobDirectionRecommend {

    /**
     * 主键id
     */
    @Id
    @GeneratedValue(strategy = GenerationType.IDENTITY)
    private Long id;

    /**
     * 求职方向推荐简历id
     */
    @Column(name = "direction_resume_id")
    private Long quickPushResumeId;

    /**
     * 发送短信手机号快照
     */
    private String mobile;

    /**
     * MOT业务消息唯一id
     */
    @Column(name = "mot_business_message_id")
    private String motBusinessMessageId;

    private static final long serialVersionUID = 1L;

    @Transient
    private String notAColumn;

    public Long getId() {
        return id;
    }
}
'''

ENTITY_PATH = ("jobhunt/src/main/java/com/zhaopin/a/jobhunt/repository/model/"
               "JobDirectionRecommend.java")


def plus(text):
    """把源码整块变成新增行差异（new_file 的 diff 文本形态）。"""
    return "".join(f"+{line}\n" for line in text.splitlines())


def entity_diff(text=NEW_ENTITY, path=ENTITY_PATH):
    return make_diff(path, plus(text), new_file=True)


class TestEntityExtraction(unittest.TestCase):
    """新增 Entity 文件 → 新增表（收录全部实例字段）。"""

    def tables(self, diffs, read_source=None):
        return cd.extract_db_tables(diffs, read_source=read_source)[0]

    def test_new_entity_file_yields_new_table(self):
        tables = self.tables([entity_diff()])
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["change_type"], "新增表")
        self.assertEqual(tables[0]["table"], "job_direction_recommend")

    def test_schema_prefix_stripped_from_table_name(self):
        """实测 @Table(name = "public.job_direction_recommend")：前缀须剥离。"""
        table = self.tables([entity_diff()])[0]
        self.assertEqual(table["schema"], "public")
        self.assertNotIn(".", table["table"])

    def test_table_without_schema_defaults_to_public(self):
        src = NEW_ENTITY.replace('name = "public.job_direction_recommend"',
                                 'name = "job_direction_recommend"')
        table = self.tables([entity_diff(text=src)])[0]
        self.assertEqual((table["schema"], table["table"]),
                         ("public", "job_direction_recommend"))

    def test_java_type_is_clue_only_never_a_pg_type(self):
        """红线：本地阶段绝不按 Java 类型猜 PG 类型，骨架里连 pg_type 键都不出现。"""
        table = self.tables([entity_diff()])[0]
        cols = {c["name"]: c for c in table["columns"]}
        self.assertEqual(cols["mobile"]["java_type"], "String")
        self.assertNotIn("pg_type", cols["mobile"])
        self.assertNotIn("pg_type", json.dumps(table, ensure_ascii=False))

    def test_sql_file_never_produces_table(self):
        """防回流（推翻 3.2）：差异里有 .sql 文件也不再产出数据库变更条目。"""
        diffs = [make_diff("db/V53.3__create_table.sql",
                           "+CREATE TABLE t (id INT);\n+INSERT INTO t VALUES (1);\n",
                           new_file=True),
                 make_diff("db/gone.sql", "", deleted_file=True)]
        self.assertEqual(cd.extract_db_tables(diffs), ([], []))

# 修改型 Entity 的 diff：order_tag 只是挪了位置（-/+ 双现），source 被删除，
# open_recommend_status / open_external_recommend 才是真新增
CHANGED_DIFF = '''@@ -20,10 +20,18 @@
     private String remark;
-    @Column(name = "order_tag")
-    private String orderTag;
     @Column(name = "status")
     private Integer status;
+    @Column(name = "order_tag")
+    private String orderTag;
+    /**
+     * 开放外部推荐状态 0:未开放 1:待开放
+     */
+    @Column(name = "open_recommend_status")
+    private Integer openRecommendStatus;
+    @Column(name = "open_external_recommend")
+    private Integer openExternalRecommend;
-    @Column(name = "source")
-    private Integer source;
'''

CHANGED_PATH = ("jobhunt/src/main/java/com/zhaopin/a/jobhunt/repository/model/"
                "JobDirectionPreference.java")
CHANGED_ENTITY = ('@Table(name = "public.job_direction_preference")\n'
                  "public class JobDirectionPreference {\n}\n")


class TestChangedEntityExtraction(unittest.TestCase):
    """修改型 Entity → 改表新增列（只认 @Column 锚定的新增字段）。"""

    def extract(self, diff_text=CHANGED_DIFF, read_source=None, path=CHANGED_PATH):
        """返回 (tables, pending) 全量结果。"""
        return cd.extract_db_tables(
            [make_diff(path, diff_text)],
            read_source=read_source if read_source is not None
            else (lambda p: CHANGED_ENTITY))

    def tables(self, diff_text=CHANGED_DIFF, read_source=None, path=CHANGED_PATH):
        return self.extract(diff_text, read_source, path)[0]

    def table(self, diff_text=CHANGED_DIFF, read_source=None, path=CHANGED_PATH):
        return self.tables(diff_text, read_source, path)[0]

    def test_only_added_column_anchored_fields_collected(self):
        table = self.table()
        self.assertEqual(table["change_type"], "改表新增列")
        self.assertEqual(table["table"], "job_direction_preference")
        self.assertEqual([c["name"] for c in table["columns"]],
                         ["open_recommend_status", "open_external_recommend"])

    def test_unreadable_source_reports_pending_not_guessed(self):
        """读不到 @Table 就交人工：绝不猜表名（猜错表名 = 生产事故）。"""
        tables, pending = self.extract(read_source=lambda p: "")
        self.assertEqual(tables, [])
        self.assertEqual(len(pending), 1)
        self.assertIn(CHANGED_PATH, pending[0])
        self.assertIn("人工核对", pending[0])

    def test_read_source_exception_degrades_to_pending(self):
        def boom(path):
            raise RuntimeError("git show failed")

        tables, pending = self.extract(read_source=boom)
        self.assertEqual(tables, [])
        self.assertEqual(len(pending), 1)

# ─────────────────────────────────────────────
# Apollo 配置提取（含引用变更扫描）
# ─────────────────────────────────────────────

class TestApolloExtraction(unittest.TestCase):
    def test_added_only(self):
        diffs = [make_diff("src/A.java", '+    @Value("${new.key:7}")\n', new_file=True)]
        items, pending = cd.extract_apollo(diffs, "svc")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["action"], "新增")
        self.assertEqual(items[0]["key"], "new.key")
        self.assertEqual(items[0]["namespace"], "application")
        self.assertEqual(items[0]["default_value"], "7")  # 提取代码默认值
        self.assertEqual(pending, [])

# ─────────────────────────────────
# 配置说明（desc）自动提取：@Value 上方注释首行
# ─────────────────────────────────

class TestConfigDescExtraction(unittest.TestCase):
    SOURCE = """\
public class CommonConfig {
    /**
     * 求职方向数据权限配置
     * 求职方向推荐数据权限范围，方向探索数据权限范围
     */
    @Value("${jobhunt.direction.data.permission:}")
    private String jobhuntDirectionDataPermission;

    // 求职方向统计是否包含已探索方向开关
    @Value("${jobhunt.direction.include.explore.switch:true}")
    private boolean includeSwitch;

    /**
     * 上传发票测试记录ID列表
     * <p>
     * 配置示例：upload.invoice.test.bill.ids=123,456
     */
    @ApiModelProperty("跳过识别")
    @Value("${upload.invoice.test.bill.ids:}")
    private String testBillIds;

    @Value("${no.comment.key:1}")
    private Integer noComment;
}
"""

    def test_extracts_first_javadoc_line_only(self):
        """多行 Javadoc 只取首行正文，保证说明列简洁。"""
        descs = cd.extract_config_descs(self.SOURCE)
        self.assertEqual(descs["jobhunt.direction.data.permission"], "求职方向数据权限配置")

    def test_source_read_failure_degrades_to_diff_lines(self):
        """read_source 抛异常时降级用 diff 行提取，不中断流程。"""
        diff = ('+    // 开关说明\n'
                '+    @Value("${some.switch:false}")\n')

        def boom(path):
            raise OSError("git show failed")

        items, _ = cd.extract_apollo([make_diff("src/A.java", diff, new_file=True)],
                                     "svc", read_source=boom)
        self.assertEqual(items[0]["desc"], "开关说明")


# ─────────────────────────────────────────────
# 服务名解析
# ─────────────────────────────────────────────

class TestServiceName(TempCwdTestCase):
    def test_app_properties(self):
        meta = self.tmp / "app" / "src" / "main" / "resources" / "META-INF"
        meta.mkdir(parents=True)
        (meta / "app.properties").write_text("app.id=a-jobhunt-hero\n")
        self.assertEqual(cd.resolve_service_name(self.tmp), "a-jobhunt-hero")

class TestProjectName(TempCwdTestCase):
    def test_settings_gradle(self):
        """项目名取 rootProject.name（部署名），与 Apollo appId 解析链路独立。"""
        (self.tmp / "settings.gradle").write_text("rootProject.name = 'java-a-jobhunt-hero'\n")
        env = self.tmp / "jobhunt" / "env" / "prodDocker"
        env.mkdir(parents=True)
        (env / "application.yml").write_text("app:\n  id: a-jobhunt-hero\n")
        self.assertEqual(cd.resolve_project_name(self.tmp), "java-a-jobhunt-hero")
        self.assertEqual(cd.resolve_service_name(self.tmp), "a-jobhunt-hero")

class TestDeployAppName(TempCwdTestCase):
    def _write_log4j2(self, rel_dir, app):
        d = self.tmp
        for part in rel_dir.split("/"):
            d = d / part
        d.mkdir(parents=True, exist_ok=True)
        (d / "log4j2.xml").write_text(
            '<Configuration><Properties>'
            f'<property name="logPath">/data/logs/{app}</property>'
            f'<property name="logFile">{app}-info</property>'
            '</Properties></Configuration>\n')

    def test_logpath_basename(self):
        """log4j2.xml logPath 末段即部署 app_name（kibana index / grafana var-app_name）。"""
        self._write_log4j2("jobhunt/env/prodDocker", "java-a-jobhunt-hero")
        self.assertEqual(cd.resolve_deploy_app_name(self.tmp), "java-a-jobhunt-hero")

# ─────────────────────────────────────────────
# 上游依赖提取
# ─────────────────────────────────────────────

def pom_diff(old_version, new_version, artifact="user-api"):
    return (
        "@@ -1,5 +1,5 @@\n"
        "     <dependency>\n"
        "         <groupId>com.zhaopin</groupId>\n"
        f"         <artifactId>{artifact}</artifactId>\n"
        f"-        <version>{old_version}</version>\n"
        f"+        <version>{new_version}</version>\n"
        "     </dependency>\n")


class TestDependencyExtraction(TempCwdTestCase):
    def test_version_bump(self):
        (self.tmp / "pom.xml").write_text(
            "<project><groupId>com.jobhunt</groupId></project>")
        deps = cd.extract_deps([make_diff("pom.xml", pom_diff("1.0.0", "1.1.0"))],
                               cd.read_project_group_id(self.tmp))
        self.assertEqual(deps, [{"group_id": "com.zhaopin", "artifact_id": "user-api",
                                 "old": "1.0.0", "new": "1.1.0"}])

# ─────────────────────────────────────────────
# XXL-JOB 提取
# ─────────────────────────────────────────────

class TestJobExtraction(TempCwdTestCase):
    def test_new_job(self):
        diff = '+@JobHandler("syncOrderJob")\n+public class SyncJob {}\n'
        diffs = [make_diff("app/src/main/java/com/zhaopin/x/SyncJob.java", diff,
                           new_file=True)]
        jobs = cd.extract_jobs(diffs, "java-x", False)
        self.assertEqual(jobs, [{"handler": "syncOrderJob",
                                 "class": "com.zhaopin.x.SyncJob",
                                 "desc": "",
                                 "app_name": "java-x", "cron": "",
                                 "executor_register": False}])

    def test_job_source_read_failure_degrades_to_empty_desc(self):
        """read_source 抛异常且 diff 行无注释时降级为空 desc，不中断流程。"""
        diffs = [make_diff("app/src/main/java/com/zhaopin/x/SyncJob.java",
                           '+@JobHandler("syncOrderJob")\n', new_file=True)]

        def boom(path):
            raise OSError("git show failed")

        jobs = cd.extract_jobs(diffs, "java-x", False, read_source=boom)
        self.assertEqual(jobs[0]["handler"], "syncOrderJob")
        self.assertEqual(jobs[0]["desc"], "")

# ─────────────────────────────────────────────
# 骨架与 AI 提示
# ─────────────────────────────────────────────

class TestSkeleton(unittest.TestCase):
    def test_projects_info_and_order(self):
        data = cd.build_release_data("feat/x", "origin/master", "java-x", "x-app",
                                     [], [], [], [])
        self.assertEqual(data["title"], "master 上线步骤")
        self.assertEqual(data["projects"], [{"service": "java-x", "app_id": "x-app",
                                             "deploy_app_name": "",
                                             "source_branch": "feat/x",
                                             "target_branch": "origin/master"}])

class TestAiHints(unittest.TestCase):
    def data_with_config(self, action, change_evidence=None):
        item = {"namespace": "common", "key": "k1", "action": action, "desc": "", "default_value": ""}
        if change_evidence:
            item["change_evidence"] = change_evidence
        return {"title": "t", "projects": [{"service": "java-x", "app_id": "svc"}],
                "steps": [{"order": 1, "type": "config", "title": "配置",
                           "services": [{"name": "svc", "items": [item]}]}]}

    def _capture(self, data, pending=None):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            cd.print_ai_hints(data, pending or [])
        return buf.getvalue()

    def test_inferred_modify_hint(self):
        out = self._capture(self.data_with_config("推测修改", "old → new"))
        self.assertIn("[推测修改项]", out)
        self.assertIn("old → new", out)

    def test_hints_never_instruct_to_ask_user(self):
        """零提问：控制台提示只陈述默认动作，不得命令 AI 去问用户。"""
        out = self._capture(self.data_with_config("推测修改", "old → new"),
                            pending=["src/A.java: 无法判定归属"])
        for forbidden in ("向用户", "追问", "询问", "逐项确认", "逐项核对"):
            self.assertNotIn(forbidden, out)

    def data_with_db(self, change_type="改表新增列"):
        return {"title": "t", "projects": [{"service": "java-x", "app_id": "svc"}],
                "steps": [{"order": 1, "type": "sql", "title": "数据库表结构、基础数据sql",
                           "services": [{"name": "svc", "content": "", "tables": [
                               {"table": "job_direction_preference", "schema": "public",
                                "change_type": change_type,
                                "source_entity": "com.x.model.JobDirectionPreference",
                                "columns": [{"name": "open_recommend_status",
                                             "java_type": "Integer", "comment": "",
                                             "primary_key": False}]}]}]}]}

    def test_db_change_hint_never_instructs_to_ask_user(self):
        out = self._capture(self.data_with_db())
        for forbidden in ("向用户", "追问", "询问", "逐项确认", "逐项核对"):
            self.assertNotIn(forbidden, out)

# ─────────────────────────────────────────────
# 主流程端到端（GitRepo 替身）
# ─────────────────────────────────────────────

class TestMainEndToEnd(TempCwdTestCase):
    def ok_runner(self):
        # db/init.sql 保留在差异里：本轮已推翻「扫描 .sql」，它必须不产生任何条目
        return FakeRunner({
            ("rev-parse", "--is-inside-work-tree"): (0, "true\n", ""),
            ("status", "--porcelain"): (0, "", ""),
            ("fetch", "origin"): (0, "", ""),
            ("rev-parse", "--verify", "--quiet", "origin/master"): (0, "a", ""),
            ("rev-parse", "--verify", "--quiet", "origin/feat/x"): (0, "b", ""),
            ("diff", "--name-status", "origin/master", "origin/feat/x"):
                (0, f"A\tdb/init.sql\nA\tsrc/A.java\nA\t{ENTITY_PATH}\n", ""),
            ("diff", "origin/master", "origin/feat/x", "--", "db/init.sql"):
                (0, "+CREATE TABLE t (id INT);\n", ""),
            ("diff", "origin/master", "origin/feat/x", "--", "src/A.java"):
                (0, '+@Value("${new.key:1}")\n+@JobHandler("demoJob")\n', ""),
            ("diff", "origin/master", "origin/feat/x", "--", ENTITY_PATH):
                (0, plus(NEW_ENTITY), ""),
            ("show", "origin/feat/x:db/init.sql"): (0, "CREATE TABLE t (id INT);\n", ""),
            ("show", "origin/feat/x:src/A.java"):
                (0, '@Value("${new.key:1}")\n@JobHandler("demoJob")\n', ""),
            ("show", f"origin/feat/x:{ENTITY_PATH}"): (0, NEW_ENTITY, ""),
        })

    def run_main(self, runner=None):
        """跑一次 main，返回 (数据文件内容, 控制台输出)。"""
        import io
        from contextlib import redirect_stdout
        repo = cd.GitRepo(self.tmp, runner=runner or self.ok_runner())
        cd.GitRepo = lambda cwd: repo
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                cd.main(["--source", "feat/x"])
        finally:
            cd.GitRepo = OrigGitRepo
        out_file = self.tmp / "release_data.json"
        self.assertTrue(out_file.is_file())
        return json.loads(out_file.read_text(encoding="utf-8")), buf.getvalue()

    def test_main_generates_release_data(self):
        data, console = self.run_main()
        types = [step["type"] for step in data["steps"]]
        self.assertIn("sql", types)
        self.assertIn("config", types)
        self.assertIn("xxljob", types)
        self.assertIn("feat/x → origin/master", console)
        self.assertIn("[零代码改动核对]", console)

    def test_main_never_ingests_sql_files(self):
        """防回流：差异里存在 db/init.sql，但它的内容与路径都不得进入数据文件。"""
        data, _ = self.run_main()
        blob = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("CREATE TABLE t (id INT)", blob)
        self.assertNotIn("init.sql", blob)
        self.assertNotIn("sqls", blob)

    def test_main_records_degraded_collect(self):
        """fetch 失败时状态转 partial 并带上告警原文，但仍正常产出数据文件（不阻塞）。"""
        runner = self.ok_runner()
        runner.responses[("fetch", "origin")] = (1, "", "offline")
        data, _ = self.run_main(runner=runner)
        collect = data["checks"]["collect"]
        self.assertEqual(collect["status"], "partial")
        self.assertEqual(collect["reasons"], ["fetch_failed"])
        self.assertTrue(any("fetch" in w for w in collect["warnings"]))


# ─────────────────────────────
# checks.collect：把提取阶段的降级留到报告里
# ─────────────────────────────

class TestCollectCheckResult(unittest.TestCase):
    def test_no_warning_is_ok(self):
        """干净跑完也要留记录：ok 证明这一步跑过且无降级。"""
        result = cd.build_check_result([], {"files": 3})
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["stats"], {"files": 3})

if __name__ == "__main__":
    unittest.main()
