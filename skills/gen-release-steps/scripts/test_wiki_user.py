#!/usr/bin/env python3
"""
test_wiki_user.py — wiki_user.py 的测试。

只覆盖降级与异常路径，夹具全是占位值：
- read_credential：正常拼 Basic 头
- search_usernames：返回体非 JSON 时抛 WikiUserError
- resolve_userkey：凭证缺失降级、搜不到降级、wiki 异常降级
- resolve_users：凭证只读一次、整批降级、告警汇总
- urlopen_text：HTTP 错误统一包成 WikiUserError

测试均不触达真实 wiki：fetcher 以替身注入。夹具里的账号与 userkey 都是占位值，
不锚定任何真实 wiki 账号（姓名以本团队成员作示例），因此成功路径（取到 userkey、同名消歧、批量解析）不在覆盖内。
"""

import base64
import importlib.util
import json
import re
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "wiki_user", SCRIPT_DIR / "wiki_user.py")
wu = importlib.util.module_from_spec(spec)
sys.modules["wiki_user"] = wu
spec.loader.exec_module(wu)

AUTH = "Basic dGVzdDp0ZXN0"


def entry(title, username):
    """构造 prototype 搜索返回体里的一条结果。"""
    return {"title": title, "wikiLink": f"[~{username}]"}


class FakeWiki:
    """按 URL 路由的 fetcher 替身，记录全部调用便于断言请求次数。"""

    def __init__(self, search=None, userkeys=None, content=(), error=None):
        self.search = search or {}
        self.userkeys = userkeys or {}
        self.content = set(content)
        self.error = error
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append(url)
        if self.error and self.error in url:
            raise wu.WikiUserError(f"模拟 wiki 故障：{url}")
        if "/rest/prototype/1/search/user" in url:
            name = urllib.parse.unquote(url.split("query=", 1)[1])
            return json.dumps({"totalSize": len(self.search.get(name, [])),
                               "result": list(self.search.get(name, []))})
        if "/rest/api/content/search" in url:
            cql = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["cql"][0]
            username = re.search(r'creator="([^"]+)"', cql).group(1)
            hit = username in self.content
            return json.dumps({"results": [{"title": "某页"}] if hit else []})
        if "/rest/api/user?" in url:
            username = urllib.parse.unquote(
                urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["username"][0])
            if username not in self.userkeys:
                return json.dumps({"type": "unknown", "username": username})
            return json.dumps({"type": "known", "username": username,
                               "userKey": self.userkeys[username],
                               "displayName": username})
        raise AssertionError(f"未预置的 URL：{url}")


class TestReadCredential(unittest.TestCase):

    def write(self, text):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".credential",
                                          delete=False, encoding="utf-8")
        tmp.write(text)
        tmp.close()
        self.addCleanup(Path(tmp.name).unlink)
        return Path(tmp.name)

    def test_builds_basic_header(self):
        auth = wu.read_credential(self.write("jia.fang:secret\n"))
        expected = "Basic " + base64.b64encode(b"jia.fang:secret").decode("ascii")
        self.assertEqual(auth, expected)


class TestSearchUsernames(unittest.TestCase):

    def test_invalid_json_raises(self):
        with self.assertRaises(wu.WikiUserError):
            wu.search_usernames("x", AUTH, lambda url, headers: "<html>not json")


class TestResolveUserkey(unittest.TestCase):

    def happy_fake(self):
        return FakeWiki(search={"王迪": [entry("王迪", "user.a")]},
                        userkeys={"user.a": "key-a"})

    def test_missing_credential_degrades_to_plain_text(self):
        """本机可能真有凭证，因此把 read_credential 打成返回 None 再断言降级。"""
        fake = self.happy_fake()
        with mock.patch.object(wu, "read_credential", return_value=None):
            key, _username, warns = wu.resolve_userkey("王迪", None, fake)
        self.assertIsNone(key)
        self.assertEqual(fake.calls, [], "无凭证时不该发起任何请求")
        self.assertTrue(any("纯文本姓名" in w for w in warns))

    def test_name_not_found_degrades(self):
        fake = self.happy_fake()
        key, _username, warns = wu.resolve_userkey("查无此人", AUTH, fake)
        self.assertIsNone(key)
        self.assertTrue(any("未搜到" in w for w in warns))

    def test_wiki_error_degrades(self):
        fake = FakeWiki(error="/search/user")
        key, _username, warns = wu.resolve_userkey("王迪", AUTH, fake)
        self.assertIsNone(key)
        self.assertTrue(any("解析 @人 失败" in w for w in warns))


class TestResolveUsers(unittest.TestCase):

    def fake(self):
        return FakeWiki(
            search={"王迪": [entry("王迪", "user.a")],
                    "张晓龙": [entry("张晓龙", "user.b")]},
            userkeys={"user.a": "key-a", "user.b": "key-b"},
            content={"user.a"})

    def test_missing_credential_read_once_and_degrades_all(self):
        fake = self.fake()
        with mock.patch.object(wu, "read_credential", return_value=None) as rc:
            cache, warns = wu.resolve_users(["王迪", "张晓龙"], None, fake)
        self.assertEqual(rc.call_count, 1)
        self.assertEqual(cache, {"王迪": None, "张晓龙": None})
        self.assertEqual(fake.calls, [])
        self.assertEqual(len(warns), 2)


class TestUropenText(unittest.TestCase):

    def test_http_error_wrapped(self):
        with mock.patch.object(urllib.request, "urlopen",
                               side_effect=urllib.error.HTTPError(
                                   "u", 401, "Unauthorized", {}, None)):
            with self.assertRaises(wu.WikiUserError) as ctx:
                wu.urlopen_text("https://wiki.zhaopin.com/x", {})
        self.assertIn("401", str(ctx.exception))

if __name__ == "__main__":
    unittest.main()
