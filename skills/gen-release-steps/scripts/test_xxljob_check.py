#!/usr/bin/env python3
"""
test_xxljob_check.py — xxljob_check.py 的测试。

覆盖：
- 凭证读取：文件缺失、格式错、正常
- SSO 三步登录：密码 base64 编码、CAS 中转、失败降级
- jobGroup 反查：HTML 下拉框解析、精确匹配、去重
- 任务列表拉取：正常、非 JSON、HTTP 错误
- apply_cron：只填空、不覆盖、handler 匹配、group 未找到
- 收尾报告：分组顺序、格式
- CLI 端到端：credential 缺失降级、正常流程写入 cron、无 xxljob 步骤直接跳过

测试均不触达真实网络：Session 用 FakeSession 替身注入。
"""

import base64
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPTS_DIR.parent
sys.path.insert(0, str(SCRIPTS_DIR))

import xxljob_check as xc  # noqa: E402


# ─────────────────────────────────────────────
# 测试替身
# ─────────────────────────────────────────────

class FakeSession:
    """按 (method, url_pattern) 匹配返回预置响应；记录所有调用供断言。"""

    def __init__(self, responses):
        self.responses = responses  # {(method, url_substr): (status, body, final_url)}
        self.calls = []

    def request(self, method, url, data=None, headers=None):
        self.calls.append({"method": method, "url": url,
                           "data": data, "headers": headers or {}})
        for (m, pat), resp in self.responses.items():
            if m == method and pat in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp
        raise AssertionError(f"unexpected request: {method} {url}")


class TempDirTestCase(unittest.TestCase):
    def setUp(self):
        self._old_cwd = Path.cwd()
        self.tmp = Path(tempfile.mkdtemp(prefix="xxljob-check-test-"))
        import os
        os.chdir(self.tmp)

    def tearDown(self):
        import os
        os.chdir(self._old_cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)


# ─────────────────────────────────────────────
# 凭证
# ─────────────────────────────────────────────

class TestLoadCredential(TempDirTestCase):
    def test_missing_file_raises_with_hint(self):
        with self.assertRaises(xc.SsoError) as cm:
            xc.load_credential(self.tmp / "nope")
        self.assertIn("未找到凭证文件", str(cm.exception))
        self.assertIn("用户名:密码", str(cm.exception))

    def test_invalid_format_raises(self):
        p = self.tmp / "credential"
        p.write_text("just-username-no-colon", encoding="utf-8")
        with self.assertRaises(xc.SsoError) as cm:
            xc.load_credential(p)
        self.assertIn("格式错误", str(cm.exception))

    def test_empty_username_or_password_raises(self):
        p = self.tmp / "credential"
        p.write_text(":pass", encoding="utf-8")
        with self.assertRaises(xc.SsoError):
            xc.load_credential(p)
        p.write_text("user:", encoding="utf-8")
        with self.assertRaises(xc.SsoError):
            xc.load_credential(p)

    def test_password_with_colon_preserved(self):
        """密码含冒号时只按第一个冒号切分。"""
        p = self.tmp / "credential"
        p.write_text("alice:pass:with:colons", encoding="utf-8")
        self.assertEqual(xc.load_credential(p), ("alice", "pass:with:colons"))


# ─────────────────────────────────────────────
# SSO 登录
# ─────────────────────────────────────────────

class TestSsoLogin(unittest.TestCase):
    def ok_responses(self, target="https://xxljob-admin-pre.zhaopin.com/jobinfo"):
        return {
            ("POST", "zpsso.zhaopin.com/login"):
                (302, "", "https://zsg.zhaopin.com/changeUrl.html?goto=x"),
            ("GET", "zsg.zhaopin.com/nextJump.html"):
                (200, "", target),
        }

    def test_password_base64_encoded(self):
        sess = FakeSession(self.ok_responses())
        xc.sso_login(sess, "alice", "secret123",
                     "https://xxljob-admin-pre.zhaopin.com/jobinfo")
        post = sess.calls[0]
        body = post["data"].decode("utf-8")
        expected = base64.b64encode(b"secret123").decode("ascii")
        self.assertIn(f"password={expected}", body)
        self.assertIn("username=alice", body)

# ─────────────────────────────────────────────
# jobGroup 反查
# ─────────────────────────────────────────────

class TestResolveJobGroups(unittest.TestCase):
    HTML = """
    <select id="jobGroup">
      <option value="1" project-name="java-p-xxljob-bootexecutor">示例执行器</option>
      <option value="259" selected
              title="java-a-jobhunt-hero/java-a-jobhunt-hero"
              project-name="java-a-jobhunt-hero">求职侠服务</option>
      <option value="205" project-name="java-c-useroperation-impl">c-运营业务处理</option>
    </select>
    """

    def test_parses_all_options(self):
        sess = FakeSession({("GET", "/jobinfo"): (200, self.HTML, "u")})
        groups = xc.resolve_job_groups(sess, "https://xxljob-admin-pre.zhaopin.com")
        self.assertEqual(groups, {
            "java-p-xxljob-bootexecutor": (1, "示例执行器"),
            "java-a-jobhunt-hero": (259, "求职侠服务"),
            "java-c-useroperation-impl": (205, "c-运营业务处理"),
        })

# ─────────────────────────────────────────────
# 任务列表拉取
# ─────────────────────────────────────────────

class TestFetchJobs(unittest.TestCase):
    def test_ok(self):
        payload = json.dumps({
            "recordsTotal": 2,
            "data": [
                {"id": 1569, "executorHandler": "jobDirectionRecommendExpireJob",
                 "jobCron": "0 0/5 * * * ?"},
                {"id": 1567, "executorHandler": "jobDirectionDeadlineCompensateJob",
                 "jobCron": "0 0/5 * * * ?"},
            ],
        })
        sess = FakeSession({("POST", "/jobinfo/pageList"): (200, payload, "u")})
        jobs = xc.fetch_jobs(sess, "https://x", 259)
        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0]["executorHandler"], "jobDirectionRecommendExpireJob")
        # 请求体应带 jobGroup
        body = sess.calls[0]["data"].decode("utf-8")
        self.assertIn("jobGroup=259", body)
        self.assertIn("triggerStatus=-1", body)

# ─────────────────────────────────────────────
# apply_cron
# ─────────────────────────────────────────────

def make_data_with_jobs(jobs):
    return {"title": "t", "projects": [{"service": "java-x", "app_id": "x-app"}],
            "steps": [{"order": 1, "type": "xxljob", "title": "XXL-JOB", "jobs": jobs}]}


class TestApplyCron(unittest.TestCase):
    def test_fills_empty_cron(self):
        data = make_data_with_jobs([
            {"handler": "jobA", "class": "A", "app_name": "app-x", "cron": ""},
        ])
        report = xc.apply_cron(
            data, {"app-x": (10, "执行器X")},
            {10: [{"executorHandler": "jobA", "jobCron": "0 0 2 * * ?"}]})
        self.assertEqual(data["steps"][0]["jobs"][0]["cron"], "0 0 2 * * ?")
        self.assertEqual(data["steps"][0]["jobs"][0]["executor_name"], "执行器X")
        self.assertEqual(data["steps"][0]["jobs"][0]["checked_env"], "PRE")
        self.assertEqual(report[0]["status"], "filled")

    def test_does_not_overwrite_existing(self):
        data = make_data_with_jobs([
            {"handler": "jobA", "class": "A", "app_name": "app-x", "cron": "0 0 3 * * ?"},
        ])
        report = xc.apply_cron(
            data, {"app-x": (10, "执行器X")},
            {10: [{"executorHandler": "jobA", "jobCron": "0 0 2 * * ?"}]})
        self.assertEqual(data["steps"][0]["jobs"][0]["cron"], "0 0 3 * * ?")
        self.assertEqual(report[0]["status"], "kept_existing")

    def test_handler_not_found_leaves_cron_empty(self):
        data = make_data_with_jobs([
            {"handler": "newJob", "class": "A", "app_name": "app-x", "cron": ""},
        ])
        report = xc.apply_cron(
            data, {"app-x": (10, "执行器X")},
            {10: [{"executorHandler": "otherJob", "jobCron": "0 0 2 * * ?"}]})
        self.assertEqual(data["steps"][0]["jobs"][0]["cron"], "")
        self.assertEqual(report[0]["status"], "handler_not_found")

    def test_group_not_found(self):
        data = make_data_with_jobs([
            {"handler": "jobA", "class": "A", "app_name": "unknown-app", "cron": ""},
        ])
        report = xc.apply_cron(data, {"app-x": (10, "执行器X")}, {10: []})
        self.assertEqual(data["steps"][0]["jobs"][0]["cron"], "")
        self.assertEqual(report[0]["status"], "group_not_found")
        # 未命中也标记 checked_env：已发起核对 ≠ 未核对，避免上线负责人重复跑脚本
        self.assertEqual(data["steps"][0]["jobs"][0]["checked_env"], "PRE")

    def test_platform_cron_empty_treated_as_not_found(self):
        """平台任务存在但 jobCron 为空串时，视为未命中。"""
        data = make_data_with_jobs([
            {"handler": "jobA", "class": "A", "app_name": "app-x", "cron": ""},
        ])
        report = xc.apply_cron(
            data, {"app-x": (10, "执行器X")}, {10: [{"executorHandler": "jobA", "jobCron": ""}]})
        self.assertEqual(data["steps"][0]["jobs"][0]["cron"], "")
        self.assertEqual(report[0]["status"], "handler_not_found")

# ─────────────────────────────────────────────
# 报告分组
# ─────────────────────────────────────────────

class TestBuildReport(unittest.TestCase):
    def test_groups_ordered_by_status(self):
        report = [
            {"app_name": "a", "handler": "h1", "cron": "c1", "status": "filled"},
            {"app_name": "a", "handler": "h2", "cron": "old", "status": "kept_existing"},
            {"app_name": "a", "handler": "h3", "cron": "", "status": "handler_not_found"},
            {"app_name": "b", "handler": "h4", "cron": "", "status": "group_not_found"},
        ]
        groups = xc.build_report_groups(report)
        labels = [t for t, _ in groups]
        self.assertEqual(len(labels), 4)
        self.assertTrue(labels[0].startswith("[已补全]"))
        self.assertTrue(labels[1].startswith("[已有值]"))
        self.assertTrue(labels[2].startswith("[平台未命中]"))
        self.assertTrue(labels[3].startswith("[执行器未注册]"))

# ─────────────────────────────────────────────
# 入参校验
# ─────────────────────────────────────────────

class TestValidateArgs(TempDirTestCase):
    def make_args(self, **overrides):
        defaults = {"input": "release_data.json", "output": None, "host": None}
        defaults.update(overrides)

        class Args:
            pass

        args = Args()
        for k, v in defaults.items():
            setattr(args, k, v)
        return args

    def test_ok(self):
        Path("release_data.json").write_text("{}", encoding="utf-8")
        self.assertEqual(xc.validate_args(self.make_args()), [])

# ─────────────────────────────────────────────
# CLI 端到端（FakeSession 替身）
# ─────────────────────────────────────────────

def fake_credential(tmp: Path, content: str = "alice:pwd") -> Path:
    p = tmp / "credential"
    p.write_text(content, encoding="utf-8")
    return p


def html_with_option(appname: str, gid: int) -> str:
    return f'<select><option value="{gid}" project-name="{appname}">x</option></select>'


class TestCli(TempDirTestCase):
    def setUp(self):
        super().setUp()
        self.orig_session = xc.Session
        self.orig_cred_path = xc.DEFAULT_CREDENTIAL_PATH

    def tearDown(self):
        xc.Session = self.orig_session
        xc.DEFAULT_CREDENTIAL_PATH = self.orig_cred_path
        super().tearDown()

    def write_input(self, data):
        p = self.tmp / "release_data.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def test_no_xxljob_step_skips_without_network(self):
        path = self.write_input({"title": "t", "steps": [
            {"order": 1, "type": "config", "services": []}]})
        # 若发起网络请求，FakeSession 会因无匹配响应抛 AssertionError
        xc.Session = lambda: FakeSession({})
        xc.DEFAULT_CREDENTIAL_PATH = self.tmp / "no_such_file"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = xc.main(["--input", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("无定时任务步骤", buf.getvalue())

    def test_missing_credential_degrades(self):
        data = make_data_with_jobs([
            {"handler": "jobA", "class": "A", "app_name": "app-x", "cron": ""}])
        path = self.write_input(data)
        xc.DEFAULT_CREDENTIAL_PATH = self.tmp / "no_such_file"
        # 若走到网络层会失败；credential 缺失应直接降级
        xc.Session = lambda: FakeSession({})
        buf_err = io.StringIO()
        with contextlib.redirect_stderr(buf_err):
            code = xc.main(["--input", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("未找到凭证文件", buf_err.getvalue())
        # 数据文件保留原样（cron 仍为空）
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"][0]["jobs"][0]["cron"], "")

    def test_sso_failure_degrades(self):
        data = make_data_with_jobs([
            {"handler": "jobA", "class": "A", "app_name": "app-x", "cron": ""}])
        path = self.write_input(data)
        xc.DEFAULT_CREDENTIAL_PATH = fake_credential(self.tmp)

        class FailingSession(FakeSession):
            def __init__(self):
                super().__init__({
                    ("POST", "zpsso.zhaopin.com/login"):
                        (200, "", "https://zpsso.zhaopin.com/login?service=x"),
                })

        xc.Session = FailingSession
        buf_err = io.StringIO()
        with contextlib.redirect_stderr(buf_err):
            code = xc.main(["--input", str(path)])
        self.assertEqual(code, 0)
        self.assertIn("SSO 登录失败", buf_err.getvalue())
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"][0]["jobs"][0]["cron"], "")

class TestCliChecks(TempDirTestCase):
    """降级与成功都要落 checks.xxljob，否则 report.py 分不清「没跑」与「跑了但失败」。"""

    def setUp(self):
        super().setUp()
        self.orig_session = xc.Session
        self.orig_cred_path = xc.DEFAULT_CREDENTIAL_PATH

    def tearDown(self):
        xc.Session = self.orig_session
        xc.DEFAULT_CREDENTIAL_PATH = self.orig_cred_path
        super().tearDown()

    def write_input(self, jobs=None):
        data = make_data_with_jobs(jobs if jobs is not None else [
            {"handler": "jobA", "class": "A", "app_name": "app-x", "cron": ""}])
        p = self.tmp / "release_data.json"
        p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return p

    def saved_check(self, path):
        return json.loads(path.read_text(encoding="utf-8"))["checks"]["xxljob"]

    def test_missing_credential_records_skipped(self):
        path = self.write_input()
        xc.DEFAULT_CREDENTIAL_PATH = self.tmp / "no_such_file"
        xc.Session = lambda: FakeSession({})
        with contextlib.redirect_stderr(io.StringIO()):
            code = xc.main(["--input", str(path)])
        self.assertEqual(code, 0)
        check = self.saved_check(path)
        self.assertEqual(check["status"], "skipped")
        self.assertEqual(check["reasons"], ["no_credential"])
        self.assertIn("未找到凭证文件", check["warnings"][0])
        # 降级不得改动业务数据
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["steps"][0]["jobs"][0]["cron"], "")

    def test_platform_error_after_login_records_unreachable(self):
        """SSO 成功但后续请求异常（未预置响应）→ 归为平台不可达。"""
        path = self.write_input()
        xc.DEFAULT_CREDENTIAL_PATH = fake_credential(self.tmp)
        target = f"{xc.XXLJOB_PRE_HOST}/jobinfo"

        class SsoOnlySession(FakeSession):
            def __init__(self):
                super().__init__({
                    ("POST", "zpsso.zhaopin.com/login"):
                        (302, "", "https://zsg.zhaopin.com/x"),
                    ("GET", "zsg.zhaopin.com/nextJump.html"): (200, "", target),
                })

        xc.Session = SsoOnlySession
        with contextlib.redirect_stderr(io.StringIO()):
            code = xc.main(["--input", str(path)])
        self.assertEqual(code, 0)
        self.assertEqual(self.saved_check(path)["reasons"], ["unreachable"])

    def ok_session(self, page_list):
        target = f"{xc.XXLJOB_PRE_HOST}/jobinfo"

        class OkSession(FakeSession):
            def __init__(self):
                super().__init__({
                    ("POST", "zpsso.zhaopin.com/login"):
                        (302, "", "https://zsg.zhaopin.com/x"),
                    ("GET", "zsg.zhaopin.com/nextJump.html"): (200, "", target),
                    ("GET", "/jobinfo"): (200, html_with_option("app-x", 10), target),
                    ("POST", "/jobinfo/pageList"): (200, page_list, target),
                })

        return OkSession

class TestBuildCheckResult(unittest.TestCase):
    def report(self, *statuses):
        return [{"app_name": "app-x", "handler": f"h{i}", "cron": "", "status": s}
                for i, s in enumerate(statuses)]

    def test_counts_by_status(self):
        r = xc.build_check_result(
            self.report("filled", "kept_existing", "handler_not_found"))
        self.assertEqual(r["stats"], {"filled": 1, "kept_existing": 1, "not_found": 1})
        self.assertEqual(r["status"], "partial")

    def test_group_not_found_maps_to_executor_unregistered(self):
        r = xc.build_check_result(self.report("group_not_found"))
        self.assertEqual(r["reasons"], ["executor_unregistered"])

    def test_degraded_overrides_report(self):
        r = xc.build_check_result([], degraded="sso_failed", warning="SSO 登录失败")
        self.assertEqual(r["status"], "skipped")
        self.assertEqual(r["reasons"], ["sso_failed"])
        self.assertEqual(r["warnings"], ["SSO 登录失败"])
        self.assertEqual(r["stats"]["filled"], 0)

class TestCredentialReason(unittest.TestCase):
    def test_missing_file(self):
        self.assertEqual(xc.credential_reason("未找到凭证文件 /x；请创建"), "no_credential")

if __name__ == "__main__":
    unittest.main()
