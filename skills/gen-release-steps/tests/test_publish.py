#!/usr/bin/env python3
"""
publish.py 的测试。

运行方式：
    python3 -m unittest skills/backend/gen-release-steps/tests/test_publish.py

约束：严禁真实调用 wiki 接口。
- 参数校验 / 凭证预检：以子进程方式运行脚本（临时普通目录，非 git 仓库，HOME 指向临时目录）。
- 发布决策逻辑：用 FakeSession 在进程内 mock 全部 HTTP 交互。
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from types import SimpleNamespace

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "publish.py"
WIKI_BASE = "https://wiki.zhaopin.com"


def load_publish_module():
    spec = importlib.util.spec_from_file_location("gen_release_steps_publish", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


publish = load_publish_module()


class FakeResponse:
    """模拟 requests.Response，仅包含脚本用到的属性。"""

    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.text = text

    def json(self):
        return self._payload


class FakeSession:
    """按路由表返回预设响应（或抛出异常），并记录全部调用。"""

    def __init__(self, routes):
        # routes: [(method, url 子串, FakeResponse | Exception), ...]，按顺序首个命中生效
        self.routes = routes
        self.calls = []  # [(method, url, json_payload), ...]

    def _dispatch(self, method, url, payload=None):
        self.calls.append((method, url, payload))
        for route_method, url_part, response in self.routes:
            if route_method == method and url_part in url:
                if isinstance(response, Exception):
                    raise response
                return response
        raise AssertionError(f"未预设的 HTTP 调用: {method} {url}")

    def get(self, url, **kwargs):
        return self._dispatch("GET", url)

    def post(self, url, json=None, **kwargs):
        return self._dispatch("POST", url, json)

    def put(self, url, json=None, **kwargs):
        return self._dispatch("PUT", url, json)

    def calls_of(self, method):
        return [c for c in self.calls if c[0] == method]


def make_args(parent_id="123", title="53.3 上线步骤", input_file="page_body.xml", update=False):
    return SimpleNamespace(parent_id=parent_id, title=title, input=input_file, update=update)


CHILD_URL_PART = "/rest/api/content/123/child/page"
SPACE_URL_PART = "/rest/api/content/123?expand=space"
EMPTY_CHILDREN = {"results": [], "size": 0, "totalSize": 0}


class PublishDecisionTest(unittest.TestCase):
    """发布决策逻辑：同名跳过 / --update 更新 / 新建，全部 mock HTTP。"""

    def _write_input(self, tmp: Path, content="<p>release body</p>") -> Path:
        input_file = tmp / "page_body.xml"
        input_file.write_text(content, encoding="utf-8")
        return input_file

    def _run(self, session, args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = publish.run(args, session)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_creates_page_when_no_same_title_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            input_file = self._write_input(Path(tmp))
            routes = [
                ("GET", CHILD_URL_PART, FakeResponse(payload=EMPTY_CHILDREN)),
                ("GET", SPACE_URL_PART, FakeResponse(payload={"space": {"key": "DEV"}})),
                ("POST", "/rest/api/content", FakeResponse(status_code=200, payload={
                    "id": "999",
                    "_links": {"base": WIKI_BASE, "webui": "/spaces/DEV/pages/999/release"},
                })),
            ]
            session = FakeSession(routes)
            code, out, err = self._run(session, make_args(input_file=str(input_file)))

        self.assertEqual(code, 0, err)
        posts = session.calls_of("POST")
        self.assertEqual(len(posts), 1)
        method, url, payload = posts[0]
        self.assertEqual(url, f"{WIKI_BASE}/rest/api/content")
        self.assertEqual(payload["type"], "page")
        self.assertEqual(payload["title"], "53.3 上线步骤")
        self.assertEqual(payload["space"], {"key": "DEV"})
        self.assertEqual(payload["ancestors"], [{"id": 123}])
        self.assertEqual(payload["body"]["storage"]["value"], "<p>release body</p>")
        self.assertEqual(payload["body"]["storage"]["representation"], "storage")
        # 输出完整页面 URL（_links.webui 拼接）
        self.assertIn(f"{WIKI_BASE}/spaces/DEV/pages/999/release", out)

    def test_create_failure_with_parent_not_found(self):
        routes = [("GET", CHILD_URL_PART, FakeResponse(status_code=404, text="not found"))]
        session = FakeSession(routes)
        with tempfile.TemporaryDirectory() as tmp:
            input_file = self._write_input(Path(tmp))
            code, out, err = self._run(session, make_args(input_file=str(input_file)))

        self.assertEqual(code, 1)
        self.assertIn("父页面", err)


class CliTestBase(unittest.TestCase):
    """以子进程方式运行脚本：临时普通目录（非 git 仓库），HOME 指向临时目录。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)
        self.home = self.dir / "home"
        self.home.mkdir()
        # publish.py 经 team_profile 读统一配置：临时 HOME 下也需配置读取器与配置文件
        zhaopin_dir = self.home / ".zhaopin"
        zhaopin_dir.mkdir(parents=True, exist_ok=True)
        real_zhaopin = Path.home() / ".zhaopin"
        for name in ("team_config.py", "team-config.yaml"):
            src = real_zhaopin / name
            if src.is_file():
                shutil.copy(src, zhaopin_dir / name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_script(self, *cli_args, input_content=None, credential=None):
        env = dict(os.environ)
        env["HOME"] = str(self.home)
        env.pop("PYTHONPATH", None)
        if input_content is not None:
            (self.dir / "page_body.xml").write_text(input_content, encoding="utf-8")
        if credential is not None:
            zhaopin_dir = self.home / ".zhaopin"
            zhaopin_dir.mkdir(parents=True, exist_ok=True)
            (zhaopin_dir / "credential").write_text(credential, encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(SCRIPT), *cli_args],
            cwd=str(self.dir), env=env, capture_output=True, text=True, timeout=30,
        )


class PageTitleTest(unittest.TestCase):
    """build_page_title / derive_title：wiki 标题 = 当前日期 + 需求标题。"""

    def test_date_plus_requirement_content(self):
        data = {"title": "master 上线步骤",
                "requirement": {"content": "求职方向探索推荐"}}
        self.assertEqual(publish.build_page_title(data, now=date(2026, 9, 4)),
                         "2026-09-04 求职方向探索推荐")

class ArgValidationTest(CliTestBase):
    """入参校验：任何远端请求前执行，失败一次性报全。"""

    def test_omitted_title_derived_from_requirement_content(self):
        """--title 缺省时从 requirement.content 推导，入参校验通过（走到凭证预检而非报 --title）。"""
        (self.dir / "release_data.json").write_text(json.dumps(
            {"title": "master 上线步骤",
             "requirement": {"content": "求职方向探索推荐"}}, ensure_ascii=False), encoding="utf-8")
        result = self.run_script("--parent-id", "123", input_content="<p/>")
        self.assertNotIn("--title", result.stderr)
        self.assertEqual(result.returncode, 1)

    def test_zero_parent_id_rejected(self):
        result = self.run_script("--parent-id", "0", "--title", "t", input_content="<p/>")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--parent-id", result.stderr)

    def test_negative_parent_id_rejected(self):
        result = self.run_script("--parent-id", "-5", "--title", "t", input_content="<p/>")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--parent-id", result.stderr)

    def test_empty_title_rejected(self):
        result = self.run_script("--parent-id", "123", "--title", "   ", input_content="<p/>")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--title", result.stderr)

    def test_missing_input_file_rejected(self):
        result = self.run_script("--parent-id", "123", "--title", "t")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("page_body.xml", result.stderr)


class CredentialPrecheckTest(CliTestBase):
    """凭证预检：~/.zhaopin/credential 缺失或格式错误时提示创建并非零退出。"""

    def test_missing_credential_prompts_creation(self):
        result = self.run_script("--parent-id", "123", "--title", "t", input_content="<p/>")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(".zhaopin/credential", result.stderr)
        # 给出创建指引（内容格式为 wiki 用户名:密码）
        self.assertIn("username", result.stderr.lower())

    def test_bad_credential_format_rejected(self):
        result = self.run_script("--parent-id", "123", "--title", "t",
                                 input_content="<p/>", credential="no-colon-here")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("username:password", result.stderr)


class PublishCheckTest(unittest.TestCase):
    """发布结果写入 checks.publish：让 report.py 能区分「没发布」与「发布失败」。

    发布状态只有 publish.py 自己知道，不写进数据文件的话，报告只能按「未提供父页面 ID」
    兜底——发布真失败时这个结论是错的，会把人引向错误的补救动作。
    """

    def _prepare(self, tmp: Path, data=None) -> tuple:
        input_file = tmp / "page_body.xml"
        input_file.write_text("<p>release body</p>", encoding="utf-8")
        if data is not None:
            (tmp / "release_data.json").write_text(
                json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return input_file

    def _run(self, session, args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = publish.run(args, session)
        return code, stdout.getvalue(), stderr.getvalue()

    def _read_check(self, tmp: Path) -> dict:
        saved = json.loads((tmp / "release_data.json").read_text(encoding="utf-8"))
        return saved["checks"]["publish"]

    def _create_routes(self):
        return [
            ("GET", CHILD_URL_PART, FakeResponse(payload=EMPTY_CHILDREN)),
            ("GET", SPACE_URL_PART, FakeResponse(payload={"space": {"key": "DEV"}})),
            ("POST", "/rest/api/content", FakeResponse(payload={
                "id": "999",
                "_links": {"base": WIKI_BASE, "webui": "/spaces/DEV/pages/999/release"},
            })),
        ]

    def test_created_writes_status_and_url(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            input_file = self._prepare(tmp, {"title": "53.3 上线步骤", "projects": []})
            code, out, err = self._run(FakeSession(self._create_routes()),
                                       make_args(input_file=str(input_file)))
            self.assertEqual(code, 0, err)
            check = self._read_check(tmp)

        self.assertEqual(check["status"], "created")
        self.assertEqual(check["url"], f"{WIKI_BASE}/spaces/DEV/pages/999/release")

    def test_invalid_data_file_does_not_block_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            input_file = self._prepare(tmp)
            (tmp / "release_data.json").write_text("{ 不是合法 JSON", encoding="utf-8")
            code, _, err = self._run(FakeSession(self._create_routes()),
                                     make_args(input_file=str(input_file)))

            self.assertEqual(code, 0, err)
            self.assertIn("release_data.json", err)
            # 原文件不被破坏
            self.assertEqual((tmp / "release_data.json").read_text(encoding="utf-8"),
                             "{ 不是合法 JSON")

if __name__ == "__main__":
    unittest.main()
