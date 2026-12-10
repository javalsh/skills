#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""根据 Agent 对话框用户原文，选出 lite / standard / strong 档位。

用法：
  python route.py "<子任务描述>"
  python route.py --current lite "<子任务描述>"
  python route.py --current-model performance "<子任务描述>"
  python route.py --platform qoder --available-model lite --available-model efficient "出技术方案"
  python route.py --available-model composer-fast --available-model vendor-xhigh "出技术方案"
  python route.py --tasks '["解释 listUser","出技术方案"]'
  python route.py --json "把这个需求拆成可开发的任务"
  python route.py --list
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any, Optional

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_CATALOG = SCRIPT_DIR.parent / "references" / "catalog.json"
CURRENT_CHOICES = ("lite", "standard", "strong", "unknown")
PLATFORM_CHOICES = ("both", "cursor", "qoder")


class RouteError(Exception):
    """可预期失败，消息直接给用户。"""


def normalize_text(value: str) -> str:
    """统一大小写和全角/半角字符，提升关键词命中稳定性。"""
    return unicodedata.normalize("NFKC", value).casefold()


def _as_string_list(value: Any, field: str) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
        raise RouteError(f"{field} 必须是非空字符串数组")
    return value


def _validate_keyword_groups(value: Any, field: str) -> list[list[str]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise RouteError(f"{field} 必须是字符串数组的数组")
    groups: list[list[str]] = []
    for index, group in enumerate(value, start=1):
        groups.append(_as_string_list(group, f"{field}[{index}]"))
    return groups


def validate_catalog(data: dict[str, Any], source: str = "catalog.json") -> None:
    if not isinstance(data, dict):
        raise RouteError(f"{source}: catalog 必须是 JSON 对象")
    tiers = data.get("tiers")
    order = data.get("tier_order")
    if not isinstance(tiers, dict) or not tiers:
        raise RouteError(f"{source}: catalog.json 缺少 tiers")
    if not isinstance(order, list) or not all(isinstance(item, str) and item for item in order):
        raise RouteError(f"{source}: tier_order 必须是非空字符串数组")
    if len(order) != len(set(order)):
        raise RouteError(f"{source}: tier_order 存在重复档位")

    tier_names = set(tiers)
    order_names = set(order)
    missing_specs = order_names - tier_names
    extra_specs = tier_names - order_names
    if missing_specs:
        raise RouteError(f"{source}: tier_order 包含未定义档位: {', '.join(sorted(missing_specs))}")
    if extra_specs:
        raise RouteError(f"{source}: tiers 包含未排序档位: {', '.join(sorted(extra_specs))}")

    for tier, spec in tiers.items():
        if not isinstance(tier, str) or not tier:
            raise RouteError(f"{source}: tier 名称必须是非空字符串")
        if not isinstance(spec, dict):
            raise RouteError(f"{source}: tier {tier} 必须是对象")
        for field in ("cursor_model", "qoder_alias"):
            value = spec.get(field)
            if not isinstance(value, str) or not value.strip():
                raise RouteError(f"{source}: tier {tier}.{field} 必须是非空字符串")

    default_tier = data.get("default_tier", "standard")
    if default_tier not in order_names:
        raise RouteError(f"{source}: default_tier 未在 tier_order 中: {default_tier}")

    intents = data.get("intents", [])
    if not isinstance(intents, list):
        raise RouteError(f"{source}: intents 必须是数组")
    seen_intents: set[str] = set()
    for index, intent in enumerate(intents, start=1):
        if not isinstance(intent, dict):
            raise RouteError(f"{source}: intent #{index} 必须是对象")
        intent_id = intent.get("id")
        if not isinstance(intent_id, str) or not intent_id.strip():
            raise RouteError(f"{source}: intent #{index} 缺少 id")
        if intent_id in seen_intents:
            raise RouteError(f"{source}: 重复 intent id: {intent_id}")
        seen_intents.add(intent_id)
        intent_tier = intent.get("tier")
        if intent_tier not in order_names:
            raise RouteError(f"{source}: intent {intent_id} 使用未知档位: {intent_tier}")
        _as_string_list(intent.get("keywords") or [], f"{source}: intent {intent_id}.keywords")
        _validate_keyword_groups(intent.get("all_keywords") or [], f"{source}: intent {intent_id}.all_keywords")

    _as_string_list(data.get("tool_heavy_keywords") or [], f"{source}: tool_heavy_keywords")
    _validate_keyword_groups(data.get("tool_heavy_all_keywords") or [], f"{source}: tool_heavy_all_keywords")
    _as_string_list(data.get("lightweight_override_keywords") or [], f"{source}: lightweight_override_keywords")
    _validate_keyword_groups(
        data.get("lightweight_override_all_keywords") or [],
        f"{source}: lightweight_override_all_keywords",
    )


def _force_utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8")
        except (OSError, ValueError):
            pass


def load_catalog(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise RouteError(f"找不到模型目录: {path}") from None
    except json.JSONDecodeError as exc:
        raise RouteError(f"catalog.json 不是合法 JSON: {exc}") from None
    if not isinstance(data, dict):
        raise RouteError(f"{path}: catalog 必须是 JSON 对象")
    data.setdefault("intents", [])
    data.setdefault("tool_heavy_keywords", [])
    data.setdefault("tool_heavy_all_keywords", [])
    data.setdefault("lightweight_override_keywords", [])
    data.setdefault("lightweight_override_all_keywords", [])
    data.setdefault("default_tier", "standard")
    validate_catalog(data, str(path))
    return data


def tier_rank(catalog: dict[str, Any], tier: str) -> int:
    order = list(catalog.get("tier_order") or [])
    try:
        return order.index(tier)
    except ValueError:
        raise RouteError(f"未知档位: {tier}") from None


def matches_keyword_rules(text: str, keywords: list[str], groups: list[list[str]]) -> bool:
    normalized = normalize_text(text)
    normalized_keywords = [normalize_text(keyword) for keyword in keywords]
    if any(keyword and keyword in normalized for keyword in normalized_keywords):
        return True
    for group in groups:
        tokens = [normalize_text(token) for token in group]
        if tokens and all(token in normalized for token in tokens):
            return True
    return False


def match_intents(text: str, catalog: dict[str, Any]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for intent in catalog.get("intents") or []:
        if matches_keyword_rules(text, intent.get("keywords") or [], intent.get("all_keywords") or []):
            hits.append(intent)
    return hits


def is_tool_heavy(text: str, catalog: dict[str, Any]) -> bool:
    return matches_keyword_rules(
        text,
        catalog.get("tool_heavy_keywords") or [],
        catalog.get("tool_heavy_all_keywords") or [],
    )


def is_lightweight_override(text: str, catalog: dict[str, Any]) -> bool:
    """识别“解释概念/问含义”类轻问答，避免被业务关键词误升档。"""
    stripped = text.strip()
    if len(stripped) > 80:
        return False
    return matches_keyword_rules(
        stripped,
        catalog.get("lightweight_override_keywords") or [],
        catalog.get("lightweight_override_all_keywords") or [],
    )


def infer_tier(text: str, catalog: dict[str, Any]) -> tuple[str, str, list[str], str]:
    hits = match_intents(text, catalog)
    matched = [str(h.get("id")) for h in hits]
    if hits:
        if is_lightweight_override(text, catalog):
            return "lite", "lightweight-qa-override", matched, "high"
        best = max(hits, key=lambda item: tier_rank(catalog, str(item.get("tier") or "")))
        return str(best.get("tier")), str(best.get("id") or "matched"), matched, "high"

    stripped = text.strip()
    default_tier = str(catalog.get("default_tier") or "standard")
    if not stripped:
        return default_tier, "empty", [], "low"

    looks_question = any(mark in stripped for mark in ("?", "？", "吗", "么", "呢", "啥"))
    if len(stripped) <= 40 and looks_question:
        return "lite", "short-question", [], "medium"
    if len(stripped) >= 800:
        return "strong", "long-spec", [], "medium"
    return default_tier, "default", [], "low"


MODEL_HINTS = {
    "lite": (("lite", 40), ("fast", 30), ("mini", 20), ("small", 20), ("flash", 10)),
    "standard": (("efficient", 40), ("standard", 30), ("balanced", 20)),
    "strong": (("xhigh", 50), ("max", 40), ("performance", 35), ("strong", 30), ("high", 20), ("pro", 10)),
}


def model_to_tier(model: str, catalog: dict[str, Any]) -> str:
    normalized = normalize_text(model.strip())
    if not normalized:
        return "unknown"
    if normalized in CURRENT_CHOICES:
        return normalized
    if normalized == "inherit":
        return "standard"
    for tier, spec in (catalog.get("tiers") or {}).items():
        for field in ("cursor_model", "qoder_alias"):
            value = spec.get(field)
            if isinstance(value, str) and normalize_text(value) == normalized:
                return tier
    for tier, hints in MODEL_HINTS.items():
        if any(token in normalized for token, _weight in hints):
            return tier
    return "unknown"


def normalize_current(catalog: dict[str, Any], current: str, current_model: str = "") -> str:
    if current_model:
        return model_to_tier(current_model, catalog)
    return current


def _score_model_for_tier(model: str, tier: str) -> int:
    normalized = normalize_text(model)
    return sum(weight for token, weight in MODEL_HINTS.get(tier, ()) if token in normalized)


def select_cursor_model(
    tier: str,
    catalog: dict[str, Any],
    available_models: Optional[list[str]] = None,
) -> tuple[Optional[str], bool]:
    spec = (catalog.get("tiers") or {}).get(tier) or {}
    default_model = spec.get("cursor_model")
    candidates = [model.strip() for model in (available_models or []) if isinstance(model, str) and model.strip()]
    if not candidates or not default_model or default_model == "inherit":
        return default_model, False

    normalized_default = normalize_text(str(default_model))
    for model in candidates:
        if normalize_text(model) == normalized_default:
            return model, False

    scored = [(_score_model_for_tier(model, tier), index, model) for index, model in enumerate(candidates)]
    score, _index, model = max(scored, key=lambda item: (item[0], -item[1]))
    if score > 0:
        return model, True
    return default_model, False


def _clean_model_candidates(available_models: Optional[list[str]]) -> list[str]:
    return [model.strip() for model in (available_models or []) if isinstance(model, str) and model.strip()]


def select_qoder_model(
    tier: str,
    catalog: dict[str, Any],
    available_models: Optional[list[str]] = None,
) -> tuple[Optional[str], bool]:
    spec = (catalog.get("tiers") or {}).get(tier) or {}
    default_model = spec.get("qoder_alias")
    candidates = _clean_model_candidates(available_models)
    if not candidates or not default_model:
        return default_model, False

    normalized_default = normalize_text(str(default_model))
    for model in candidates:
        if normalize_text(model) == normalized_default:
            return model, False

    target_rank = tier_rank(catalog, tier)
    scored: list[tuple[int, int, int, str]] = []
    for index, model in enumerate(candidates):
        candidate_tier = model_to_tier(model, catalog)
        if candidate_tier == "unknown":
            continue
        candidate_rank = tier_rank(catalog, candidate_tier)
        distance = abs(candidate_rank - target_rank)
        scored.append((distance, -candidate_rank, index, model))
    if not scored:
        return default_model, False

    _distance, _negative_rank, _index, model = min(scored)
    return model, True


def select_model_for_platform(platform: str, cursor_model: Optional[str], qoder_model: Optional[str]) -> Optional[str]:
    if platform == "cursor":
        return cursor_model
    if platform == "qoder":
        return qoder_model
    return None


def decide_action(needed: str, current: str, catalog: dict[str, Any], tool_heavy: bool = False) -> str:
    """self = 父会话做；subagent = 按 needed 档开子代理。不改父会话选择器。"""
    if needed == "lite" and tool_heavy:
        return "subagent"
    if current in ("", "unknown"):
        return "self" if needed == "lite" else "subagent"
    needed_rank = tier_rank(catalog, needed)
    current_rank = tier_rank(catalog, current)
    if needed_rank == current_rank:
        return "self"
    return "subagent"


def route(
    text: str,
    catalog: dict[str, Any],
    current: str = "unknown",
    current_model: str = "",
    available_models: Optional[list[str]] = None,
    platform: str = "both",
    available_qoder_models: Optional[list[str]] = None,
) -> dict[str, Any]:
    current = normalize_current(catalog, current, current_model)
    if current not in CURRENT_CHOICES:
        raise RouteError(f"不支持的 --current: {current}")
    if platform not in PLATFORM_CHOICES:
        raise RouteError(f"不支持的 --platform: {platform}")
    tier, intent, matched, confidence = infer_tier(text, catalog)
    tool_heavy = is_tool_heavy(text, catalog)
    action = decide_action(tier, current, catalog, tool_heavy)
    spec = (catalog.get("tiers") or {}).get(tier) or {}
    cursor_model, cursor_fallback = select_cursor_model(tier, catalog, available_models)
    qoder_available = available_qoder_models
    if qoder_available is None and platform == "qoder":
        qoder_available = available_models
    qoder_model, qoder_fallback = select_qoder_model(tier, catalog, qoder_available)
    selected_model = select_model_for_platform(platform, cursor_model, qoder_model)
    model_fallback = cursor_fallback or qoder_fallback
    return {
        "ok": True,
        "kind": "agent-chat",
        "text": text,
        "platform": platform,
        "tier": tier,
        "intent": intent,
        "matched_intents": matched,
        "confidence": confidence,
        "tool_heavy": tool_heavy,
        "action": action,
        "current": current,
        "label": spec.get("label") or tier,
        "cursor_model": cursor_model,
        "qoder_alias": qoder_model,
        "selected_model": selected_model,
        "cursor_model_fallback": cursor_fallback,
        "qoder_model_fallback": qoder_fallback,
        "model_fallback": model_fallback,
        "reason": (
            f"intent={intent}; confidence={confidence}; needed={tier}; current={current}; action={action}; "
            f"platform={platform}; selected={selected_model}; tool_heavy={tool_heavy}"
        ),
    }


def route_tasks(
    tasks: list[str],
    catalog: dict[str, Any],
    current: str = "unknown",
    current_model: str = "",
    available_models: Optional[list[str]] = None,
    platform: str = "both",
    available_qoder_models: Optional[list[str]] = None,
) -> dict[str, Any]:
    items = [
        route(item, catalog, current, current_model, available_models, platform, available_qoder_models)
        for item in tasks
    ]
    return {"ok": True, "kind": "agent-chat-plan", "platform": platform, "tasks": items}


def format_text(result: dict[str, Any]) -> str:
    if result.get("kind") == "agent-chat-plan":
        lines = [f"子任务调度: platform={result.get('platform', 'both')}"]
        for index, item in enumerate(result.get("tasks") or [], start=1):
            flags = []
            if item.get("tool_heavy"):
                flags.append("tool-heavy")
            if item.get("model_fallback"):
                flags.append("fallback")
            suffix = f" ({', '.join(flags)})" if flags else ""
            selected = item.get("selected_model") or "按平台字段选择"
            lines.append(
                f"{index}. [{item['tier']}/{item['action']}/{item.get('confidence', 'unknown')}] "
                f"{item.get('text') or ''}  "
                f"selected={selected} cursor={item['cursor_model']} qoder={item['qoder_alias']}{suffix}"
            )
        return "\n".join(lines)
    selected = result.get("selected_model") or "按平台字段选择"
    lines = [
        f"平台: {result.get('platform', 'both')}",
        f"档位: {result['tier']}（{result['label']}）",
        f"意图: {result['intent']}",
        f"置信度: {result.get('confidence', 'unknown')}",
        f"动作: {result['action']}",
        f"Cursor: {result['cursor_model']}",
        f"Qoder: {result['qoder_alias']}",
        f"建议模型: {selected}",
        f"工具重任务: {'是' if result.get('tool_heavy') else '否'}",
        f"模型降级: {'是' if result.get('model_fallback') else '否'}",
        f"原因: {result['reason']}",
    ]
    if result.get("matched_intents"):
        lines.append("命中: " + ", ".join(result["matched_intents"]))
    return "\n".join(lines)


def format_list(catalog: dict[str, Any]) -> str:
    lines = ["档位:"]
    for tier in catalog.get("tier_order") or []:
        spec = (catalog.get("tiers") or {}).get(tier) or {}
        lines.append(
            f"- {tier}: {spec.get('label')}  cursor={spec.get('cursor_model')}  qoder={spec.get('qoder_alias')}"
        )
    lines.append("意图:")
    for intent in catalog.get("intents") or []:
        lines.append(f"- {intent.get('id')}: {intent.get('label')} → {intent.get('tier')}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="按对话框原文调度 Agent 模型档位")
    parser.add_argument("text", nargs="?", default="", help="用户本轮原文")
    parser.add_argument("--catalog", default=str(DEFAULT_CATALOG))
    parser.add_argument("--platform", default="both", choices=PLATFORM_CHOICES, help="目标平台：both/cursor/qoder")
    parser.add_argument("--current", default="unknown", choices=CURRENT_CHOICES)
    parser.add_argument("--current-model", default="", help="当前会话真实模型名或 Qoder alias，用于反查档位")
    parser.add_argument("--available-model", action="append", dest="available_model_items", help="当前可用模型；--platform qoder 时可传 Qoder alias，可重复传入")
    parser.add_argument("--available-models", help="JSON 字符串数组，批量传入当前可用模型")
    parser.add_argument("--available-qoder-model", action="append", dest="available_qoder_model_items", help="当前可用 Qoder alias，可重复传入")
    parser.add_argument("--available-qoder-models", help="JSON 字符串数组，批量传入当前可用 Qoder alias")
    parser.add_argument("--tasks", help="JSON 字符串数组，批量给子任务定档")
    parser.add_argument("--task", action="append", dest="task_items", help="子任务描述，可重复传入")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--list", action="store_true")
    return parser


def main(argv: Optional[list[str]] = None) -> int:
    _force_utf8()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        catalog = load_catalog(Path(args.catalog))
        if args.list:
            print(format_list(catalog))
            return 0
        available_models = list(args.available_model_items or [])
        if args.available_models:
            try:
                payload = json.loads(args.available_models)
            except json.JSONDecodeError as exc:
                raise RouteError(f"--available-models 不是合法 JSON: {exc}") from None
            if not isinstance(payload, list) or not all(isinstance(item, str) for item in payload):
                raise RouteError("--available-models 必须是 JSON 字符串数组")
            available_models.extend(payload)

        available_qoder_models = list(args.available_qoder_model_items or [])
        if args.available_qoder_models:
            try:
                payload = json.loads(args.available_qoder_models)
            except json.JSONDecodeError as exc:
                raise RouteError(f"--available-qoder-models 不是合法 JSON: {exc}") from None
            if not isinstance(payload, list) or not all(isinstance(item, str) for item in payload):
                raise RouteError("--available-qoder-models 必须是 JSON 字符串数组")
            available_qoder_models.extend(payload)
        if not available_qoder_models and args.platform == "qoder":
            available_qoder_models = list(available_models)

        task_items = list(args.task_items or [])
        if args.tasks:
            try:
                payload = json.loads(args.tasks)
            except json.JSONDecodeError as exc:
                raise RouteError(f"--tasks 不是合法 JSON: {exc}") from None
            if not isinstance(payload, list) or not all(isinstance(item, str) for item in payload):
                raise RouteError("--tasks 必须是 JSON 字符串数组")
            task_items.extend(payload)
        if task_items:
            result = route_tasks(
                task_items,
                catalog,
                args.current,
                args.current_model,
                available_models,
                args.platform,
                available_qoder_models,
            )
        elif args.text.strip():
            result = route(
                args.text,
                catalog,
                args.current,
                args.current_model,
                available_models,
                args.platform,
                available_qoder_models,
            )
        else:
            parser.print_help()
            return 1
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(format_text(result))
        return 0
    except RouteError as exc:
        print(str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
