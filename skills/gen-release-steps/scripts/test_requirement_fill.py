#!/usr/bin/env python3
"""
test_requirement_fill.py — requirement_fill.py 的测试。

覆盖：
- split_list：中英文逗号、去重保序、空项丢弃
- parse_dws_names：正常提取、非法 JSON、缺字段跳过
- resolve_names：--names 命中不调 dws、dws 失败降级、部分 ID 未解析告警
- validate_args：task-id 缺失/非法、executor-id 含逗号、developer-ids 含空白、
  --usernames 格式
- 人员对象与空缺判定：is_blank / build_person / person_name / summarize_persons /
  parse_username_overrides
- build_requirement：doc_url 拼接、执行者解析不到时不填产品、研发去重保序、
  解析到 userkey 时写 @人、未解析到时退为纯文本姓名
- apply_requirement：只填空缺，已有值（含列表）不覆盖；已有人员仅缺 userkey 时
  升级为 @提及（包括旧版产物的纯字符串姓名），姓名不同则不动
- CLI 端到端：--names 离线写入、--no-wiki 不查 wiki、--usernames 透传、
  dws 不可用降级、写入后仍满足 schema

测试均不触达真实 dws / wiki / 网络：runner 与 wiki 解析以替身注入，CLI 用例默认 --no-wiki。
"""

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "requirement_fill", SCRIPT_DIR / "requirement_fill.py")
rf = importlib.util.module_from_spec(spec)
sys.modules["requirement_fill"] = rf
spec.loader.exec_module(rf)

TASK_ID = "6a5f426b40e7cb045a2f1cd0"
DWS_PAYLOAD = json.dumps({"result": [
    {"orgEmployeeModel": {"orgUserId": "8600052427111381", "orgUserName": "王迪"}},
    {"orgEmployeeModel": {"orgUserId": "YIF00nYEttx2zJ", "orgUserName": "张钗"}},
    {"orgEmployeeModel": {"orgUserId": "8600045155001051", "orgUserName": "张晓龙"}},
    {"orgEmployeeModel": {"orgUserId": "8600015110144102", "orgUserName": "苏晏"}},
    {"isAdmin": False},
]})

# wiki_user.resolve_users 的结果形状：命中给 {userkey,username}，失败给 None
# （张晓龙模拟同名歧义未定夺，苏晏模拟压根没查到，两者都应退为纯文本）
# 姓名以本团队成员作示例，账号均为示例占位（.example）；苏晏为示例占位人名（非本团队成员）
WIKI_USERS = {
    "王迪": {"userkey": "key-a", "username": "user.a"},
    "张钗": {"userkey": "key-b", "username": "zhangchai.example"},
    "张晓龙": None,
    "张萌": {"userkey": "key-huang", "username": "zhangmeng.example"},
}


def p(name, userkey=None, username=None):
    """构造期望的人员对象（无 userkey 即纯文本降级形态）。"""
    out = {"name": name}
    if userkey:
        out["userkey"] = userkey
        if username:
            out["username"] = username
    return out


def make_args(**overrides):
    """构造 main() 所需的 argparse.Namespace（默认 --no-wiki，不触达真实 wiki）。"""
    base = dict(input="release_data.json", task_id=TASK_ID, content=None,
                executor_id=None, developer_ids=None, tester_names=None,
                usernames=None, no_wiki=True, names=None, output=None)
    base.update(overrides)
    return rf.argparse.Namespace(**base)


def minimal_data():
    return {
        "title": "release_26.08 上线步骤",
        "projects": [{"service": "java-a-jobhunt-hero", "app_id": "a-jobhunt-hero"}],
        "steps": [{"order": 1, "type": "manual", "title": "数据库脚本"}],
    }


class TestSplitList(unittest.TestCase):
    def test_splits_cn_and_en_comma(self):
        self.assertEqual(rf.split_list("张钗,苏晏，张晓龙"), ["张钗", "苏晏", "张晓龙"])

class TestParseDwsNames(unittest.TestCase):
    def test_extracts_org_user_pairs(self):
        names = rf.parse_dws_names(DWS_PAYLOAD)
        self.assertEqual(names, {
            "8600052427111381": "王迪", "YIF00nYEttx2zJ": "张钗",
            "8600045155001051": "张晓龙", "8600015110144102": "苏晏"})

    def test_invalid_json_raises(self):
        with self.assertRaises(rf.DwsError):
            rf.parse_dws_names("not json")

class TestResolveNames(unittest.TestCase):
    def test_preloaded_hits_skip_dws(self):
        """--names 全部命中时不得调用 dws。"""
        def boom(_ids):
            raise AssertionError("不应调用 dws")
        names, warnings = rf.resolve_names(
            ["u1"], runner=boom, preloaded={"u1": "张三"})
        self.assertEqual(names, {"u1": "张三"})
        self.assertEqual(warnings, [])

    def test_dws_failure_degrades_with_warning(self):
        def fake(_ids):
            raise rf.DwsError("未找到 dws 命令")
        names, warnings = rf.resolve_names(["u1"], runner=fake)
        self.assertEqual(names, {})
        self.assertEqual(len(warnings), 1)
        self.assertIn("姓名解析失败", warnings[0])

    def test_unresolved_id_reported(self):
        names, warnings = rf.resolve_names(
            ["YIF00nYEttx2zJ", "8600013581933078"], runner=lambda _ids: DWS_PAYLOAD)
        self.assertEqual(names, {"YIF00nYEttx2zJ": "张钗"})
        self.assertIn("8600013581933078", warnings[0])
        self.assertIn("已从人员字段中丢弃", warnings[0])

class TestValidateArgs(unittest.TestCase):
    def test_valid_args_pass(self):
        args = make_args(task_id=TASK_ID, executor_id="8600052427111381",
                         developer_ids="YIF00nYEttx2zJ,8600045155001051")
        self.assertEqual(rf.validate_args(args), [])

    def test_usernames_without_equal_sign_rejected(self):
        errors = rf.validate_args(make_args(usernames="zhangmeng.example"))
        self.assertIn("--usernames 每一项应为 '姓名=wiki账号名'", errors[0])

    def test_usernames_with_blank_side_rejected(self):
        self.assertEqual(len(rf.validate_args(make_args(usernames="张萌="))), 1)
        self.assertEqual(len(rf.validate_args(make_args(usernames="=a.b"))), 1)


class TestPersonHelpers(unittest.TestCase):
    """人员对象与空缺判定：@提及 与纯文本降级两种形态共存。"""

    def test_is_blank_covers_all_shapes(self):
        for blank in (None, "", "   ", [], {}, {"name": "  "}, {"userkey": "k"}):
            self.assertTrue(rf.is_blank(blank), f"{blank!r} 应为空缺")
        for filled in ("x", ["x"], {"name": "张萌"}):
            self.assertFalse(rf.is_blank(filled), f"{filled!r} 不应为空缺")

class TestBuildRequirement(unittest.TestCase):
    def test_full_mapping(self):
        names = {"8600052427111381": "王迪", "YIF00nYEttx2zJ": "张钗",
                 "8600045155001051": "张晓龙", "8600015110144102": "苏晏"}
        args = make_args(content="求职方向探索推荐",
                         executor_id="8600052427111381",
                         developer_ids="YIF00nYEttx2zJ,8600045155001051,"
                                       "8600015110144102,YIF00nYEttx2zJ",
                         tester_names="张萌")
        warnings = []
        req = rf.build_requirement(args, names, WIKI_USERS, warnings)
        self.assertEqual(req["doc_url"], rf.TASK_URL_PREFIX + TASK_ID)
        self.assertEqual(req["task_id"], TASK_ID)
        self.assertEqual(req["content"], "求职方向探索推荐")
        self.assertEqual(req["product_owner"], p("王迪", "key-a", "user.a"))
        # 张晓龙同名歧义未定夺、苏晏 wiki 查不到 → 两人退为纯文本，不影响其余
        self.assertEqual(req["developers"], [p("张钗", "key-b", "zhangchai.example"),
                                             p("张晓龙"), p("苏晏")])
        self.assertEqual(req["testers"], [p("张萌", "key-huang", "zhangmeng.example")])
        self.assertEqual(warnings, [])

    def test_unresolved_executor_leaves_product_owner_empty(self):
        warnings = []
        req = rf.build_requirement(make_args(executor_id="unknown"), {}, {}, warnings)
        self.assertNotIn("product_owner", req)
        self.assertIn("产品经理未填", warnings[0])

    def test_manual_fields_never_written(self):
        """价值/上线日期/研发负责人 TB 无稳定来源，脚本不得写入。"""
        req = rf.build_requirement(make_args(content="x"), {}, {}, [])
        for field in rf.MANUAL_FIELDS:
            self.assertNotIn(field, req)

class TestApplyRequirement(unittest.TestCase):
    def test_fills_empty_slots(self):
        data = minimal_data()
        skipped = rf.apply_requirement(data, {"doc_url": "u", "content": "c",
                                              "product_owner": p("王迪", "key-a"),
                                              "developers": [p("张钗")],
                                              "testers": [p("张萌")]})
        self.assertEqual(skipped, [])
        self.assertEqual(data["requirement"]["doc_url"], "u")
        self.assertEqual(data["requirement"]["product_owner"], p("王迪", "key-a"))
        self.assertEqual(data["requirement"]["developers"], [p("张钗")])

    def test_rerun_upgrades_plain_name_to_mention(self):
        """首跑无凭证写了纯文本，重跑解析到 userkey 时应升级为 @提及。"""
        data = minimal_data()
        data["requirement"] = {"product_owner": p("王迪"),
                               "developers": [p("张钗"), p("张晓龙")]}
        skipped = rf.apply_requirement(
            data, {"product_owner": p("王迪", "key-a", "user.a"),
                   "developers": [p("张钗", "key-b"), p("张晓龙", "key-xing")]})
        self.assertEqual(data["requirement"]["product_owner"],
                         p("王迪", "key-a", "user.a"))
        self.assertEqual(data["requirement"]["developers"],
                         [p("张钗", "key-b"), p("张晓龙", "key-xing")])
        self.assertEqual(skipped, [], "补上缺失的 userkey 不算覆盖已有值")

    def test_upgrade_never_renames_or_overwrites_key(self):
        """人工改过姓名或已有 userkey 的一律不动，避免 @错人。"""
        data = minimal_data()
        data["requirement"] = {"product_owner": p("张三"),
                               "testers": [p("张萌", "old-key")]}
        skipped = rf.apply_requirement(
            data, {"product_owner": p("王迪", "key-a"),
                   "testers": [p("张萌", "key-huang")]})
        self.assertEqual(data["requirement"]["product_owner"], p("张三"))
        self.assertEqual(data["requirement"]["testers"], [p("张萌", "old-key")])
        self.assertEqual(sorted(skipped), ["product_owner", "testers"])

    def test_rerun_upgrades_plain_string_to_person_object(self):
        """旧版产物/手写 JSON 里人员是纯字符串，重跑解析到 userkey 时升级为 @提及对象。"""
        data = minimal_data()
        data["requirement"] = {"product_owner": "王迪",
                               "developers": ["张钗", "张晓龙"],
                               "testers": ["张萌"]}
        skipped = rf.apply_requirement(
            data, {"product_owner": p("王迪", "key-a", "user.a"),
                   "developers": [p("张钗", "key-b"), p("张晓龙")],
                   "testers": [p("张萌", "key-huang")]})
        self.assertEqual(data["requirement"]["product_owner"],
                         p("王迪", "key-a", "user.a"))
        # 张晓龙本次未解析到 userkey，保持原字符串不做无谓改写
        self.assertEqual(data["requirement"]["developers"],
                         [p("张钗", "key-b"), "张晓龙"])
        self.assertEqual(data["requirement"]["testers"], [p("张萌", "key-huang")])
        self.assertEqual(skipped, [], "把文本升级为 @提及不算覆盖已有值")

class TestLoadPreloadedNames(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_none_path_returns_empty(self):
        self.assertEqual(rf.load_preloaded_names(None), ({}, []))

    def test_missing_file_degrades(self):
        names, warnings = rf.load_preloaded_names(str(self.tmp / "nope.json"))
        self.assertEqual(names, {})
        self.assertIn("改走 dws", warnings[0])

    def test_non_object_degrades(self):
        path = self.tmp / "bad.json"
        path.write_text("[1,2]", encoding="utf-8")
        names, warnings = rf.load_preloaded_names(str(path))
        self.assertEqual(names, {})
        self.assertIn("应为 {人员ID: 姓名} 对象", warnings[0])


class TestMainCli(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data_path = self.tmp / "release_data.json"
        self.data_path.write_text(json.dumps(minimal_data(), ensure_ascii=False),
                                  encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_main(self, argv):
        return rf.main(argv)

    def test_offline_fill_with_names_file(self):
        names = self.tmp / "names.json"
        names.write_text(json.dumps({
            "8600052427111381": "王迪", "YIF00nYEttx2zJ": "张钗",
            "8600045155001051": "张晓龙", "8600015110144102": "苏晏",
        }, ensure_ascii=False), encoding="utf-8")
        code = self.run_main([
            "--input", str(self.data_path), "--task-id", TASK_ID,
            "--content", "求职方向探索推荐",
            "--executor-id", "8600052427111381",
            "--developer-ids", "YIF00nYEttx2zJ,8600045155001051,8600015110144102",
            "--tester-names", "张萌", "--names", str(names), "--no-wiki"])
        self.assertEqual(code, 0)
        req = json.loads(self.data_path.read_text(encoding="utf-8"))["requirement"]
        self.assertEqual(req["doc_url"], rf.TASK_URL_PREFIX + TASK_ID)
        self.assertEqual(req["content"], "求职方向探索推荐")
        self.assertEqual(req["product_owner"], p("王迪"))
        self.assertEqual(req["developers"], [p("张钗"), p("张晓龙"), p("苏晏")])
        self.assertEqual(req["testers"], [p("张萌")])
        self.assertEqual(req["task_id"], TASK_ID)

    def test_wiki_unavailable_degrades_to_plain_names(self):
        """wiki 不可达/无凭证：人员退为纯文本，退出码仍为 0 不阻塞渲染。"""
        names = self.tmp / "names.json"
        names.write_text(json.dumps({"8600052427111381": "王迪"}), encoding="utf-8")
        with mock.patch.object(rf.wiki_user, "resolve_users",
                               return_value=({"王迪": None}, ["wiki 不可达"])):
            code = self.run_main([
                "--input", str(self.data_path), "--task-id", TASK_ID,
                "--executor-id", "8600052427111381",
                "--names", str(names)])
        self.assertEqual(code, 0)
        req = json.loads(self.data_path.read_text(encoding="utf-8"))["requirement"]
        self.assertEqual(req["product_owner"], p("王迪"))

    def test_invalid_args_exit_2_and_no_write(self):
        code = self.run_main(["--input", str(self.data_path), "--task-id", "bad"])
        self.assertEqual(code, 2)
        self.assertNotIn("requirement",
                         json.loads(self.data_path.read_text(encoding="utf-8")))

    def test_dws_unavailable_degrades(self):
        original = rf.run_dws
        rf.run_dws = lambda ids: (_ for _ in ()).throw(
            rf.DwsError("未找到 dws 命令"))
        try:
            code = self.run_main([
                "--input", str(self.data_path), "--task-id", TASK_ID,
                "--content", "求职方向探索推荐",
                "--executor-id", "8600052427111381",
                "--developer-ids", "YIF00nYEttx2zJ", "--no-wiki"])
        finally:
            rf.run_dws = original
        self.assertEqual(code, 0)
        req = json.loads(self.data_path.read_text(encoding="utf-8"))["requirement"]
        self.assertEqual(req["doc_url"], rf.TASK_URL_PREFIX + TASK_ID)
        self.assertEqual(req["content"], "求职方向探索推荐")
        self.assertNotIn("product_owner", req)
        self.assertNotIn("developers", req)

    def test_rerun_does_not_overwrite_manual_edits(self):
        names = self.tmp / "names.json"
        names.write_text(json.dumps({"8600052427111381": "王迪"}), encoding="utf-8")
        argv = ["--input", str(self.data_path), "--task-id", TASK_ID,
                "--content", "原标题", "--executor-id", "8600052427111381",
                "--names", str(names), "--no-wiki"]
        self.assertEqual(self.run_main(argv), 0)
        data = json.loads(self.data_path.read_text(encoding="utf-8"))
        data["requirement"]["content"] = "人工改写的上线内容"
        self.data_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(self.run_main(argv), 0)
        req = json.loads(self.data_path.read_text(encoding="utf-8"))["requirement"]
        self.assertEqual(req["content"], "人工改写的上线内容")
        self.assertEqual(req["product_owner"], p("王迪"))

    def test_rerun_upgrades_plain_name_when_wiki_becomes_available(self):
        """首跑 --no-wiki 写了纯文本，次跑能连 wiki 时应自动升级为 @提及。"""
        names = self.tmp / "names.json"
        names.write_text(json.dumps({"8600052427111381": "王迪"}), encoding="utf-8")
        base = ["--input", str(self.data_path), "--task-id", TASK_ID,
                "--executor-id", "8600052427111381", "--names", str(names)]
        self.assertEqual(self.run_main(base + ["--no-wiki"]), 0)
        with mock.patch.object(rf.wiki_user, "resolve_users",
                               return_value=(WIKI_USERS, [])):
            self.assertEqual(self.run_main(base), 0)
        req = json.loads(self.data_path.read_text(encoding="utf-8"))["requirement"]
        self.assertEqual(req["product_owner"], p("王迪", "key-a", "user.a"))

    def test_filled_data_still_matches_schema(self):
        """写入 requirement 后仍满足 release-data.schema.json（render.py 校验子集）。"""
        names = self.tmp / "names.json"
        names.write_text(json.dumps({"8600052427111381": "王迪",
                                     "YIF00nYEttx2zJ": "张钗"}), encoding="utf-8")
        with mock.patch.object(rf.wiki_user, "resolve_users",
                               return_value=(WIKI_USERS, [])):
            self.assertEqual(self.run_main([
                "--input", str(self.data_path), "--task-id", TASK_ID,
                "--content", "求职方向探索推荐",
                "--executor-id", "8600052427111381",
                "--developer-ids", "YIF00nYEttx2zJ",
                "--tester-names", "张萌", "--names", str(names)]), 0)
        data = json.loads(self.data_path.read_text(encoding="utf-8"))
        schema = json.loads((SCRIPT_DIR.parent / "assets" / "release-data.schema.json")
                            .read_text(encoding="utf-8"))
        self.assertIn("requirement", schema["properties"])
        self.assertEqual(
            schema["definitions"]["requirement"]["properties"]["developers"]["type"],
            "array")
        # 人员字段的权威形状：name 必填、userkey 用于渲染 @提及
        self.assertEqual(schema["definitions"]["wikiPerson"]["required"], ["name"])
        self.assertIn("userkey", schema["definitions"]["wikiPerson"]["properties"])
        self.assertIsInstance(data["requirement"]["developers"], list)
        self.assertEqual(data["requirement"]["developers"][0]["name"], "张钗")


class TestClassifyReasons(unittest.TestCase):
    """告警文本 → 机器可读原因；改告警文案时这些用例会失败，提醒同步规则表。"""

    def test_dws_missing(self):
        self.assertEqual(rf.classify_reasons([
            "姓名解析失败，相关人员字段留空：未找到 dws 命令（钉钉通讯录），"
            "无法把 TB 人员 ID 解析为姓名"]), ["dws_unavailable"])

    def test_wiki_name_not_found(self):
        self.assertEqual(rf.classify_reasons([
            "wiki 未搜到显示名为「张三」的账号，将写为纯文本姓名；"
            "可核实姓名或用 --usernames 指定"]), ["wiki_name_not_found"])

    def test_auto_disambiguation_is_not_degradation(self):
        """自动消歧成功只是说明，不算降级。"""
        self.assertEqual(rf.classify_reasons([
            "「张萌」在 wiki 有 2 个同名账号（zhang.meng.example 从未建过内容），"
            "取有内容的 zhangmeng.example"]), [])

    def test_explicit_account_is_not_degradation(self):
        self.assertEqual(rf.classify_reasons(["「张萌」按指定账号 zhangmeng.example 解析"]), [])

class TestRequirementCheckResult(unittest.TestCase):
    def data_with(self, **req):
        return {"title": "t", "steps": [], "requirement": req}

    def test_ok_when_tb_fields_filled(self):
        r = rf.build_check_result(self.data_with(
            doc_url="u", content="c",
            product_owner={"name": "王迪", "userkey": "k1"},
            developers=[{"name": "张钗", "userkey": "k2"}],
            testers=[{"name": "张萌", "userkey": "k3"}]), [])
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["reasons"], [])
        self.assertEqual(r["stats"], {"filled": 5, "blank": 3, "mention": 3,
                                      "text_only": 0})
        self.assertNotIn("warnings", r)

class TestMainWritesChecks(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.data_path = self.tmp / "release_data.json"
        self.data_path.write_text(json.dumps(minimal_data(), ensure_ascii=False),
                                  encoding="utf-8")
        self.names = self.tmp / "names.json"
        self.names.write_text(json.dumps({"id-pm": "王迪", "id-dev": "张钗"},
                                         ensure_ascii=False), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_main(self, extra):
        import contextlib
        import io
        argv = ["--input", str(self.data_path), "--task-id", TASK_ID,
                "--content", "求职方向探索推荐",
                "--executor-id", "id-pm", "--developer-ids", "id-dev",
                "--tester-names", "张萌", "--names", str(self.names)] + extra
        with contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            code = rf.main(argv)
        return code, json.loads(self.data_path.read_text(encoding="utf-8"))

    def test_no_wiki_run_records_check(self):
        code, saved = self.run_main(["--no-wiki"])
        self.assertEqual(code, 0)
        check = saved["checks"]["requirement"]
        self.assertEqual(check["status"], "partial")
        self.assertEqual(check["reasons"], ["no_wiki_flag"])
        self.assertEqual(check["stats"]["filled"], 5)
        self.assertEqual(check["stats"]["mention"], 0)
        self.assertEqual(check["stats"]["text_only"], 3)

if __name__ == "__main__":
    unittest.main()
