#!/usr/bin/env python3
"""
test_team_profile.py — team_profile.py 的守卫用例。

只守两类真正会出事的性质，不为覆盖率堆用例：

1. 零配置时的默认值 MUST 与统一配置当前值逐字面量一致（当前为原团队参考值，
   按本项目补充前不得改动）——这是「解耦不改变既有行为」
   的唯一凭证；默认值被谁改错一位，wiki 就发到别的站点、grafana 深链就指向别的看板。
2. 配置结构 MUST NOT 出现任何环境维度（db.env / profiles.qa / --env 之类）。
   数据库与平台三处核对一律锁死 PRE 是红线：给一个能切到生产的假出口，比不给出口更坏。

跑法（纯标准库）：
    python3 -B -m unittest discover -s scripts -p 'test_*.py' -t scripts
"""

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
_spec = importlib.util.spec_from_file_location(
    "team_profile_under_test", SCRIPT_DIR / "team_profile.py")
tp = importlib.util.module_from_spec(_spec)
sys.modules["team_profile_under_test"] = tp
_spec.loader.exec_module(tp)

CREDENTIAL = str(Path.home() / ".zhaopin" / "credential")
APOLLO_SECRET = str(Path.home() / ".zhaopin" / "apollo_secret")


class DefaultsTest(unittest.TestCase):
    """零配置行为不变的凭证：默认值逐字面量钉死。"""

    @classmethod
    def setUpClass(cls):
        cls.config, cls.warnings = tp.load(ignore_files=True)

    def test_defaults_carry_no_warning(self):
        self.assertEqual(self.warnings, [])

    def test_wiki_defaults(self):
        self.assertEqual(self.config["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(self.config["wiki"]["credential_path"], CREDENTIAL)

    def test_apollo_defaults(self):
        apollo = self.config["apollo"]
        self.assertEqual(apollo["pre_host"],
                         "http://z-apollo-configservice-pre.zpidc.com")
        self.assertEqual(apollo["default_cluster"], "default")
        self.assertEqual(apollo["secret_path"], APOLLO_SECRET)

    def test_xxljob_defaults(self):
        xxljob = self.config["xxljob"]
        self.assertEqual(xxljob["pre_host"], "https://xxljob-admin-pre.zhaopin.com")
        self.assertEqual(xxljob["sso_login_url"], "https://zpsso.zhaopin.com/login")
        self.assertEqual(xxljob["zsg_next_jump_url"],
                         "https://zsg.zhaopin.com/nextJump.html")
        self.assertEqual(xxljob["credential_path"], CREDENTIAL)

    def test_repo_defaults(self):
        repo = self.config["repo"]
        self.assertEqual(repo["default_target"], "origin/master")
        self.assertEqual(repo["xxljob_app_name_key"], "zhaopin.xxljob.app-name")
        self.assertEqual(repo["log_config_glob"], "**/log4j2*.xml")
        self.assertEqual(repo["app_properties_glob"], "**/META-INF/app.properties")
        self.assertEqual(repo["api_artifact_suffix"], "-api")
        self.assertEqual(repo["prod_env_keyword"], "prod")

    def test_observability_defaults(self):
        obs = self.config["observability"]
        self.assertEqual(obs["kibana_base_url"],
                         "https://team-public.dev.zhaopin.com/app/kibana")
        self.assertEqual(obs["log_index_prefix"], "logstash-")
        self.assertEqual(obs["grafana_base_url"], "https://grafana.zhaopin.com")
        # pnx2KLxmk/app-center 为原团队参考值（来自统一配置），按本项目补充
        self.assertEqual(obs["grafana_dashboard_uid"], "pnx2KLxmk")
        self.assertEqual(obs["grafana_dashboard_slug"], "app-center")
        # 顺序即 wiki 里的呈现顺序，改动会让上线清单的链接次序变化
        self.assertEqual(obs["grafana_environments"], ["docker-b", "docker-a"])


class NoEnvironmentDimensionTest(unittest.TestCase):
    """红线守卫：配置结构里不得出现环境维度。"""

    FORBIDDEN = {"env", "environment", "envs", "profiles", "profile",
                 "qa", "prod", "pre", "pro", "stage", "staging"}

    def test_no_section_or_key_names_an_environment(self):
        for section, values in tp.DEFAULTS.items():
            self.assertNotIn(section.lower(), self.FORBIDDEN,
                             f"顶层 {section} 是环境维度")
            for key in values:
                self.assertNotIn(key.lower(), self.FORBIDDEN,
                                 f"{section}.{key} 是环境维度")

    def test_environment_switch_is_rejected_as_unknown_key(self):
        """有人试图用配置切环境时，MUST 被当成未知键忽略并告警，不得生效。"""
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"db": {"env": "prod"},
                                    "profiles": {"prod": {"wiki": {}}}})
            config, warnings = tp.load(path)
        self.assertNotIn("db", config)
        self.assertNotIn("profiles", config)
        self.assertEqual(len(warnings), 2, warnings)

    def test_parser_offers_no_env_flag(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            with self.assertRaises(SystemExit):
                tp.build_parser().parse_args(["--env", "prod"])

    @staticmethod
    def write(tmp, payload) -> str:
        path = Path(tmp) / "team-profile.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return str(path)


class OverrideTest(unittest.TestCase):
    """用户覆盖：生效、部分覆盖不影响其余默认、错误配置只告警不中断。"""

    def write(self, tmp, payload) -> str:
        path = Path(tmp) / "team-profile.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return str(path)

    def test_partial_override_keeps_sibling_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"wiki": {"base_url": "https://wiki.example.com"}})
            config, warnings = tp.load(path)
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.example.com")
        self.assertEqual(config["wiki"]["credential_path"], CREDENTIAL)
        self.assertEqual(config["apollo"]["pre_host"],
                         "http://z-apollo-configservice-pre.zpidc.com")
        self.assertEqual(warnings, [])

    def test_other_team_can_replace_every_platform(self):
        """换团队场景：所有站点与约定都能改，且互不干扰。"""
        payload = {
            "wiki": {"base_url": "https://confluence.example.com",
                     "credential_path": "~/.example/credential"},
            "apollo": {"pre_host": "http://apollo-pre.example.com",
                       "default_cluster": "main",
                       "secret_path": "~/.example/apollo_secret"},
            "xxljob": {"pre_host": "https://xxljob-pre.example.com",
                       "sso_login_url": "https://sso.example.com/login",
                       "zsg_next_jump_url": "https://jump.example.com/next",
                       "credential_path": "~/.example/credential"},
            "repo": {"default_target": "origin/main",
                     "log_config_glob": "**/logback*.xml",
                     "api_artifact_suffix": "-client"},
            "observability": {"grafana_dashboard_uid": "abc123",
                              "grafana_environments": ["blue", "green", "canary"]},
        }
        with tempfile.TemporaryDirectory() as tmp:
            config, warnings = tp.load(self.write(tmp, payload))
        self.assertEqual(warnings, [])
        self.assertEqual(config["wiki"]["base_url"], "https://confluence.example.com")
        self.assertEqual(config["repo"]["default_target"], "origin/main")
        self.assertEqual(config["repo"]["xxljob_app_name_key"],
                         "zhaopin.xxljob.app-name", "未覆盖的键应保留默认值")
        self.assertEqual(config["observability"]["grafana_environments"],
                         ["blue", "green", "canary"])

    def test_path_keys_expand_user_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"wiki": {"credential_path": "~/somewhere/cred"}})
            config, _ = tp.load(path)
        self.assertEqual(config["wiki"]["credential_path"],
                         str(Path.home() / "somewhere" / "cred"))

    def test_unknown_key_warns_and_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"wiki": {"base_url_typo": "https://x.example.com"}})
            config, warnings = tp.load(path)
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(len(warnings), 1)
        self.assertIn("wiki.base_url_typo", warnings[0])

    def test_wrong_type_warns_and_keeps_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"apollo": {"pre_host": 8080},
                                    "wiki": {"base_url": {"nested": "x"}}})
            config, warnings = tp.load(path)
        self.assertEqual(config["apollo"]["pre_host"],
                         "http://z-apollo-configservice-pre.zpidc.com")
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(len(warnings), 2, warnings)

    def test_empty_value_warns_and_keeps_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, {"repo": {"default_target": "   "},
                                    "observability": {"grafana_environments": []}})
            config, warnings = tp.load(path)
        self.assertEqual(config["repo"]["default_target"], "origin/master")
        self.assertEqual(config["observability"]["grafana_environments"],
                         ["docker-b", "docker-a"])
        self.assertEqual(len(warnings), 2, warnings)

    def test_broken_json_degrades_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team-profile.json"
            path.write_text("{ not json", encoding="utf-8")
            config, warnings = tp.load(str(path))
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(len(warnings), 1)
        self.assertIn("解析失败", warnings[0])

    def test_non_object_root_degrades_to_defaults(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "team-profile.json"
            path.write_text("[1, 2, 3]", encoding="utf-8")
            config, warnings = tp.load(str(path))
        self.assertEqual(config, tp.load(ignore_files=True)[0])
        self.assertIn("顶层不是 JSON 对象", warnings[0])

    def test_missing_explicit_file_warns_but_continues(self):
        config, warnings = tp.load("/nonexistent/team-profile.json")
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(len(warnings), 1)
        self.assertIn("不存在", warnings[0])

    def test_warnings_never_raise(self):
        """降级三原则之一：配置再怎么错也只告警，load() 不抛异常。"""
        for payload in ("", "null", "3", '"str"', "{}"):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "team-profile.json"
                path.write_text(payload, encoding="utf-8")
                config, _ = tp.load(str(path))
            self.assertIsInstance(config, dict)


class DiscoveryOrderTest(unittest.TestCase):
    """覆盖顺序：显式传入 > 环境变量 > 用户目录 > 内置默认。"""

    def write(self, tmp, name, base_url) -> str:
        path = Path(tmp) / name
        path.write_text(json.dumps({"wiki": {"base_url": base_url}}), encoding="utf-8")
        return str(path)

    def test_ignore_files_skips_env_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "p.json", "https://from-env.example.com")
            os.environ[tp.ENV_VAR] = path
            try:
                config, _ = tp.load(ignore_files=True)
            finally:
                os.environ.pop(tp.ENV_VAR, None)
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.zhaopin.com")

    def test_env_var_is_discovered(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write(tmp, "p.json", "https://from-env.example.com")
            os.environ[tp.ENV_VAR] = path
            try:
                config, warnings = tp.load()
            finally:
                os.environ.pop(tp.ENV_VAR, None)
        self.assertEqual(config["wiki"]["base_url"], "https://from-env.example.com")
        self.assertEqual(warnings, [])

    def test_explicit_wins_over_env_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = self.write(tmp, "env.json", "https://from-env.example.com")
            explicit = self.write(tmp, "explicit.json", "https://explicit.example.com")
            os.environ[tp.ENV_VAR] = env_path
            try:
                config, _ = tp.load(explicit)
            finally:
                os.environ.pop(tp.ENV_VAR, None)
        self.assertEqual(config["wiki"]["base_url"], "https://explicit.example.com")

    def test_env_var_pointing_nowhere_warns(self):
        os.environ[tp.ENV_VAR] = "/nonexistent/from-env.json"
        try:
            config, warnings = tp.load()
        finally:
            os.environ.pop(tp.ENV_VAR, None)
        self.assertEqual(config["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(len(warnings), 1)

    def test_defaults_are_not_mutated_by_load(self):
        """load() 返回的必须是副本：调用方改它不能污染 DEFAULTS。"""
        config, _ = tp.load(ignore_files=True)
        config["wiki"]["base_url"] = "https://mutated.example.com"
        config["observability"]["grafana_environments"].append("docker-c")
        fresh, _ = tp.load(ignore_files=True)
        self.assertEqual(fresh["wiki"]["base_url"], "https://wiki.zhaopin.com")
        self.assertEqual(fresh["observability"]["grafana_environments"],
                         ["docker-b", "docker-a"])
        self.assertEqual(tp.DEFAULTS["wiki"]["base_url"], "https://wiki.zhaopin.com")


class GetAndCliTest(unittest.TestCase):
    def test_get_returns_default_for_missing_path(self):
        config, _ = tp.load(ignore_files=True)
        self.assertEqual(tp.get(config, "wiki", "nope", default="fallback"), "fallback")
        self.assertEqual(tp.get(config, "nope", "wiki", default=None), None)
        self.assertEqual(tp.get(config, "wiki", "base_url"), "https://wiki.zhaopin.com")

    def test_warn_to_stderr_does_not_change_exit_code(self):
        buf = io.StringIO()
        with redirect_stderr(buf):
            tp.warn_to_stderr(["第一条", "第二条"])
        self.assertEqual(buf.getvalue().count("Warning: "), 2)

    def test_print_emits_full_config_as_json(self):
        """--print 是用户自定义配置的入口：输出必须是完整可回读的 JSON。"""
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            code = tp.main(["--print"])
        self.assertEqual(code, 0)
        printed = json.loads(buf_out.getvalue())
        self.assertEqual(printed, tp.load(ignore_files=True)[0])
        self.assertEqual(set(printed), set(tp.DEFAULTS))

    def test_print_with_profile_warns_on_stderr_and_exits_zero(self):
        buf_out, buf_err = io.StringIO(), io.StringIO()
        with redirect_stdout(buf_out), redirect_stderr(buf_err):
            code = tp.main(["--print", "--profile", "/nonexistent/x.json"])
        self.assertEqual(code, 0, "配置错误不得中断流程")
        self.assertIn("不存在", buf_err.getvalue())
        self.assertEqual(json.loads(buf_out.getvalue())["wiki"]["base_url"],
                         "https://wiki.zhaopin.com")


if __name__ == "__main__":
    unittest.main()
