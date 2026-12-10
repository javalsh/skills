"""ztc-db-query 鉴权通道单元测试：不触网、不调真实 agent-browser。"""
import io
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import dbserve  # noqa: E402


def stderr_of(callable_obj, *args, **kwargs):
    """执行预期以 SystemExit 结束的调用，返回其 stderr 输出。"""
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        try:
            callable_obj(*args, **kwargs)
        except SystemExit:
            pass
        else:
            raise AssertionError("expected SystemExit")
    return buf.getvalue()


class ChannelSelectionTest(unittest.TestCase):
    def setUp(self):
        dbserve._AUTH = None
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = {k: v for k, v in os.environ.items()
               if k not in ("DBSERVE_API_KEY", "DBSERVE_AUTH", "ZPSSO_ENSURE_LOGIN")}
        env["HOME"] = self.tmp.name
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        # 临时 HOME 内提供最小统一配置（脚本凭据路径改从配置读取）
        cfg_dir = Path(self.tmp.name) / ".zhaopin"
        cfg_dir.mkdir(parents=True, exist_ok=True)
        (cfg_dir / "team-config.json").write_text(json.dumps({
            "urls": {"dbserve": "https://dbserve.test.invalid"},
            "credential_files": {"dbserve_api_key": str(cfg_dir / "dbserve_api_key")},
            "db_zhaopin": {"session_name": "zhaopin"},
        }), encoding="utf-8")

    def write_key_file(self, value):
        d = Path(self.tmp.name) / ".zhaopin"
        d.mkdir(parents=True, exist_ok=True)
        (d / "dbserve_api_key").write_text(value)

    def test_auto_prefers_env_key(self):
        os.environ["DBSERVE_API_KEY"] = "envkey"
        self.assertEqual(dbserve.resolve_auth(), ("X-API-Key", "envkey"))

    def test_auto_falls_back_to_key_file(self):
        self.write_key_file("filekey\n")
        self.assertEqual(dbserve.resolve_auth(), ("X-API-Key", "filekey"))

    def test_env_key_wins_over_file(self):
        os.environ["DBSERVE_API_KEY"] = "envkey"
        self.write_key_file("filekey")
        self.assertEqual(dbserve.resolve_auth(), ("X-API-Key", "envkey"))

    def test_auto_without_key_uses_sso(self):
        with mock.patch.object(dbserve, "load_sso_token", return_value="tok") as m:
            self.assertEqual(dbserve.resolve_auth(), ("Authorization", "Bearer tok"))
        m.assert_called_once()

    def test_apikey_mode_dies_without_key(self):
        os.environ["DBSERVE_AUTH"] = "apikey"
        stderr_of(dbserve.resolve_auth)

    def test_apikey_mode_does_not_fall_back_to_sso(self):
        os.environ["DBSERVE_AUTH"] = "apikey"
        with mock.patch.object(dbserve, "load_sso_token") as m:
            stderr_of(dbserve.resolve_auth)
        m.assert_not_called()

    def test_sso_mode_skips_key(self):
        os.environ["DBSERVE_AUTH"] = "sso"
        os.environ["DBSERVE_API_KEY"] = "envkey"
        with mock.patch.object(dbserve, "load_sso_token", return_value="tok"):
            self.assertEqual(dbserve.resolve_auth(), ("Authorization", "Bearer tok"))

    def test_invalid_mode_dies_with_choices(self):
        os.environ["DBSERVE_AUTH"] = "magic"
        msg = stderr_of(dbserve.resolve_auth)
        self.assertIn("auto/apikey/sso", msg)

    def test_result_cached_within_process(self):
        os.environ["DBSERVE_API_KEY"] = "envkey"
        dbserve.resolve_auth()
        os.environ["DBSERVE_API_KEY"] = "other"
        self.assertEqual(dbserve.resolve_auth(), ("X-API-Key", "envkey"))


class LoginScriptPathTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("ZPSSO_ENSURE_LOGIN", None)

    def fake_module_file(self, skill_root):
        scripts = Path(skill_root) / "scripts"
        scripts.mkdir(parents=True, exist_ok=True)
        f = scripts / "dbserve.py"
        f.write_text("")
        return mock.patch.object(dbserve, "__file__", str(f))

    def make_script(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n")
        return path

    def test_env_override_wins(self):
        custom = self.make_script(self.root / "custom" / "login.sh")
        os.environ["ZPSSO_ENSURE_LOGIN"] = str(custom)
        with self.fake_module_file(self.root / "skills" / "ztc-db-query"):
            self.assertEqual(dbserve.find_login_script(), custom)

    def test_env_override_missing_file_returns_none(self):
        os.environ["ZPSSO_ENSURE_LOGIN"] = str(self.root / "nope.sh")
        with self.fake_module_file(self.root / "skills" / "ztc-db-query"):
            self.assertIsNone(dbserve.find_login_script())

    def test_sibling_layout(self):
        skill_root = self.root / "skills" / "ztc-db-query"
        script = self.make_script(
            self.root / "skills" / "zpsso-login" / "scripts" / "ensure-login.sh")
        with self.fake_module_file(skill_root):
            self.assertEqual(dbserve.find_login_script(), script.resolve())

    def test_repo_layout(self):
        skill_root = self.root / "skills" / "data" / "ztc-db-query"
        script = self.make_script(
            self.root / "skills" / "general" / "zpsso-login" / "scripts" / "ensure-login.sh")
        with self.fake_module_file(skill_root):
            self.assertEqual(dbserve.find_login_script(), script.resolve())

    def test_none_when_nothing_found(self):
        with self.fake_module_file(self.root / "skills" / "data" / "ztc-db-query"):
            self.assertIsNone(dbserve.find_login_script())


class CookieTokenTest(unittest.TestCase):
    def run_eval(self, stdout):
        proc = mock.Mock(stdout=stdout, returncode=0)
        with mock.patch.object(dbserve.subprocess, "run", return_value=proc) as m:
            token = dbserve.read_cookie_token()
        return token, m

    def test_extracts_string_token(self):
        token, m = self.run_eval(json.dumps("tok-value"))
        self.assertEqual(token, "tok-value")
        args = m.call_args[0][0]
        self.assertEqual(args[:3], ["agent-browser", "eval", "--stdin"])

    def test_invalid_json_returns_empty(self):
        token, _ = self.run_eval("not-json")
        self.assertEqual(token, "")

    def test_non_string_json_returns_empty(self):
        token, _ = self.run_eval(json.dumps({"a": 1}))
        self.assertEqual(token, "")

    def test_subprocess_failure_returns_empty(self):
        with mock.patch.object(dbserve.subprocess, "run",
                               side_effect=OSError("boom")):
            self.assertEqual(dbserve.read_cookie_token(), "")


class SsoTokenFlowTest(unittest.TestCase):
    def setUp(self):
        self.patcher = mock.patch.dict(os.environ, {}, clear=False)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        os.environ.pop("AGENT_BROWSER_SESSION", None)

    def test_dies_when_agent_browser_missing(self):
        with mock.patch.object(dbserve.shutil, "which", return_value=None):
            msg = stderr_of(dbserve.load_sso_token)
        self.assertIn("agent-browser", msg)

    def test_returns_cookie_without_triggering_login(self):
        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run", return_value=mock.Mock(returncode=0)) as run, \
             mock.patch.object(dbserve, "read_cookie_token", return_value="tok") as cookie, \
             mock.patch.object(dbserve, "find_login_script") as find:
            self.assertEqual(dbserve.load_sso_token(), "tok")
        find.assert_not_called()
        cookie.assert_called_once()
        opened = run.call_args[0][0]
        self.assertEqual(opened[:2], ["agent-browser", "open"])

    def test_runs_login_script_then_rereads_cookie(self):
        script = Path("/fake/zpsso-login/scripts/ensure-login.sh")
        login_proc = mock.Mock(returncode=0)
        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run", return_value=login_proc) as run, \
             mock.patch.object(dbserve, "read_cookie_token", side_effect=["", "tok"]), \
             mock.patch.object(dbserve, "find_login_script", return_value=script):
            self.assertEqual(dbserve.load_sso_token(), "tok")
        login_calls = [c for c in run.call_args_list if str(script) in c[0][0]]
        self.assertEqual(len(login_calls), 1)
        self.assertIn(dbserve.BASE_URL + "/", login_calls[0][0][0])

    def test_login_script_failure_dies(self):
        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run",
                               side_effect=[mock.Mock(returncode=0), mock.Mock(returncode=1)]), \
             mock.patch.object(dbserve, "read_cookie_token", return_value=""), \
             mock.patch.object(dbserve, "find_login_script", return_value=Path("/fake/x.sh")):
            stderr_of(dbserve.load_sso_token)

    def test_otp_exit2_message_mentions_manual_step(self):
        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run",
                               side_effect=[mock.Mock(returncode=0), mock.Mock(returncode=2)]), \
             mock.patch.object(dbserve, "read_cookie_token", return_value=""), \
             mock.patch.object(dbserve, "find_login_script", return_value=Path("/fake/x.sh")):
            msg = stderr_of(dbserve.load_sso_token)
        self.assertIn("OTP", msg)

    def test_missing_login_script_dies_with_hint(self):
        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run", return_value=mock.Mock(returncode=0)), \
             mock.patch.object(dbserve, "read_cookie_token", return_value=""), \
             mock.patch.object(dbserve, "find_login_script", return_value=None):
            msg = stderr_of(dbserve.load_sso_token)
        self.assertIn("ZPSSO_ENSURE_LOGIN", msg)

    def test_dies_when_cookie_still_empty_after_login(self):
        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run", return_value=mock.Mock(returncode=0)), \
             mock.patch.object(dbserve, "read_cookie_token", side_effect=["", ""]), \
             mock.patch.object(dbserve, "find_login_script", return_value=Path("/fake/x.sh")):
            msg = stderr_of(dbserve.load_sso_token)
        self.assertIn("INNER_AUTHENTICATION", msg)

    def test_session_env_defaults_to_zhaopin(self):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured.setdefault("envs", []).append(kwargs.get("env"))
            return mock.Mock(returncode=0)

        with mock.patch.object(dbserve.shutil, "which", return_value="/usr/bin/agent-browser"), \
             mock.patch.object(dbserve.subprocess, "run", side_effect=fake_run), \
             mock.patch.object(dbserve, "read_cookie_token", return_value="tok"):
            dbserve.load_sso_token()
        self.assertTrue(any(e and e.get("AGENT_BROWSER_SESSION") == "zhaopin"
                            for e in captured["envs"]))


class MainValidationTest(unittest.TestCase):
    def test_main_rejects_invalid_auth_mode_before_any_work(self):
        buf = io.StringIO()
        with mock.patch.dict(os.environ, {"DBSERVE_AUTH": "magic"}), \
             mock.patch.object(sys, "argv", ["dbserve.py", "databases"]), \
             contextlib.redirect_stdout(buf):
            msg = stderr_of(dbserve.main)
        self.assertIn("auto/apikey/sso", msg)


if __name__ == "__main__":
    unittest.main()
