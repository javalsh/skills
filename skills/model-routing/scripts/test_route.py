#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""route.py 代表性用例。从 skill 目录直接运行：python scripts/test_route.py"""

from __future__ import annotations

import copy
import json
import sys
import unittest
from io import StringIO
from pathlib import Path
from unittest.mock import patch

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(SCRIPT_DIR))

import route  # noqa: E402

CATALOG = route.load_catalog(SKILL_DIR / "references" / "catalog.json")


def catalog_copy() -> dict:
    return copy.deepcopy(CATALOG)


class RouteTests(unittest.TestCase):
    def decide(self, text: str, current: str = "unknown") -> dict:
        return route.route(text, CATALOG, current)

    def test_simple_question_is_lite_self(self):
        result = self.decide("这个函数是干什么的")
        self.assertEqual(result["tier"], "lite")
        self.assertEqual(result["action"], "self")

    def test_split_requirements_delegates_strong(self):
        result = self.decide("把这个需求拆成可开发的任务")
        self.assertEqual(result["tier"], "strong")
        self.assertEqual(result["action"], "subagent")
        self.assertEqual(result["qoder_alias"], "performance")

    def test_architecture_stays_strong(self):
        result = self.decide("简单说说这个技术方案怎么做")
        self.assertEqual(result["tier"], "strong")

    def test_definition_question_overrides_strong_keyword_to_lite(self):
        result = self.decide("解释一下需求拆分这个词是什么意思")
        self.assertEqual(result["tier"], "lite")
        self.assertEqual(result["action"], "self")
        self.assertEqual(result["intent"], "lightweight-qa-override")
        self.assertEqual(result["confidence"], "high")
        self.assertIn("split-requirements", result["matched_intents"])

    def test_colloquial_planning_is_strong(self):
        result = self.decide("帮我把这块梳理成研发事项和实现步骤")
        self.assertEqual(result["tier"], "strong")
        self.assertEqual(result["action"], "subagent")
        self.assertEqual(result["confidence"], "high")

    def test_default_route_has_low_confidence(self):
        result = self.decide("帮我处理一下")
        self.assertEqual(result["tier"], "standard")
        self.assertEqual(result["intent"], "default")
        self.assertEqual(result["confidence"], "low")

    def test_cli_prints_confidence(self):
        with patch("sys.stdout", new=StringIO()) as buf:
            code = route.main(["解释一下需求拆分这个词是什么意思"])
        self.assertEqual(code, 0)
        self.assertIn("置信度: high", buf.getvalue())

    def test_bugfix_is_standard(self):
        result = self.decide("修复登录空指针")
        self.assertEqual(result["tier"], "standard")
        self.assertEqual(result["action"], "subagent")

    def test_mismatch_parent_lite_goes_subagent(self):
        result = self.decide("帮我做架构设计", current="lite")
        self.assertEqual(result["action"], "subagent")
        self.assertEqual(result["tier"], "strong")

    def test_expensive_parent_offloads_lite(self):
        result = self.decide("这个函数是干什么的", current="strong")
        self.assertEqual(result["action"], "subagent")
        self.assertEqual(result["tier"], "lite")

    def test_matching_standard_runs_self(self):
        result = self.decide("补个单测", current="standard")
        self.assertEqual(result["action"], "self")

    def test_important_is_strong(self):
        result = self.decide("排查生产事故的核心链路")
        self.assertEqual(result["tier"], "strong")

    def test_full_width_important_keyword_is_normalized(self):
        result = self.decide("排查Ｐ０事故")
        self.assertEqual(result["tier"], "strong")

    def test_tool_heavy_lite_task_uses_subagent(self):
        result = self.decide("帮我查找这个函数在哪定义")
        self.assertEqual(result["tier"], "lite")
        self.assertEqual(result["action"], "subagent")
        self.assertTrue(result["tool_heavy"])

    def test_current_model_alias_normalizes_to_strong(self):
        result = route.route("这个函数是干什么的", CATALOG, current_model="performance")
        self.assertEqual(result["current"], "strong")
        self.assertEqual(result["action"], "subagent")

    def test_available_models_fallback_picks_same_tier_slug(self):
        result = route.route(
            "出技术方案",
            CATALOG,
            available_models=["composer-small-fast", "vendor-xhigh-model"],
        )
        self.assertEqual(result["tier"], "strong")
        self.assertEqual(result["cursor_model"], "vendor-xhigh-model")
        self.assertTrue(result["model_fallback"])

    def test_qoder_platform_selects_qoder_alias(self):
        result = route.route("出技术方案", CATALOG, platform="qoder")
        self.assertEqual(result["tier"], "strong")
        self.assertEqual(result["platform"], "qoder")
        self.assertEqual(result["qoder_alias"], "performance")
        self.assertEqual(result["selected_model"], "performance")
        self.assertFalse(result["qoder_model_fallback"])

    def test_qoder_available_alias_fallback_picks_nearest_available(self):
        result = route.route(
            "出技术方案",
            CATALOG,
            platform="qoder",
            available_qoder_models=["lite", "efficient"],
        )
        self.assertEqual(result["tier"], "strong")
        self.assertEqual(result["qoder_alias"], "efficient")
        self.assertEqual(result["selected_model"], "efficient")
        self.assertTrue(result["qoder_model_fallback"])
        self.assertTrue(result["model_fallback"])

    def test_cli_qoder_platform_uses_generic_available_models(self):
        with patch("sys.stdout", new=StringIO()) as buf:
            code = route.main(
                [
                    "--platform",
                    "qoder",
                    "--available-model",
                    "lite",
                    "--available-model",
                    "efficient",
                    "出技术方案",
                ]
            )
        self.assertEqual(code, 0)
        output = buf.getvalue()
        self.assertIn("平台: qoder", output)
        self.assertIn("Qoder: efficient", output)
        self.assertIn("建议模型: efficient", output)

    def test_catalog_rejects_unknown_default_tier(self):
        bad = catalog_copy()
        bad["default_tier"] = "premium"
        with self.assertRaisesRegex(route.RouteError, "default_tier"):
            route.validate_catalog(bad, "memory")

    def test_catalog_rejects_unknown_intent_tier(self):
        bad = catalog_copy()
        bad["intents"].append({"id": "bad", "tier": "premium", "keywords": ["坏配置"]})
        with self.assertRaisesRegex(route.RouteError, "intent bad"):
            route.validate_catalog(bad, "memory")

    def test_catalog_rejects_duplicate_intent_id(self):
        bad = catalog_copy()
        bad["intents"].append(copy.deepcopy(bad["intents"][0]))
        with self.assertRaisesRegex(route.RouteError, "重复 intent id"):
            route.validate_catalog(bad, "memory")

    def test_batch_tasks(self):
        plan = route.route_tasks(
            ["这个函数是干什么的", "把需求拆成开发任务"],
            CATALOG,
            "unknown",
        )
        self.assertEqual(plan["tasks"][0]["tier"], "lite")
        self.assertEqual(plan["tasks"][1]["tier"], "strong")
        self.assertEqual(plan["tasks"][0]["action"], "self")
        self.assertEqual(plan["tasks"][1]["action"], "subagent")

    def test_cli_repeatable_task(self):
        with patch("sys.stdout", new=StringIO()) as buf:
            code = route.main(
                ["--task", "这个函数是干什么的", "--task", "出技术方案"]
            )
        self.assertEqual(code, 0)
        self.assertIn("lite", buf.getvalue())
        self.assertIn("strong", buf.getvalue())
        payload = json.dumps(["这个函数是干什么的", "出技术方案"], ensure_ascii=False)
        with patch("sys.stdout", new=StringIO()) as buf:
            code = route.main(["--json", "--tasks", payload])
        self.assertEqual(code, 0)
        data = json.loads(buf.getvalue())
        self.assertEqual(data["tasks"][0]["tier"], "lite")
        self.assertEqual(data["tasks"][1]["tier"], "strong")


class SkillMetadataTests(unittest.TestCase):
    def test_openai_metadata_supports_at_and_dollar_invocation(self):
        metadata = (SKILL_DIR / "agents" / "openai.yaml").read_text(encoding="utf-8")
        self.assertIn("$model-routing", metadata)
        self.assertIn("@model-routing", metadata)
        self.assertIn("default_prompt", metadata)

    def test_skill_description_mentions_at_invocation(self):
        skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("@model-routing", skill_md)

    def test_qoder_docs_show_platform_specific_routing(self):
        skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        dispatch_md = (SKILL_DIR / "references" / "dispatch.md").read_text(encoding="utf-8")
        self.assertIn("--platform qoder", skill_md)
        self.assertIn("--platform qoder", dispatch_md)
        self.assertIn("selected_model", dispatch_md)

    def test_install_scripts_copy_skill_for_qoder_at_invocation(self):
        for script_name in ("install.sh", "install.ps1"):
            with self.subTest(script_name=script_name):
                script = SCRIPT_DIR / script_name
                self.assertTrue(script.is_file(), f"缺少安装脚本: {script_name}")
                content = script.read_text(encoding="utf-8")
                self.assertIn("model-routing", content)
                self.assertIn(".qoder", content)
                self.assertIn("@model-routing", content)


if __name__ == "__main__":
    unittest.main(verbosity=2)
