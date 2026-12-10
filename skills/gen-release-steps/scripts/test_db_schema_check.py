#!/usr/bin/env python3
"""db_schema_check.py 单元测试：PRE 库（DBServe 通道）表结构核对 + 规范化 DDL 生成。

DBServe 客户端与 git 全部以替身注入，严禁发真实请求（真实端到端由 tasks.md 手工执行）。

覆盖：
- ztc-db-query 脚本路径解析：env 覆盖 > 安装后同级布局 > 仓库布局 > 全缺 → tool_missing；
- DbserveClient 子进程封装：只发 databases/tables/describe 三个子命令，stderr 分类
  （HTTP 401/403、API Key、SSO → auth_failed；网络错误及其他 → unreachable）；
- db_id 匹配：dbname 精确、dbname+domainname 双匹配优先、单一匹配容忍 domainname 不同、
  未命中或多义 → db_not_authorized；
- describe 输出映射：列按 ordinal_position 排序成 7 元组、column_comment、is_primary
  主键列、索引按 index_name 去重且排除主键索引、缺 index_definition 时按列名合成；
- 密码零泄露：告警、checks.db、release_data.json 中都不出现仓库配置里的密码值；
- 降级矩阵：no_db_config / tool_missing / db_not_authorized / unreachable /
  auth_failed / table_not_found / column_type_unresolved，均仅告警 + 退出码 0 +
  原因写 checks.db；
- 归一化三规则：BIGSERIAL 还原及其退回条件、indexdef 注入 IF NOT EXISTS /
  剥 schema 前缀 / 剥默认 USING btree、排除 *_pkey；
- DDL 组织顺序锚定参考页 pageId=508364057（原团队参考页，按本项目补充）：改表 ALTER + COMMENT ON COLUMN →
  新表 CREATE TABLE + COMMENT ON TABLE/COLUMN → 末尾集中 CREATE INDEX；
- 只填空缺、重跑幂等：content 已有非空值时不洗掉。

运行（纯标准库，不需要 ztc-db-query 真实存在）：
    python3 -B -m unittest discover -s scripts -p 'test_db_schema_check.py' -t scripts -v
"""

import importlib.util
import inspect
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "db_schema_check", SCRIPT_DIR / "db_schema_check.py")
dbs = importlib.util.module_from_spec(spec)
sys.modules["db_schema_check"] = dbs
spec.loader.exec_module(dbs)

OrigGitReader = dbs.GitReader          # main 级测试替换后用于还原
OrigFindScript = dbs.find_dbserve_script
OrigClient = dbs.DbserveClient

PASSWORD = "S3cr3t-Passw0rd"
DB_YML = f"""# 数据库属性配置
spring:
  datasource:
    driver-class-name: org.postgresql.Driver
    username: postgres
    password: spring-not-used
zhaopin:
  datasource:
    # 数据源分组定义
    groups:
    - # 分组名称
      name: jobhuntgroup
      # 分组对应的数据源列表
      data-sources: db1
      # 分组对应的默认数据源
      default-data-source: db1
    - # 分组名称
      name: zpdwgroup
      data-sources: zpdw
      default-data-source: zpdw

    db1:
#      url: jdbc:postgresql://172.17.202.201:1603/jobhunt_zhaopin
      url: jdbc:postgresql://172.17.230.12:5432/jobhunt_zhaopin
      driver-class-name: org.postgresql.Driver
      username: web_jobhunt_zhaopin_user
      password: {PASSWORD}
    zpdw:
      username: zpdw
      password: other-pw
      url: jdbc:postgresql://uat-pg-zpdw.idc:5432/zpdw

  mybatis:
    mapper-scanner:
      base-package: com.zhaopin
"""

CONFIG_PATH = "jobhunt/env/preDocker/application-database.yml"


# ─────────────────────────────────────────────
# 替身
# ─────────────────────────────────────────────

DB_ID = 1827185          # jobhunt_zhaopin（与 DB_YML 的 db1 对应）
ZPDW_DB_ID = 1827179     # zpdw（与 DB_YML 的 zpdw 对应）

DATABASES = [
    {"id": DB_ID, "dbname": "jobhunt_zhaopin", "alias_name": "求职侠",
     "domainname": "172.17.230.12", "dbtype": "postgresql", "dbversion": "14",
     "vip": "172.17.230.12"},
    {"id": ZPDW_DB_ID, "dbname": "zpdw", "alias_name": "数仓",
     "domainname": "uat-pg-zpdw.idc", "dbtype": "postgresql", "dbversion": "14",
     "vip": "10.0.0.9"},
]


def demo_columns():
    """describe 的 ColumnInfo 列表（字段名与取值形状都照 DBServe 真实返回：
    data_type 自带修饰符，char_max_length / numeric_precision 同时给值）。"""
    return [
        {"column_name": "id", "data_type": "bigint", "char_max_length": None,
         "numeric_precision": 64, "numeric_scale": 0, "is_nullable": "NO",
         "column_default": "nextval('demo_id_seq'::regclass)",
         "column_comment": "主键id", "ordinal_position": 1},
        {"column_name": "demo_name", "data_type": "character varying(256)",
         "char_max_length": 256, "numeric_precision": None, "numeric_scale": None,
         "is_nullable": "YES", "column_default": None,
         "column_comment": "名称", "ordinal_position": 2},
        {"column_name": "has_del", "data_type": "integer", "char_max_length": None,
         "numeric_precision": 32, "numeric_scale": 0, "is_nullable": "NO",
         "column_default": "0", "column_comment": "是否逻辑删除",
         "ordinal_position": 3},
    ]


def demo_indexes():
    """describe 的 IndexInfo 列表：每（索引,列）一条。

    index_definition 是「该列在索引里的表达式」而非整条 CREATE 语句——这是 DBServe
    的真实返回形状（如 job_direction_preference_direction_code_idx 的 index_definition
    就是 "direction_code"），把它当整条 DDL 用会把索引渲染成一个裸列名。
    """
    return [
        {"index_name": "demo_pkey", "column_name": "id", "is_unique": True,
         "is_primary": True, "index_method": "btree", "index_definition": "id"},
        {"index_name": "idx_demo_name", "column_name": "demo_name",
         "is_unique": False, "is_primary": False, "index_method": "btree",
         "index_definition": "demo_name"},
    ]


def demo_describe(columns=None, indexes=None):
    return [{"table_name": "public.demo", "schema": "public",
             "dbname": "jobhunt_zhaopin",
             "columns": demo_columns() if columns is None else columns,
             "indexes": demo_indexes() if indexes is None else indexes}]


def demo_tables():
    """tables 子命令输出：table_name 含 schema 前缀，带 table_comment。"""
    return [{"table_name": "public.demo", "schema": "public",
             "dbname": "jobhunt_zhaopin", "row_count": 42, "table_size": 8192,
             "table_comment": "示例表", "columns": [], "indexes": []}]


class FakeClient:
    """DbserveClient 替身：databases/tables/describe 三个方法，记录调用顺序。

    每个参数可以是现成数据，也可以是 callable（用于按 db_id 抛不同异常）。
    describe 默认只命中 (DB_ID, "public.demo")，tables 默认只命中 DB_ID，
    与「表在 db1 库」的真实场景一致。
    """

    def __init__(self, databases=None, tables=None, describe=None):
        self._databases = databases
        self._tables = tables
        self._describe = describe
        self.calls = []

    def databases(self):
        self.calls.append(("databases",))
        if self._databases is None:
            return [dict(d) for d in DATABASES]
        return self._databases() if callable(self._databases) else self._databases

    def tables(self, db_id):
        self.calls.append(("tables", db_id))
        if self._tables is None:
            return demo_tables() if db_id == DB_ID else []
        return self._tables(db_id) if callable(self._tables) else self._tables

    def describe(self, db_id, table):
        self.calls.append(("describe", db_id, table))
        if self._describe is None:
            return demo_describe() if (db_id, table) == (DB_ID, "public.demo") else []
        return self._describe(db_id, table) if callable(self._describe) else self._describe


class FakeProc:
    """subprocess.run 返回值替身。"""

    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


class FakeGitReader:
    """GitReader 替身：预置 ref 存在性、文件树与 git show 内容。"""

    def __init__(self, refs=None, tree=None, files=None):
        self.refs = dict(refs or {})
        self.tree = dict(tree or {})
        self.files = dict(files or {})
        self.calls = []

    def rev_exists(self, ref):
        self.calls.append(("rev_exists", ref))
        return self.refs.get(ref, False)

    def ls_tree(self, ref):
        self.calls.append(("ls_tree", ref))
        return list(self.tree.get(ref, []))

    def show(self, ref, path):
        self.calls.append(("show", ref, path))
        return self.files.get(f"{ref}:{path}", "")


def default_reader(yml=DB_YML, ref="origin/feat/x"):
    return FakeGitReader(
        refs={ref: True},
        tree={ref: [CONFIG_PATH, "jobhunt/pom.xml"]},
        files={f"{ref}:{CONFIG_PATH}": yml},
    )


def skeleton_table(table="demo", schema="public", change_type=None, columns=None):
    return {
        "table": table,
        "schema": schema,
        "change_type": change_type or dbs.NEW_TABLE,
        "source_entity": f"com.x.model.{table}",
        "columns": columns if columns is not None else [
            {"name": "id", "java_type": "Long", "comment": "", "primary_key": True},
            {"name": "demo_name", "java_type": "String", "comment": "名称",
             "primary_key": False},
            {"name": "has_del", "java_type": "Integer", "comment": "是否逻辑删除",
             "primary_key": False},
        ],
    }


def skeleton_data(*tables):
    return {
        "title": "master 上线步骤",
        "projects": [{"service": "java-x", "app_id": "x-app",
                      "source_branch": "feat/x", "target_branch": "origin/master"}],
        "steps": [
            {"order": 1, "type": "manual", "title": "数据库脚本", "content": "",
             "source": "user"},
            {"order": 2, "type": "sql", "title": "数据库表结构、基础数据sql",
             "services": [{"name": "x-app", "content": "", "tables": list(tables)}]},
            {"order": 3, "type": "fixed", "title": "代码上线"},
        ],
    }


class TempCwdTestCase(unittest.TestCase):
    """在临时目录中运行（模拟工程根目录）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="db-check-test-")).resolve()
        self._old_cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self._old_cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_data(self, data):
        path = self.tmp / "release_data.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def run_main(self, argv=None, reader=None, client=None, script_found=True):
        """跑一次 main，返回 (退出码, 数据文件内容, stdout, stderr, client)。"""
        self.write_data(skeleton_data(skeleton_table()))
        return self.run_main_on(reader=reader, client=client, argv=argv,
                                script_found=script_found)

    def run_main_on(self, reader=None, client=None, argv=None, script_found=True):
        dbs.GitReader = lambda repo, runner=None: (reader if reader is not None
                                                   else default_reader())
        dbs.find_dbserve_script = (lambda skill_root=None:
                                   self.tmp / "fake-dbserve.py" if script_found else None)
        used = client if client is not None else FakeClient()
        dbs.DbserveClient = lambda script, runner=None, timeout=None: used
        buf_out, buf_err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(buf_out), redirect_stderr(buf_err):
                code = dbs.main(argv or [])
        finally:
            dbs.GitReader = OrigGitReader
            dbs.find_dbserve_script = OrigFindScript
            dbs.DbserveClient = OrigClient
        data = json.loads((self.tmp / "release_data.json").read_text(encoding="utf-8"))
        return code, data, buf_out.getvalue(), buf_err.getvalue(), used


def make_pool(client=None, yml=DB_YML):
    return dbs.DbservePool(dbs.parse_datasources(yml), client or FakeClient())


# ─────────────────────────────────────────────
# yml 最小解析（不引入 YAML 依赖）
# ─────────────────────────────────────────────

class TestParseDatasources(unittest.TestCase):
    def test_parses_zhaopin_datasource_blocks(self):
        sources = dbs.parse_datasources(DB_YML)
        self.assertEqual([s["name"] for s in sources], ["db1", "zpdw"])

    def test_exposes_dbname_and_host_for_dbserve_matching(self):
        sources = dbs.parse_datasources(DB_YML)
        self.assertEqual(sources[0]["database"], "jobhunt_zhaopin")
        self.assertEqual(sources[0]["host"], "172.17.230.12")

    def test_accepts_url_without_explicit_port(self):
        # jobhunt 的 preDocker 写 jdbc:postgresql://pgdb-...zpidc.com/jobhunt_zhaopin_pre，
        # 不带端口；强制要 :port 会把主力数据源整块丢掉，只剩 zpdw 一个候选
        yml = DB_YML.replace("172.17.230.12:5432/jobhunt_zhaopin",
                             "pgdb-jobhunt-zhaopin-pre.zpidc.com/jobhunt_zhaopin_pre")
        sources = dbs.parse_datasources(yml)
        self.assertEqual([s["name"] for s in sources], ["db1", "zpdw"])
        self.assertEqual(sources[0]["database"], "jobhunt_zhaopin_pre")
        self.assertEqual(sources[0]["host"], "pgdb-jobhunt-zhaopin-pre.zpidc.com")

    def test_keeps_explicit_port_url_working(self):
        sources = dbs.parse_datasources(DB_YML)
        self.assertEqual(sources[1]["host"], "uat-pg-zpdw.idc")
        self.assertEqual(sources[1]["database"], "zpdw")

# ─────────────────────────────────────────────
# ztc-db-query 脚本路径解析（软依赖）
# ─────────────────────────────────────────────

class TestFindDbserveScript(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dbserve-path-")).resolve()
        self._env = os.environ.pop("ZTC_DB_QUERY_SCRIPT", None)

    def tearDown(self):
        if self._env is not None:
            os.environ["ZTC_DB_QUERY_SCRIPT"] = self._env
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_script(self, *parts):
        path = self.tmp.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/usr/bin/env python3\n", encoding="utf-8")
        return path

    def test_env_override_wins(self):
        override = self.make_script("custom", "dbserve.py")
        sibling = self.make_script("skills", "ztc-db-query", "scripts", "dbserve.py")
        root = self.tmp / "skills" / "gen-release-steps"
        root.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"ZTC_DB_QUERY_SCRIPT": str(override)}):
            self.assertEqual(dbs.find_dbserve_script(skill_root=root), override)
        self.assertTrue(sibling.exists())

    def test_env_override_pointing_nowhere_falls_through(self):
        sibling = self.make_script("skills", "ztc-db-query", "scripts", "dbserve.py")
        root = self.tmp / "skills" / "gen-release-steps"
        root.mkdir(parents=True)
        with mock.patch.dict(os.environ,
                             {"ZTC_DB_QUERY_SCRIPT": str(self.tmp / "nope.py")}):
            self.assertEqual(dbs.find_dbserve_script(skill_root=root), sibling)

    def test_sibling_layout_after_install(self):
        script = self.make_script("skills", "ztc-db-query", "scripts", "dbserve.py")
        root = self.tmp / "skills" / "gen-release-steps"
        root.mkdir(parents=True)
        self.assertEqual(dbs.find_dbserve_script(skill_root=root), script)

    def test_repo_layout(self):
        script = self.make_script("skills", "data", "ztc-db-query", "scripts",
                                  "dbserve.py")
        root = self.tmp / "skills" / "backend" / "gen-release-steps"
        root.mkdir(parents=True)
        self.assertEqual(dbs.find_dbserve_script(skill_root=root), script)

    def test_missing_everywhere_returns_none(self):
        root = self.tmp / "skills" / "gen-release-steps"
        root.mkdir(parents=True)
        self.assertIsNone(dbs.find_dbserve_script(skill_root=root))

# ─────────────────────────────────────────────
# DbserveClient：子进程封装与错误分类
# ─────────────────────────────────────────────

class TestDbserveClient(unittest.TestCase):
    SCRIPT = Path("/fake/ztc-db-query/scripts/dbserve.py")

    def client(self, proc):
        calls = []

        def runner(args, **kwargs):
            calls.append((args, kwargs))
            return proc

        return dbs.DbserveClient(self.SCRIPT, runner=runner, timeout=77), calls

    def test_subcommand_whitelist_is_metadata_only(self):
        """只允许三个元数据子命令：客户端层面发不出 query/validate 等可执行 SQL 的命令。"""
        self.assertEqual(set(dbs.DBSERVE_SUBCOMMANDS),
                         {"databases", "tables", "describe"})

    def test_databases_command_shape(self):
        client, calls = self.client(FakeProc(stdout="[]"))
        client.databases()
        args, kwargs = calls[0]
        self.assertEqual(args, [sys.executable, str(self.SCRIPT), "databases"])
        self.assertEqual(kwargs.get("timeout"), 77)
        self.assertTrue(kwargs.get("capture_output"))

    def test_tables_command_shape(self):
        client, calls = self.client(FakeProc(stdout="[]"))
        client.tables(DB_ID)
        args, _ = calls[0]
        self.assertEqual(args[2:], ["tables", "--db-id", str(DB_ID)])

    def test_describe_command_shape(self):
        client, calls = self.client(FakeProc(stdout="[]"))
        client.describe(DB_ID, "public.demo")
        args, _ = calls[0]
        self.assertEqual(args[2:], ["describe", "--db-id", str(DB_ID),
                                    "--table", "public.demo"])

    def test_every_command_uses_whitelisted_subcommand(self):
        client, calls = self.client(FakeProc(stdout="[]"))
        client.databases()
        client.tables(1)
        client.describe(1, "public.t")
        for args, _ in calls:
            self.assertIn(args[2], dbs.DBSERVE_SUBCOMMANDS)

    def test_parses_stdout_json(self):
        client, _ = self.client(FakeProc(stdout=json.dumps(DATABASES)))
        self.assertEqual(client.databases(), DATABASES)

    def classify(self, stderr, returncode=1):
        client, _ = self.client(FakeProc(returncode=returncode, stderr=stderr))
        with self.assertRaises(dbs.DbError) as ctx:
            client.databases()
        return ctx.exception.reason

    def test_http_401_is_auth_failed(self):
        self.assertEqual(self.classify("HTTP 401: unauthorized"), "auth_failed")

    def test_http_403_is_auth_failed(self):
        self.assertEqual(self.classify("HTTP 403: forbidden"), "auth_failed")

    def test_api_key_error_is_auth_failed(self):
        self.assertEqual(
            self.classify("未找到 DBServe API Key。请设置环境变量 DBSERVE_API_KEY"),
            "auth_failed")

    def test_sso_error_is_auth_failed(self):
        self.assertEqual(self.classify("SSO 会话过期，请重新登录"), "auth_failed")

    def test_network_error_is_unreachable(self):
        self.assertEqual(self.classify("网络错误: timed out（确认已连内网/VPN）"),
                         "unreachable")

    def test_unknown_error_is_unreachable(self):
        """归类不了算不可达（不猜认证问题），原文进 detail 供告警展示。"""
        self.assertEqual(self.classify("业务错误 code=500 msg=boom"), "unreachable")

    def test_broken_json_is_unreachable(self):
        client, _ = self.client(FakeProc(stdout="not json"))
        with self.assertRaises(dbs.DbError) as ctx:
            client.databases()
        self.assertEqual(ctx.exception.reason, "unreachable")

# ─────────────────────────────────────────────
# db_id 匹配（dbname 精确、双匹配优先、未命中/多义降级）
# ─────────────────────────────────────────────

class TestDbIdMatching(unittest.TestCase):
    def find_with(self, databases):
        client = FakeClient(databases=databases)
        pool = dbs.DbservePool(dbs.parse_datasources(DB_YML), client)
        return pool, client, pool.find_table("demo", "public")

    def test_dbname_exact_match(self):
        _pool, client, session = self.find_with(DATABASES)
        self.assertIsNotNone(session)
        self.assertIn(("tables", DB_ID), client.calls)

    def test_dbname_and_domainname_double_match_wins(self):
        databases = [
            {"id": 1, "dbname": "jobhunt_zhaopin", "domainname": "10.0.0.1"},
            {"id": DB_ID, "dbname": "jobhunt_zhaopin", "domainname": "172.17.230.12"},
        ]
        _pool, client, session = self.find_with(databases)
        self.assertIsNotNone(session)
        self.assertIn(("tables", DB_ID), client.calls)
        self.assertNotIn(("tables", 1), client.calls)

    def test_single_dbname_match_tolerates_domainname_mismatch(self):
        databases = [{"id": DB_ID, "dbname": "jobhunt_zhaopin",
                      "domainname": "10.9.9.9"}]
        _pool, _client, session = self.find_with(databases)
        self.assertIsNotNone(session)

    def test_dbname_absent_is_db_not_authorized(self):
        pool, _client, session = self.find_with(
            [{"id": 5, "dbname": "other_db", "domainname": "x"}])
        self.assertIsNone(session)
        self.assertEqual(pool.failures[0][1], "db_not_authorized")
        self.assertTrue(pool.all_dead(),
                        "一个库都没匹配上：一张表也没查过，属连接层失败")

    def test_ambiguous_dbname_without_domainname_match_is_db_not_authorized(self):
        databases = [
            {"id": 1, "dbname": "jobhunt_zhaopin", "domainname": "10.0.0.1"},
            {"id": 2, "dbname": "jobhunt_zhaopin", "domainname": "10.0.0.2"},
        ]
        pool, _client, session = self.find_with(databases)
        self.assertIsNone(session)
        self.assertEqual(pool.failures[0][1], "db_not_authorized")
        self.assertIn("jobhunt_zhaopin", pool.failures[0][2])

    def test_databases_called_once_across_tables(self):
        client = FakeClient()
        pool = dbs.DbservePool(dbs.parse_datasources(DB_YML), client)
        pool.find_table("demo", "public")
        pool.find_table("demo", "public")
        self.assertEqual(client.calls.count(("databases",)), 1,
                         "授权库列表 MUST 只拉一次（子进程有缓存，进程内也不重复发）")

# ─────────────────────────────────────────────
# describe 输出 → 会话映射
# ─────────────────────────────────────────────

class TestSessionMapping(unittest.TestCase):
    def session(self, client=None):
        pool = make_pool(client)
        return pool.find_table("demo", "public")

    def test_columns_sorted_by_ordinal_position_as_seven_tuples(self):
        columns = list(reversed(demo_columns()))     # 乱序返回
        client = FakeClient(describe=lambda db_id, t: demo_describe(columns=columns))
        session = self.session(client)
        self.assertEqual([row[0] for row in session.columns],
                         ["id", "demo_name", "has_del"])
        self.assertEqual(session.columns[1],
                         ("demo_name", "character varying(256)", 256, None, None, "YES", None))

    def test_primary_key_from_is_primary_index_entries(self):
        self.assertEqual(self.session().primary_key(), ["id"])

    def test_column_comments_from_column_comment_field(self):
        self.assertEqual(self.session().column_comments(),
                         {"id": "主键id", "demo_name": "名称", "has_del": "是否逻辑删除"})

    def test_table_comment_from_tables_entry(self):
        self.assertEqual(self.session().table_comment(), "示例表")

    def test_indexes_exclude_primary_and_merge_rows_by_name(self):
        indexes = [
            {"index_name": "demo_pkey", "column_name": "id", "is_unique": True,
             "is_primary": True, "index_method": "btree", "index_definition": "id"},
            {"index_name": "idx_two", "column_name": "a", "is_unique": False,
             "is_primary": False, "index_method": "btree", "index_definition": "a"},
            {"index_name": "idx_two", "column_name": "b", "is_unique": False,
             "is_primary": False, "index_method": "btree", "index_definition": "b"},
        ]
        client = FakeClient(describe=lambda db_id, t: demo_describe(indexes=indexes))
        got = self.session(client).indexes()
        self.assertEqual(got, [("idx_two", "CREATE INDEX idx_two ON public.demo "
                                          "USING btree (a, b)")])

    def test_unique_flag_renders_unique_index(self):
        indexes = [{"index_name": "uk_demo", "column_name": "demo_name",
                    "is_unique": True, "is_primary": False, "index_method": "btree",
                    "index_definition": "demo_name"}]
        client = FakeClient(describe=lambda db_id, t: demo_describe(indexes=indexes))
        _, definition = self.session(client).indexes()[0]
        self.assertTrue(definition.startswith("CREATE UNIQUE INDEX uk_demo "))

    def test_non_btree_method_is_kept(self):
        indexes = [{"index_name": "idx_gin", "column_name": "city",
                    "is_unique": False, "is_primary": False, "index_method": "gin",
                    "index_definition": "city"}]
        client = FakeClient(describe=lambda db_id, t: demo_describe(indexes=indexes))
        _, definition = self.session(client).indexes()[0]
        self.assertIn("USING gin (city)", definition)

    def test_partial_index_predicate_is_kept(self):
        """部分索引的 WHERE 丢了就等于建出一个全表索引，语义完全不同。"""
        indexes = [{"index_name": "idx_part", "column_name": "has_del",
                    "is_unique": False, "is_primary": False, "index_method": "btree",
                    "index_definition": "has_del", "index_predicate": "has_del = 0"}]
        client = FakeClient(describe=lambda db_id, t: demo_describe(indexes=indexes))
        _, definition = self.session(client).indexes()[0]
        self.assertTrue(definition.endswith("WHERE has_del = 0"))

    def test_index_expression_used_when_it_differs_from_column_name(self):
        indexes = [{"index_name": "idx_lower", "column_name": "demo_name",
                    "is_unique": False, "is_primary": False, "index_method": "btree",
                    "index_definition": "lower(demo_name)"}]
        client = FakeClient(describe=lambda db_id, t: demo_describe(indexes=indexes))
        _, definition = self.session(client).indexes()[0]
        self.assertIn("(lower(demo_name))", definition)

    def test_missing_index_definition_falls_back_to_column_names(self):
        indexes = [
            {"index_name": "idx_multi", "column_name": "a", "is_unique": False,
             "is_primary": False},
            {"index_name": "idx_multi", "column_name": "b", "is_unique": True,
             "is_primary": False},
        ]
        client = FakeClient(describe=lambda db_id, t: demo_describe(indexes=indexes))
        got = self.session(client).indexes()
        self.assertEqual(len(got), 1)
        name, definition = got[0]
        self.assertEqual(name, "idx_multi")
        self.assertIn("(a, b)", definition)
        self.assertIn("ON public.demo", definition)
        self.assertTrue(definition.startswith("CREATE UNIQUE INDEX"))

    def test_empty_describe_columns_means_absent_not_dead(self):
        client = FakeClient(describe=lambda db_id, t: [])
        pool = make_pool(client)
        self.assertIsNone(pool.find_table("demo", "public"))
        self.assertFalse(pool.all_dead())
        self.assertEqual(pool.failures, [])

# ─────────────────────────────────────────────
# 密码零泄露
# ─────────────────────────────────────────────

class TestPasswordNeverLeaks(unittest.TestCase):
    def test_redact_scrubs_secret(self):
        self.assertEqual(dbs.redact(f"连接失败 pw={PASSWORD}", [PASSWORD]),
                         "连接失败 pw=***")

    def test_redact_keeps_text_when_no_secret(self):
        self.assertEqual(dbs.redact("连接失败", [PASSWORD]), "连接失败")


class TestPasswordLeakOnAuthFailure(TempCwdTestCase):
    def auth_client(self):
        def databases():
            raise dbs.AuthError("HTTP 401: API Key 无效或已过期")
        return FakeClient(databases=databases)

    def test_warning_and_checks_never_contain_password(self):
        code, data, out, err, _ = self.run_main(client=self.auth_client())
        self.assertEqual(code, 0)
        self.assertNotIn(PASSWORD, err)
        self.assertNotIn(PASSWORD, out)
        self.assertNotIn(PASSWORD, json.dumps(data, ensure_ascii=False))
        self.assertNotIn(PASSWORD,
                         (self.tmp / "release_data.json").read_text(encoding="utf-8"))

    def test_auth_warning_says_auth_failed_without_connection_string(self):
        _code, data, _out, err, _ = self.run_main(client=self.auth_client())
        self.assertIn("认证失败", err)
        self.assertNotIn("postgresql://", err)
        warnings = data["checks"]["db"].get("warnings") or []
        self.assertTrue(warnings)
        for text in warnings:
            self.assertNotIn(PASSWORD, text)
            self.assertNotIn("postgresql://", text)

    def test_unreachable_warning_omits_password(self):
        def databases():
            raise dbs.UnreachableError("网络错误: timed out")

        _code, data, _out, err, _ = self.run_main(
            client=FakeClient(databases=databases))
        self.assertNotIn(PASSWORD, err)
        self.assertNotIn(PASSWORD, json.dumps(data, ensure_ascii=False))
        self.assertIn("不可达", err)

# ─────────────────────────────────────────────
# 降级矩阵：均仅告警 + 退出码 0 + 原因写 checks.db
# ─────────────────────────────────────────────

class TestDegradationMatrix(TempCwdTestCase):
    def assert_degraded(self, code, data, reason, status="skipped"):
        self.assertEqual(code, 0, "降级 MUST 不阻塞：退出码恒为 0")
        check = data["checks"]["db"]
        self.assertEqual(check["status"], status)
        self.assertIn(reason, check["reasons"])
        self.assertTrue(check.get("warnings"))

    def test_no_db_config_when_yml_missing(self):
        reader = FakeGitReader(refs={"origin/feat/x": True}, tree={"origin/feat/x": []})
        code, data, _out, err, _ = self.run_main(reader=reader)
        self.assert_degraded(code, data, "no_db_config")
        self.assertIn("未找到", err)

    def test_no_db_config_when_ref_unresolvable(self):
        reader = FakeGitReader(refs={}, tree={}, files={})
        code, data, _out, _err, _ = self.run_main(reader=reader)
        self.assert_degraded(code, data, "no_db_config")

    def test_no_db_config_when_yml_has_no_datasource(self):
        reader = default_reader(yml="zhaopin:\n  datasource:\n    groups: []\n")
        code, data, _out, _err, _ = self.run_main(reader=reader)
        self.assert_degraded(code, data, "no_db_config")

    def test_tool_missing_when_dbserve_script_absent(self):
        code, data, _out, err, _ = self.run_main(script_found=False)
        self.assert_degraded(code, data, "tool_missing")
        self.assertIn("ZTC_DB_QUERY_SCRIPT", err)
        self.assertEqual(data["steps"][1]["services"][0]["content"], "")

    def test_db_not_authorized_when_databases_empty(self):
        code, data, _out, err, _ = self.run_main(client=FakeClient(databases=[]))
        self.assert_degraded(code, data, "db_not_authorized")
        self.assertIn("jobhunt_zhaopin", err)

    def test_unreachable(self):
        def databases():
            raise dbs.UnreachableError("网络错误: connection refused")

        code, data, _out, _err, _ = self.run_main(
            client=FakeClient(databases=databases))
        self.assert_degraded(code, data, "unreachable")

    def test_auth_failed(self):
        def databases():
            raise dbs.AuthError("HTTP 401: unauthorized")

        code, data, _out, _err, _ = self.run_main(
            client=FakeClient(databases=databases))
        self.assert_degraded(code, data, "auth_failed")

    def test_table_not_found(self):
        client = FakeClient(tables=lambda db_id: [])
        code, data, _out, err, _ = self.run_main(client=client)
        self.assert_degraded(code, data, "table_not_found", status="partial")
        self.assertIn("demo", err)
        table = data["steps"][1]["services"][0]["tables"][0]
        self.assertFalse(table["resolved"])
        self.assertEqual(data["steps"][1]["services"][0]["content"], "")

    def test_column_type_unresolved(self):
        """红线：describe 取不到类型时 MUST NOT 按 Java 类型猜，该列不生成。"""
        columns = demo_columns()
        columns[1] = dict(columns[1], data_type=None, char_max_length=None)
        client = FakeClient(describe=lambda db_id, t: demo_describe(columns=columns))
        code, data, _out, err, _ = self.run_main(client=client)
        self.assert_degraded(code, data, "column_type_unresolved", status="partial")
        content = data["steps"][1]["services"][0]["content"]
        self.assertNotIn("demo_name", content)
        cols = {c["name"]: c for c in data["steps"][1]["services"][0]["tables"][0]["columns"]}
        self.assertFalse(cols["demo_name"]["resolved"])
        self.assertIn("demo_name", err)

# ─────────────────────────────────────────────
# 归一化三规则（探针实测）
# ─────────────────────────────────────────────

class TestPgTypeName(unittest.TestCase):
    def test_character_varying_keeps_length(self):
        self.assertEqual(dbs.pg_type_name("character varying", 256), "character varying(256)")

    def test_missing_data_type_is_unresolved(self):
        self.assertEqual(dbs.pg_type_name(None), "")
        self.assertEqual(dbs.pg_type_name(""), "")
        self.assertEqual(dbs.pg_type_name("   "), "")

    def test_unlimited_varchar_is_faithful_not_guessed(self):
        """char_max_length 为 NULL 时 PG 就是无限长 varchar，照实输出而非猜一个长度。"""
        self.assertEqual(dbs.pg_type_name("character varying", None), "character varying")

    def test_data_type_already_carrying_modifier_is_not_doubled(self):
        """DBServe 的 data_type 自带修饰符（character varying(500) / numeric(12,2) /
        timestamp(6) without time zone），同时 char_max_length 也给值；再拼一次
        会得到 `character varying(500)(500)` 这种执行不了的类型名。"""
        self.assertEqual(dbs.pg_type_name("character varying(500)", 500),
                         "character varying(500)")
        self.assertEqual(dbs.pg_type_name("numeric(12,2)", None, 12, 2), "numeric(12,2)")
        self.assertEqual(dbs.pg_type_name("timestamp(6) without time zone"),
                         "timestamp(6) without time zone")


class TestNormalizeIndex(unittest.TestCase):
    def test_injects_if_not_exists_strips_schema_and_btree(self):
        self.assertEqual(
            dbs.normalize_index(
                "CREATE INDEX idx_jdr_resume_id ON public.job_direction_recommend "
                "USING btree (direction_resume_id, create_time DESC)",
                "job_direction_recommend"),
            "CREATE INDEX IF NOT EXISTS idx_jdr_resume_id ON job_direction_recommend "
            "(direction_resume_id, create_time DESC);")

    def test_idempotent_when_already_normalized(self):
        once = dbs.normalize_index("CREATE INDEX i ON public.x (a)", "x")
        self.assertEqual(dbs.normalize_index(once.rstrip(";"), "x"), once)

    def test_non_public_schema_stripped(self):
        self.assertEqual(
            dbs.normalize_index("CREATE INDEX i ON jobhunt.x USING btree (a)", "x", "jobhunt"),
            "CREATE INDEX IF NOT EXISTS i ON x (a);")


class TestIndexColumns(unittest.TestCase):
    def test_extracts_columns_from_plain_definition(self):
        self.assertEqual(dbs.index_columns("CREATE INDEX i ON x (a, b DESC);"), {"a", "b"})

    def test_extracts_columns_when_partial_index_has_where(self):
        """部分索引的列名在 WHERE 之前：取不到就会漏判「索引建在缺口列上」。"""
        self.assertEqual(
            dbs.index_columns("CREATE INDEX IF NOT EXISTS i ON x (a) WHERE has_del = 0;"),
            {"a"})

class TestSerialDefault(unittest.TestCase):
    def test_standard_sequence_pattern_matches(self):
        self.assertTrue(dbs.is_serial_default(
            "nextval('job_direction_recommend_id_seq'::regclass)",
            "job_direction_recommend", "id"))

    def test_schema_qualified_sequence_matches(self):
        self.assertTrue(dbs.is_serial_default(
            "nextval('public.demo_id_seq'::regclass)", "demo", "id"))

# ─────────────────────────────────────────────
# DDL 生成：格式与顺序锚定参考页 pageId=508364057（原团队参考页，按本项目补充）
# ─────────────────────────────────────────────

class TestRenderCreateTable(unittest.TestCase):
    def table(self, client=None):
        pool = make_pool(client)
        return dbs.resolve_table(skeleton_table(), pool)

    def test_bigserial_restored_for_standard_pk(self):
        ddl = dbs.render_create_table(self.table())
        self.assertIn("CREATE TABLE demo (\n    id BIGSERIAL PRIMARY KEY,", ddl)
        self.assertTrue(ddl.endswith("\n);"))

    def test_unresolved_column_omitted(self):
        columns = [demo_columns()[0],
                   {"column_name": "weird", "data_type": None, "char_max_length": None,
                    "numeric_precision": None, "numeric_scale": None,
                    "is_nullable": "YES", "column_default": None,
                    "column_comment": "", "ordinal_position": 2}]
        client = FakeClient(describe=lambda db_id, t: demo_describe(columns=columns))
        table = dbs.resolve_table(skeleton_table(columns=[
            {"name": "id", "java_type": "Long", "comment": "", "primary_key": True},
            {"name": "weird", "java_type": "Object", "comment": "", "primary_key": False},
        ]), make_pool(client))
        ddl = dbs.render_create_table(table)
        self.assertNotIn("weird", ddl)
        self.assertFalse([c for c in table["columns"] if c["name"] == "weird"][0]["resolved"])


class TestBuildDdl(unittest.TestCase):
    def resolve(self, skeletons, client=None):
        pool = make_pool(client)
        return [dbs.resolve_table(s, pool) for s in skeletons]

    def test_new_table_block_order(self):
        ddl = dbs.build_ddl(self.resolve([skeleton_table()]))
        self.assertEqual(ddl, (
            "CREATE TABLE demo (\n"
            "    id BIGSERIAL PRIMARY KEY,\n"
            "    demo_name character varying(256),\n"
            "    has_del integer NOT NULL DEFAULT 0\n"
            ");\n"
            "COMMENT ON TABLE demo IS '示例表';\n"
            "COMMENT ON COLUMN demo.id IS '主键id';\n"
            "COMMENT ON COLUMN demo.demo_name IS '名称';\n"
            "COMMENT ON COLUMN demo.has_del IS '是否逻辑删除';\n"
            "\n\n"
            "CREATE INDEX IF NOT EXISTS idx_demo_name ON demo (demo_name);"))

    def test_changed_table_never_emits_index(self):
        """改表的新增索引判定不了（需比对生产库，属红线）：MUST NOT 生成索引 DDL。"""
        table = skeleton_table(
            change_type=dbs.CHANGED_TABLE,
            columns=[{"name": "demo_name", "java_type": "String", "comment": "名称",
                      "primary_key": False}])
        ddl = dbs.build_ddl(self.resolve([table]))
        self.assertNotIn("CREATE INDEX", ddl)
        self.assertNotIn("idx_demo_name", ddl)
        self.assertNotIn("pkey", ddl)

    def test_unresolved_table_yields_no_ddl(self):
        table = dbs.resolve_table(skeleton_table(),
                                  make_pool(FakeClient(tables=lambda db_id: [])))
        self.assertFalse(table["resolved"])
        self.assertEqual(dbs.build_ddl([table]), "")


# ─────────────────────────────────────────────
# 逐个数据源探测：命中即停
# ─────────────────────────────────────────────

class TestProbeOrder(unittest.TestCase):
    def test_stops_at_first_datasource_that_has_the_table(self):
        client = FakeClient()
        pool = dbs.DbservePool(dbs.parse_datasources(DB_YML), client)
        found = pool.find_table("demo", "public")
        self.assertIsNotNone(found)
        for call in client.calls:
            if call[0] in ("tables", "describe"):
                self.assertEqual(call[1], DB_ID,
                                 f"命中即停：第二个数据源 MUST NOT 被查询：{call}")

    def test_auth_failure_wins_over_unreachable_for_overall_reason(self):
        def tables(db_id):
            if db_id == DB_ID:
                raise dbs.UnreachableError("网络错误: refused")
            raise dbs.AuthError("HTTP 401: unauthorized")

        pool = dbs.DbservePool(dbs.parse_datasources(DB_YML),
                               FakeClient(tables=tables))
        pool.find_table("demo", "public")
        self.assertEqual(pool.overall_failure_reason(), "auth_failed")

    def test_absent_table_falls_through_to_next_datasource(self):
        client = FakeClient()      # tables 默认：zpdw 库返回 []
        pool = dbs.DbservePool(dbs.parse_datasources(DB_YML), client)
        self.assertIsNone(pool.find_table("ghost", "public"))
        self.assertIn(("tables", ZPDW_DB_ID), client.calls,
                      "第一个库查不到时 MUST 继续探测下一个数据源")
        self.assertFalse(pool.all_dead())

# ─────────────────────────────────────────────
# 只填空缺、重跑幂等
# ─────────────────────────────────────────────

class TestIdempotency(TempCwdTestCase):
    def test_existing_content_not_overwritten(self):
        data = skeleton_data(skeleton_table())
        data["steps"][1]["services"][0]["content"] = "-- 已定稿的人工 DDL"
        self.write_data(data)
        code, out_data, _out, _err, _ = self.run_main_on(
            reader=default_reader(), client=FakeClient())
        self.assertEqual(code, 0)
        self.assertEqual(out_data["steps"][1]["services"][0]["content"],
                         "-- 已定稿的人工 DDL")
        self.assertEqual(out_data["checks"]["db"]["status"], "ok")
        self.assertEqual(out_data["checks"]["db"]["stats"]["kept_existing"], 1)

    def test_second_run_is_byte_identical(self):
        _code, first, _out, _err, _ = self.run_main(client=FakeClient())
        before = (self.tmp / "release_data.json").read_text(encoding="utf-8")
        _code, _second, _out, _err, _ = self.run_main_on(
            reader=default_reader(), client=FakeClient())
        after = (self.tmp / "release_data.json").read_text(encoding="utf-8")
        self.assertEqual(
            json.loads(before)["steps"], json.loads(after)["steps"],
            "重跑 MUST 不改动业务数据（content 已有值即不覆盖）")
        self.assertTrue(first)

# ─────────────────────────────────────────────
# CLI 与入参校验
# ─────────────────────────────────────────────

class TestCli(TempCwdTestCase):
    def test_help_does_not_need_dbserve_script_or_repo(self):
        """install.sh 冒烟自检要求：没装 ztc-db-query、连不上 DBServe 也必须能出 --help。"""
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT_DIR / "db_schema_check.py"), "--help"],
            capture_output=True, text=True, cwd=str(self.tmp))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("--input", proc.stdout)

    def run_bare(self, argv):
        """不预置数据文件直接跑 main（用于入参错误路径）。"""
        dbs.GitReader = lambda repo, runner=None: default_reader()
        buf_out, buf_err = io.StringIO(), io.StringIO()
        try:
            with redirect_stdout(buf_out), redirect_stderr(buf_err):
                code = dbs.main(argv)
        finally:
            dbs.GitReader = OrigGitReader
        return code, buf_out.getvalue(), buf_err.getvalue()

    def test_validate_args_rejects_empty_output(self):
        self.write_data(skeleton_data())
        args = dbs.build_parser().parse_args(["--output", "  "])
        self.assertTrue(any("--output" in e for e in dbs.validate_args(args)))

    def test_db_config_argument_rejected(self):
        """数据库环境锁死 PRE：MUST NOT 提供指定配置文件路径的参数。

        一旦允许传入任意路径，就可能读到非 PRE 环境的连接信息，把「生产现状」当成
        「变更后终态」，漏掉本该拿到生产执行的 DDL。
        """
        buf_err = io.StringIO()
        with redirect_stderr(buf_err):
            with self.assertRaises(SystemExit):
                dbs.build_parser().parse_args(
                    ["--input", "release_data.json",
                     "--db-config", "config/application-database.yml"])

    def test_read_db_config_takes_no_path_override(self):
        """read_db_config 的签名不得再出现可指定路径的形参。"""
        params = list(inspect.signature(dbs.read_db_config).parameters)
        self.assertEqual(params, ["reader", "branch"])

if __name__ == "__main__":
    unittest.main()
