#!/usr/bin/env python3
"""preview.py 单元测试：Confluence XHTML → 本地 HTML 预览。"""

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
    "preview", SCRIPT_DIR / "preview.py")
pv = importlib.util.module_from_spec(spec)
sys.modules["preview"] = pv
spec.loader.exec_module(pv)


STATUS_MACRO = ('<ac:structured-macro ac:name="status" ac:schema-version="1" '
                'ac:macro-id="m1"><ac:parameter ac:name="title">新增</ac:parameter>'
                '<ac:parameter ac:name="colour">Blue</ac:parameter>'
                '</ac:structured-macro>')

EXPAND_MACRO = ('<ac:structured-macro ac:name="expand" ac:schema-version="1" '
                'ac:macro-id="m2"><ac:parameter ac:name="title">完整值</ac:parameter>'
                '<ac:rich-text-body><code>{"a": 1}</code></ac:rich-text-body>'
                '</ac:structured-macro>')

CODE_MACRO = ('<ac:structured-macro ac:name="code" ac:schema-version="1" '
              'ac:macro-id="m3"><ac:parameter ac:name="title">a.sql</ac:parameter>'
              '<ac:parameter ac:name="language">sql</ac:parameter>'
              '<ac:plain-text-body><![CDATA[ALTER TABLE t ADD c INT;]]></ac:plain-text-body>'
              '</ac:structured-macro>')

INFO_MACRO = ('<ac:structured-macro ac:name="info" ac:schema-version="1" '
              'ac:macro-id="m4"><ac:parameter ac:name="title">上线概览</ac:parameter>'
              '<ac:rich-text-body><table><tr><td>x</td></tr></table></ac:rich-text-body>'
              '</ac:structured-macro>')

TASK_LIST = ('<ac:task-list><ac:task><ac:task-id>1</ac:task-id>'
             '<ac:task-status>incomplete</ac:task-status>'
             '<ac:task-body>1、数据库脚本</ac:task-body></ac:task></ac:task-list>')

# 姓名以本团队成员作示例；苏晏为示例占位人名（非本团队成员）
RELEASE_DATA = {
    "title": "53.3 上线步骤",
    "requirement": {
        "product_owner": {"name": "王迪", "userkey": "key-a",
                          "username": "user.a"},
        "developers": [{"name": "张钗", "userkey": "key-b"}, "苏晏"],
        "testers": [{"name": "张萌"}],
    },
}


class TestConvert(unittest.TestCase):
    def test_status_macro_becomes_badge(self):
        out = pv.to_html(STATUS_MACRO)
        self.assertIn("新增", out)
        self.assertIn("#3572B0", out)
        self.assertNotIn("ac:structured-macro", out)

class TestLoadUserNames(unittest.TestCase):
    """从同目录 release_data.json 建 userkey → 姓名映射（只读，不改）。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="preview-names-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_collects_only_persons_with_userkey(self):
        path = self.tmp / "release_data.json"
        path.write_text(json.dumps(RELEASE_DATA, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(pv.load_user_names(path),
                         {"key-a": "王迪", "key-b": "张钗"})

    def test_missing_or_invalid_file_returns_empty(self):
        self.assertEqual(pv.load_user_names(self.tmp / "nope.json"), {})
        bad = self.tmp / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        self.assertEqual(pv.load_user_names(bad), {})

class TestCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="preview-test-"))
        self._old_cwd = os.getcwd()
        os.chdir(self.tmp)

    def tearDown(self):
        os.chdir(self._old_cwd)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_main_writes_default_output(self):
        src = self.tmp / "page_body.xml"
        src.write_text(f"<h2>标题</h2>{STATUS_MACRO}", encoding="utf-8")
        code = pv.main(["--input", str(src)])
        self.assertEqual(code, 0)
        out = self.tmp / "preview.html"
        self.assertTrue(out.is_file())
        self.assertIn("标题", out.read_text(encoding="utf-8"))

if __name__ == "__main__":
    unittest.main()
