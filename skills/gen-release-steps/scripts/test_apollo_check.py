#!/usr/bin/env python3
"""apollo_check.py 单元测试。

HTTP 层全部使用替身（注入的 fetch 函数），严禁发起真实网络请求。
"""

import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "apollo_check", SCRIPT_DIR / "apollo_check.py")
ac = importlib.util.module_from_spec(spec)
sys.modules["apollo_check"] = ac
spec.loader.exec_module(ac)


def ns_body(configs):
    return json.dumps({"appId": "app", "cluster": "default",
                       "namespaceName": "x", "configurations": configs})


def make_item(ns, key, action, **extra):
    item = {"namespace": ns, "key": key, "action": action}
    item.update(extra)
    return item


def make_data(items, service_name="a-jobhunt-hero"):
    return {
        "title": "t",
        "steps": [{
            "order": 1, "type": "config", "title": "阿波罗配置",
            "services": [{"name": service_name, "items": items}],
        }],
    }


class FakeFetch:
    """fetch(url, headers) -> (status, body)；按 URL 查表，记录调用。"""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        for pattern, result in self.responses.items():
            if pattern in url:
                if isinstance(result, Exception):
                    raise result
                return result
        return 404, ""


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="apollo-check-test-"))
        self._old_cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self._old_cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)


# ─────────────────────────────────────────────
# 入参校验
# ─────────────────────────────────────────────

class TestValidateArgs(TempDirTestCase):
    def make_args(self, **overrides):
        defaults = {"input": "release_data.json", "app_id": None,
                    "cluster": "default", "host": None, "output": None}
        defaults.update(overrides)

        class Args:
            pass

        args = Args()
        for key, value in defaults.items():
            setattr(args, key, value)
        return args

    def test_ok(self):
        Path("release_data.json").write_text("{}", encoding="utf-8")
        self.assertEqual(ac.validate_args(self.make_args()), [])

# ─────────────────────────────────────────────
# 签名
# ─────────────────────────────────────────────

class TestSignHeaders(unittest.TestCase):
    def test_signature_is_md5_of_timestamp_and_secret(self):
        headers = ac.sign_headers("s3cret", timestamp_ms="1700000000000")
        expected = hashlib.md5(b"1700000000000\ns3cret").hexdigest()
        self.assertEqual(headers["Timestamp"], "1700000000000")
        self.assertEqual(headers["Authorization"], expected)


# ─────────────────────────────────────────────
# 单 namespace 拉取
# ─────────────────────────────────────────────

class TestFetchNamespace(TempDirTestCase):
    URL = "http://cs/configs/app/default/application"

    def test_ok(self):
        fetch = FakeFetch({"/configs/": (200, ns_body({"a": "1"}))})
        configs = ac.fetch_namespace_configs(self.URL, fetch, self.tmp / "no_secret")
        self.assertEqual(configs, {"a": "1"})
        self.assertEqual(fetch.calls[0][1], {})

    def test_401_without_secret_raises_auth(self):
        fetch = FakeFetch({"/configs/": (401, "")})
        with self.assertRaises(ac.AuthRequired):
            ac.fetch_namespace_configs(self.URL, fetch, self.tmp / "no_secret")

# ─────────────────────────────────────────────
# 核对逻辑
# ─────────────────────────────────────────────

class TestCheckService(TempDirTestCase):
    def run_check(self, items, ns_configs, service_name="a-jobhunt-hero"):
        base = "http://cs"
        fetch = FakeFetch({f"/{ns}": (200, ns_body(configs))
                           for ns, configs in ns_configs.items()})
        data = make_data(items, service_name)
        warnings = ac.check_release_data(
            data, env="PRE", app_id=None, cluster="default", base=base,
            fetch=fetch, secret_path=self.tmp / "no_secret")
        return data, warnings, fetch

    def test_added_hit_keeps_action_and_gets_current_value(self):
        """命中平台只补当前值；action 由代码判定（针对 PROD），不改写、不加提示。"""
        data, warnings, _ = self.run_check(
            [make_item("common", "new.key", "新增")],
            {"common": {"new.key": "cur"}})
        item = data["steps"][0]["services"][0]["items"][0]
        self.assertEqual(item["action"], "新增")
        self.assertEqual(item["current_value"], "cur")
        self.assertEqual(item["namespace_source"], "platform")
        self.assertEqual(item["checked_env"], "PRE")
        self.assertNotIn("note", item)

# ─────────────────────────────────────────────
# 降级与 CLI
# ─────────────────────────────────────────────

class TestDegradeAndCli(TempDirTestCase):
    def write_input(self, data):
        path = self.tmp / "release_data.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_all_fetch_fail_degrades_without_block(self):
        data = make_data([make_item("common", "a.key", "新增")])
        path = self.write_input(data)
        orig = ac.http_get
        ac.http_get = FakeFetch({"/configs/": ConnectionError("refused")})
        try:
            code = ac.main(["--input", str(path)])
        finally:
            ac.http_get = orig
        self.assertEqual(code, 0)
        saved = json.loads(path.read_text(encoding="utf-8"))
        item = saved["steps"][0]["services"][0]["items"][0]
        self.assertEqual(item["action"], "新增")  # 保留代码推断
        self.assertNotIn("checked_env", item)

    def test_auth_required_degrades_with_hint(self):
        data = make_data([make_item("common", "a.key", "新增")])
        path = self.write_input(data)
        orig = ac.http_get
        ac.http_get = FakeFetch({"/configs/": (401, "")})
        try:
            code = ac.main(["--input", str(path)])
        finally:
            ac.http_get = orig
        self.assertEqual(code, 0)

    def test_cli_invalid_args_exit_2(self):
        code = ac.main(["--input", "nope.json"])
        self.assertEqual(code, 2)


# ─────────────────────────────────────────────
# 收尾追问清单（仅控制台提示，不落文件）
# ─────────────────────────────────────────────

class TestFollowups(TempDirTestCase):
    def run_check(self, items, ns_configs):
        fetch = FakeFetch({f"/{ns}": (200, ns_body(configs))
                           for ns, configs in ns_configs.items()})
        data = make_data(items)
        ac.check_release_data(data, env="PRE", app_id=None, cluster="default",
                              base="http://cs", fetch=fetch,
                              secret_path=self.tmp / "no_secret")
        return data

    def test_groups_by_followup_type(self):
        data = self.run_check(
            [make_item("common", "hit.key", "新增"),
             make_item("common", "miss.key", "新增"),
             make_item("application", "mod.key", "推测修改")],
            {"common": {"hit.key": "cur"},
             "application": {"mod.key": "false"}})
        groups = dict((t[:6], lines) for t, lines in ac.build_followups(data, "PRE"))
        text = json.dumps(groups, ensure_ascii=False)
        self.assertIn("hit.key", text)
        self.assertIn("miss.key", text)
        self.assertIn("mod.key", text)
        self.assertEqual(len(groups), 3)

class TestCliFollowups(TempDirTestCase):
    def test_main_prints_followup_checklist(self):
        import contextlib
        import io
        path = self.tmp / "release_data.json"
        data = make_data([make_item("common", "a.key", "新增"),
                          make_item("common", "b.key", "新增")])
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        orig = ac.http_get
        ac.http_get = FakeFetch({
            "/common": (200, ns_body({"a.key": "v1"})),
            "/application": (200, ns_body({})),
        })
        buf = io.StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                code = ac.main(["--input", str(path)])
        finally:
            ac.http_get = orig
        self.assertEqual(code, 0)
        out = buf.getvalue()
        self.assertIn("AI 补充提示", out)
        self.assertIn("common:a.key", out)
        self.assertIn("common:b.key", out)
        # 清单只在控制台，不得写入数据文件
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("followup", json.dumps(saved))


class TestBuildCheckResult(unittest.TestCase):
    """checks.apollo：把核对结果与降级原因固化为机器可读元数据，供 report.py 汇总。"""

    def test_ok_when_no_reasons(self):
        data = make_data([make_item("common", "a.b", "新增",
                                    namespace_source="platform", checked_env="PRE"),
                          make_item("application", "c.d", "新增")])
        result = ac.build_check_result(data, [], [])
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["stats"], {"matched": 1, "total": 2})
        self.assertEqual(result["reasons"], [])
        self.assertNotIn("warnings", result)

class TestReasonCollection(TempDirTestCase):
    def collect(self, response):
        fetch = FakeFetch({"/configs/": response})
        data = make_data([make_item("common", "a.b", "新增")])
        reasons = []
        warnings = ac.check_release_data(
            data, env="PRE", app_id=None, cluster="default", base="http://cs",
            fetch=fetch, secret_path=self.tmp / "no_secret", reasons=reasons)
        return reasons, warnings

    def test_auth_required_collected(self):
        reasons, warnings = self.collect((401, ""))
        self.assertEqual(reasons, ["auth_required"])
        self.assertTrue(warnings)

    def test_network_error_collected_as_unreachable(self):
        reasons, _ = self.collect(ConnectionError("refused"))
        self.assertIn("unreachable", reasons)
        self.assertNotIn("http_error", reasons)

class TestScopeLimitedReason(TempDirTestCase):
    """--app-id 缩小核对范围时，被跳过的服务必须留下痕迹。

    否则 total 仍统计全部配置项而 reasons 为空，status 会报 ok——报告说
    「Apollo PRE 核对：成功」，实际大半条目根本没发起过请求。
    """

    def two_service_data(self):
        data = make_data([make_item("common", "a.key", "新增")], "a-jobhunt-hero")
        data["steps"][0]["services"].append(
            {"name": "other-svc", "items": [make_item("common", "b.key", "新增")]})
        return data

    def run_scope(self, app_id, data=None):
        fetch = FakeFetch({"/common": (200, ns_body({"a.key": "v"})),
                           "/application": (200, ns_body({}))})
        data = self.two_service_data() if data is None else data
        reasons = []
        warnings = ac.check_release_data(
            data, env="PRE", app_id=app_id, cluster="default", base="http://cs",
            fetch=fetch, secret_path=self.tmp / "no_secret", reasons=reasons)
        return data, reasons, warnings

    def test_skipped_service_records_scope_limited(self):
        data, reasons, warnings = self.run_scope("a-jobhunt-hero")
        self.assertIn("scope_limited", reasons)
        self.assertTrue(any("other-svc" in w for w in warnings))
        self.assertEqual(ac.build_check_result(data, warnings, reasons)["status"],
                         "partial")

class TestMainWritesChecks(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.orig_fetch = ac.http_get
        self.orig_secret = ac.DEFAULT_SECRET_PATH
        ac.DEFAULT_SECRET_PATH = self.tmp / "no_secret"

    def tearDown(self):
        ac.http_get = self.orig_fetch
        ac.DEFAULT_SECRET_PATH = self.orig_secret
        super().tearDown()

    def run_main(self, data, responses):
        import contextlib
        import io
        path = self.tmp / "release_data.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        ac.http_get = FakeFetch(responses)
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = ac.main(["--input", str(path)])
        return code, json.loads(path.read_text(encoding="utf-8"))

    def test_degraded_run_records_skipped(self):
        code, saved = self.run_main(make_data([make_item("common", "a.b", "新增")]),
                                    {"/configs/": (401, "")})
        self.assertEqual(code, 0)
        check = saved["checks"]["apollo"]
        self.assertEqual(check["status"], "skipped")
        self.assertEqual(check["reasons"], ["auth_required"])
        self.assertEqual(check["stats"], {"matched": 0, "total": 1})

if __name__ == "__main__":
    unittest.main()
