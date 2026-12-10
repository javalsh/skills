#!/usr/bin/env python3
"""管理 demo-design 的风格集：列表展示与改名。

用法:
    python3 manage-styles.py list [--json]
    python3 manage-styles.py rename <旧ID> <新ID> [--alias "别称1、别称2"] [--apply]

list   输出全部风格集的 ID / 别称 / 目标工程 / 组件库 / 主色 / 文件完整性 / 参照页面，
       并交叉校验 assets/ 目录与 references/style-sets.md 注册表。

rename 风格改名（或仅改别称）：先做全局一致性替换（目录名 + SKILL.md / references /
       assets / agents 内的引用，按词边界匹配，不会误伤 rpo-web、node-crm-r-web 等
       含同子串的名字），再按 --alias 更新别称三处（AGENTS.md 别称行、style-sets.md
       注册表、SKILL.md 别称表）。默认 dry-run 只打印变更，--apply 才写盘。

退出码: 0 正常; 1 参数或校验失败。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
ASSETS = SKILL_ROOT / "assets"
STYLE_SETS = SKILL_ROOT / "references" / "style-sets.md"

NAME_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".ai-tracker", "dist"}
TEXT_EXTS = {".md", ".html", ".htm", ".yaml", ".yml", ".js", ".py", ".json"}
REQUIRED_FILES = (
    "AGENTS.md",
    "design/foundation.md",
    "design/button.md",
    "design/form.md",
    "design/table.md",
    "design/dialog.md",
    "design/pagination.md",
    "design/nav.md",
    "menu.html",
)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def iter_text_files():
    for path in sorted(SKILL_ROOT.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in TEXT_EXTS:
            continue
        rel = path.relative_to(SKILL_ROOT)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        yield path


def sub_token(text: str, old: str, new: str) -> tuple[str, int]:
    """按词边界替换风格 ID，避免 r-web 命中 rpo-web / node-crm-r-web。"""
    pattern = re.compile(r"(?<![0-9a-z-])" + re.escape(old) + r"(?![0-9a-z-])")
    return pattern.subn(new, text)


def parse_registry() -> dict:
    """解析 style-sets.md 第 1 节注册表，返回 {id: {cells, line}}。"""
    text = read(STYLE_SETS)
    match = re.search(r"^## 1\..*$", text, re.M)
    if not match:
        return {}
    rows = {}
    for line in text[match.end():].split("\n"):
        if line.startswith("## "):
            break
        cells = line.split("|")
        if len(cells) < 3:
            continue
        first = cells[1].strip()
        if not (first.startswith("`") and first.endswith("`")):
            continue
        style_id = first.strip("`")
        rows[style_id] = {"cells": [c.strip() for c in cells[1:-1]]}
    return rows


def parse_agent_head(path: Path) -> dict:
    """从 AGENTS.md 头部提取标题描述 / 别称 / 来源 / 参照页面。"""
    info = {"title": "", "alias": "", "source": "", "reference": ""}
    text = read(path)
    for line in text.split("\n")[:20]:
        line = line.strip()
        if not line:
            continue
        if line.startswith("# AGENTS.md") and not info["title"]:
            info["title"] = re.sub(r"^#\s*AGENTS\.md\s*[—-]\s*", "", line).strip()
        if "**别称**" in line:
            info["alias"] = line.split("：", 1)[-1].split("——")[0].strip().rstrip("。")
        elif "来源" in line and line.startswith(">"):
            info["source"] = line.lstrip("> ").split("：", 1)[-1].strip()
        elif "参照页面" in line:
            info["reference"] = line.lstrip("> ").split("：", 1)[-1].strip()
    return info


def collect_styles() -> dict:
    """汇总 assets 目录现状与注册表，返回 {id: {...}} 与警告列表。"""
    registry = parse_registry()
    warnings = []
    styles = {}

    dirs = sorted(p for p in ASSETS.iterdir() if p.is_dir() and not p.name.startswith(".")) if ASSETS.is_dir() else []
    for directory in dirs:
        style_id = directory.name
        head = parse_agent_head(directory / "AGENTS.md")
        missing = [f for f in REQUIRED_FILES if not (directory / f).is_file()]
        reg = registry.get(style_id, {})
        cells = reg.get("cells", [])
        styles[style_id] = {
            "id": style_id,
            "alias": head["alias"],
            "title": head["title"],
            "target": cells[2] if len(cells) > 2 else "",
            "library": cells[4] if len(cells) > 4 else "",
            "primary": cells[5] if len(cells) > 5 else "",
            "reference": cells[3] if len(cells) > 3 else head["reference"],
            "source": head["source"],
            "files": f"{len(REQUIRED_FILES) - len(missing)}/{len(REQUIRED_FILES)}",
            "missing_files": missing,
            "registered": style_id in registry,
        }
        if not reg:
            warnings.append(f"assets/{style_id} 存在但未在 style-sets.md 注册（走工作流 C 补注册）")
        if missing:
            warnings.append(f"assets/{style_id} 缺少 {len(missing)} 个必备文件：" + "、".join(missing))
    for style_id in registry:
        if not (ASSETS / style_id).is_dir():
            warnings.append(f"style-sets.md 注册了 `{style_id}` 但 assets/{style_id}/ 不存在")
    return {"styles": styles, "warnings": warnings}


def cmd_list(as_json: bool) -> int:
    data = collect_styles()
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0
    out = [f"# demo-design 风格集（{len(data['styles'])} 套）", ""]
    out += ["| ID | 别称 | 目标工程 | 主色 | 文件 | 参照页面 |", "| --- | --- | --- | --- | --- | --- |"]
    for style_id, item in data["styles"].items():
        target = item["target"].strip("`") or "-"
        out.append(
            f"| `{style_id}` | {item['alias'] or '-'} | {target} | {item['primary'] or '-'} | "
            f"{item['files']} | {item['reference'] or '-'} |"
        )
    if data["warnings"]:
        out += ["", "## 警告", ""] + [f"- {w}" for w in data["warnings"]]
    print("\n".join(out))
    return 0


def update_table_alias(text: str, anchor: str, style_id: str, alias: str) -> tuple[str, int]:
    """在 anchor 后的第一张表格里，更新首列为 `style_id` 的行的第二个单元格（别称）。"""
    lines = text.split("\n")
    start = None
    for idx, line in enumerate(lines):
        if re.search(anchor, line):
            start = idx + 1
            break
    if start is None:
        return text, 0
    i = start
    while i < len(lines) and not lines[i].strip().startswith("|"):
        i += 1
        if i - start > 30:
            return text, 0
    count = 0
    while i < len(lines) and lines[i].strip().startswith("|"):
        cells = lines[i].split("|")
        if len(cells) >= 3 and cells[1].strip() == f"`{style_id}`":
            cells[2] = f" {alias} "
            lines[i] = "|".join(cells)
            count += 1
        i += 1
    return "\n".join(lines), count


def current_text(path: Path, pending: dict) -> str:
    """取文本：优先用本次改名暂存的内容（dry-run 也为暂存），否则读盘。"""
    return pending[path] if path in pending else read(path)


def update_alias(style_id: str, alias: str, apply: bool, pending: dict, dir_map: dict) -> list:
    updates = []
    # 1. AGENTS.md 别称行：只替换别称列表，保留原有后缀句式
    agents_new = ASSETS / style_id / "AGENTS.md"
    agents_old = dir_map.get(ASSETS / style_id, ASSETS / style_id) / "AGENTS.md"
    text = current_text(agents_old, pending)
    pattern = re.compile(r"^(> \*\*别称\*\*：)(.*?)(\s*——.*)$", re.M)
    fallback = re.compile(r"^> \*\*别称\*\*：.*$", re.M)
    if pattern.search(text):
        new_text, count = pattern.subn(lambda m: f"{m.group(1)}{alias}{m.group(3)}", text, count=1)
    elif fallback.search(text):
        new_text, count = fallback.subn(f"> **别称**：{alias}。", text, count=1)
    else:
        new_text, count = text, 0
    if count:
        updates.append((f"assets/{style_id}/AGENTS.md", count))
        if apply:
            write(agents_new, new_text)
    else:
        updates.append((f"assets/{style_id}/AGENTS.md（未找到别称行，需人工添加）", 0))
    # 2. style-sets.md 注册表 + 3. SKILL.md 别称表
    for rel, anchor in (("references/style-sets.md", r"^## 1\."), ("SKILL.md", r"风格与工程的对应关系")):
        path = SKILL_ROOT / rel
        new_text, count = update_table_alias(current_text(path, pending), anchor, style_id, alias)
        updates.append((rel, count))
        if apply and count:
            write(path, new_text)
    return updates


def cmd_rename(old: str, new: str, alias: str | None, apply: bool) -> int:
    old_dir = ASSETS / old
    new_dir = ASSETS / new
    errors = []
    if not old_dir.is_dir():
        errors.append(f"风格目录不存在：assets/{old}/")
    if not NAME_PATTERN.fullmatch(new) or len(new) >= 64:
        errors.append(f"新 ID `{new}` 不符合 kebab-case（小写字母 / 数字 / 连字符，且小于 64 字符）")
    if old != new and new_dir.exists():
        errors.append(f"目标目录已存在：assets/{new}/")
    if old == new and not alias:
        errors.append("新旧 ID 相同且未提供 --alias，无可执行变更")
    registry = parse_registry()
    if old not in registry:
        errors.append(f"style-sets.md 注册表中未找到 `{old}`（请确认风格 ID）")
    if errors:
        for item in errors:
            print(f"错误：{item}", file=sys.stderr)
        return 1

    mode = "apply" if apply else "dry-run"
    action = "改别称" if old == new else f"改名：{old} → {new}"
    print(f"[{mode}] 风格{action}" + (f"（别称：{alias}）" if alias else ""))

    # 1. 全局文本替换（词边界，不误伤含同子串的名字）；仅 ID 变化时执行
    pending: dict = {}   # 待写盘内容：dry-run 也暂存，供别称预览基于替换后文本计算
    dir_map: dict = {}   # 新目录 → 旧目录：dry-run 未重命名时用于定位文件
    if old != new:
        total = 0
        for path in iter_text_files():
            text = read(path)
            new_text, count = sub_token(text, old, new)
            if not count:
                continue
            rel = str(path.relative_to(SKILL_ROOT))
            print(f"  替换 {count:>3} 处  {rel}")
            total += count
            pending[path] = new_text
            if apply:
                write(path, new_text)
        print(f"  共 {total} 处文本替换" + ("，已写入" if apply else ""))

        # 2. 目录重命名
        print(f"  目录 assets/{old}/ → assets/{new}/")
        if apply:
            old_dir.rename(new_dir)
        else:
            dir_map[new_dir] = old_dir

    # 3. 别称更新
    if alias:
        for rel, count in update_alias(new, alias, apply, pending, dir_map):
            note = f"{count} 处" if count else "待人工处理"
            print(f"  别称 {note}  {rel}")
    print(
        "  提示：references/style-sets.md 第 1 节下方的「别称来源于团队日常口径」说明段落"
        + "，如涉及本次改名 / 改别称，请人工复核"
    )
    if not apply:
        print("dry-run 结束；确认无误后加 --apply 执行")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="demo-design 风格集管理（列表 / 改名）")
    sub = parser.add_subparsers(dest="command", required=True)

    list_parser = sub.add_parser("list", help="列出全部风格集并校验注册一致性")
    list_parser.add_argument("--json", action="store_true", help="输出 JSON")

    rename_parser = sub.add_parser("rename", help="重命名风格（ID 改名 / 仅改别称）")
    rename_parser.add_argument("old", help="现有风格 ID")
    rename_parser.add_argument("new", help="新风格 ID")
    rename_parser.add_argument("--alias", help="同时更新别称，如 \"启明星、启明星端\"")
    rename_parser.add_argument("--apply", action="store_true", help="执行写入（默认 dry-run）")

    args = parser.parse_args()
    if args.command == "list":
        return cmd_list(args.json)
    return cmd_rename(args.old, args.new, args.alias, args.apply)


if __name__ == "__main__":
    sys.exit(main())
