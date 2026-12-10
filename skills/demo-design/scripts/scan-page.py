#!/usr/bin/env python3
"""盘点页面或 demo 目录的视觉现状，供 demo-design 改造流程建立风格映射表。

用法:
    python3 scan-page.py <目录或文件> [--json] [--top N]

输出:
    默认输出 Markdown 报告，--json 输出结构化 JSON。报告包含:
    1. 文件清单（html / css / js / 其他资源）
    2. 共享资源（被 >=2 个页面引用的 css / js）
    3. 页面概览（title / 行数 / 内联样式块 / 外链资源数）
    4. token 盘点（色值 / 圆角 / 字号 / 字重，按出现次数降序）
    5. 组件库前缀识别（el- / ant- / elp- / van- / arco- / s-）
    6. JS 选择器依赖（querySelector / getElementById / classList 等引用的类名与 id）

退出码: 0 正常; 1 输入不存在或未找到可扫描文件。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "dist", ".ai-tracker", "__pycache__", ".idea", ".vscode"}
HTML_EXT = {".html", ".htm"}
CSS_EXT = {".css"}
JS_EXT = {".js", ".mjs", ".cjs"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico"}
FONT_EXT = {".woff", ".woff2", ".ttf", ".eot", ".otf"}

# 组件库类名前缀 -> 名称。s- / v- 易与业务类名混淆，报告中单独标注。
LIB_PREFIXES = {
    "el": "Element Plus",
    "ant": "Ant Design",
    "elp": "Element Plus（elp 命名空间）",
    "van": "Vant",
    "arco": "Arco Design",
    "s": "zpfe s- 组件（可能含业务类名）",
}

RE_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)
RE_STYLE_BLOCK = re.compile(r"<style[^>]*>(.*?)</style>", re.S | re.I)
RE_INLINE_SCRIPT = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S | re.I)
RE_LINK_CSS = re.compile(r"""<link[^>]+href=["']([^"']+\.css[^"']*)["']""", re.I)
RE_SCRIPT_SRC = re.compile(r"""<script[^>]+src=["']([^"']+)["']""", re.I)
RE_CLASS_ATTR = re.compile(r"""class=["']([^"']+)["']""", re.I)
RE_CSS_CLASS_SEL = re.compile(r"\.(-?[_a-zA-Z][\w-]*)")
RE_HEX = re.compile(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\b")
RE_RGB = re.compile(r"rgba?\(\s*\d+[^)]*\)")
RE_RADIUS = re.compile(r"border-radius\s*:\s*([^;{}]+)")
RE_FONT_SIZE = re.compile(r"font-size\s*:\s*([^;{}]+)")
RE_FONT_WEIGHT = re.compile(r"font-weight\s*:\s*([^;{}]+)")

JS_SELECTOR_PATTERNS = [
    ("querySelector", re.compile(r"querySelector(?:All)?\(\s*[\"'`]([^\"'`]+)[\"'`]")),
    ("getElementById", re.compile(r"getElementById\(\s*[\"'`]([^\"'`]+)[\"'`]")),
    ("getElementsByClassName", re.compile(r"getElementsByClassName\(\s*[\"'`]([^\"'`]+)[\"'`]")),
    ("closest", re.compile(r"closest\(\s*[\"'`]([^\"'`]+)[\"'`]")),
    ("matches", re.compile(r"matches\(\s*[\"'`]([^\"'`]+)[\"'`]")),
    ("classList", re.compile(r"classList\.(?:add|remove|toggle|contains)\(\s*[\"'`]([^\"'`]+)[\"'`]")),
    ("jquery", re.compile(r"\$\(\s*[\"'`]([^\"'`]+)[\"'`]")),
]

RE_SELECTOR_TOKEN = re.compile(r"[.#]([-\w]+)")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def iter_files(root: Path):
    if root.is_file():
        yield root
        return
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in rel_parts):
            continue
        yield path


def normalize_color(raw: str) -> str:
    if raw.startswith("#"):
        return raw.lower()
    return re.sub(r"\s*([,/])\s*", r"\1", raw.lower())


def normalize_value(raw: str) -> str:
    return re.sub(r"\s+", " ", raw.strip().lower())


def collect_tokens(css_text: str, counter: Counter, radius: Counter, font_size: Counter, font_weight: Counter):
    for match in RE_HEX.finditer(css_text):
        counter[normalize_color(match.group(0))] += 1
    for match in RE_RGB.finditer(css_text):
        counter[normalize_color(match.group(0))] += 1
    for match in RE_RADIUS.finditer(css_text):
        radius[normalize_value(match.group(1))] += 1
    for match in RE_FONT_SIZE.finditer(css_text):
        font_size[normalize_value(match.group(1))] += 1
    for match in RE_FONT_WEIGHT.finditer(css_text):
        font_weight[normalize_value(match.group(1))] += 1


def collect_classes(text: str, class_names: set):
    for match in RE_CLASS_ATTR.finditer(text):
        for name in match.group(1).split():
            if name:
                class_names.add(name)
    for match in RE_CSS_CLASS_SEL.finditer(text):
        class_names.add(match.group(1))


def collect_js_selectors(js_text: str, result: dict, source: str):
    for kind, pattern in JS_SELECTOR_PATTERNS:
        for match in pattern.finditer(js_text):
            selector = match.group(1).strip()
            if not selector:
                continue
            result[(kind, selector)].add(source)


def scan(root: Path, top: int) -> dict:
    html_files, css_files, js_files, other_files = [], [], [], []
    colors, radius, font_size, font_weight = Counter(), Counter(), Counter(), Counter()
    class_names: set = set()
    js_selectors = defaultdict(set)
    ref_counter = Counter()
    ref_pages = defaultdict(list)
    pages = []

    for path in iter_files(root):
        ext = path.suffix.lower()
        rel = path.name if root.is_file() else str(path.relative_to(root))
        text = read_text(path)
        line_count = text.count("\n") + 1 if text else 0

        if ext in HTML_EXT:
            html_files.append((rel, line_count, path))
            title_match = RE_TITLE.search(text)
            title = title_match.group(1).strip() if title_match else ""
            style_blocks = RE_STYLE_BLOCK.findall(text)
            css_refs = [r for r in RE_LINK_CSS.findall(text) if not r.startswith(("http://", "https://", "//"))]
            js_refs = [r for r in RE_SCRIPT_SRC.findall(text) if not r.startswith(("http://", "https://", "//"))]
            inline_js = RE_INLINE_SCRIPT.findall(text)
            pages.append({
                "file": rel,
                "title": re.sub(r"\s+", " ", title)[:80],
                "lines": line_count,
                "inline_style_blocks": len(style_blocks),
                "external_css": sorted(set(css_refs)),
                "external_js": sorted(set(js_refs)),
            })
            for block in style_blocks:
                collect_tokens(block, colors, radius, font_size, font_weight)
            collect_classes(text, class_names)
            for js_text in inline_js:
                collect_js_selectors(js_text, js_selectors, rel)
            for ref in set(css_refs) | set(js_refs):
                norm = ref.split("?")[0].split("#")[0].lstrip("./")
                ref_counter[norm] += 1
                ref_pages[norm].append(rel)
        elif ext in CSS_EXT:
            css_files.append((rel, line_count))
            collect_tokens(text, colors, radius, font_size, font_weight)
            collect_classes(text, class_names)
        elif ext in JS_EXT:
            js_files.append((rel, line_count))
            collect_js_selectors(text, js_selectors, rel)
        else:
            kind = "image" if ext in IMG_EXT else "font" if ext in FONT_EXT else "other"
            other_files.append((rel, line_count, kind))

    prefix_counter = defaultdict(set)
    for name in class_names:
        head = name.split("-", 1)[0].lower()
        if head in LIB_PREFIXES and "-" in name:
            prefix_counter[LIB_PREFIXES[head]].add(name)

    shared = {
        ref: sorted(set(pages_))
        for ref, pages_ in ref_pages.items()
        if ref_counter[ref] >= 2
    }

    selector_list = []
    for (kind, selector), sources in sorted(js_selectors.items()):
        tokens = sorted({t for t in RE_SELECTOR_TOKEN.findall(selector)}) or [selector]
        selector_list.append({
            "kind": kind,
            "selector": selector,
            "tokens": tokens,
            "files": sorted(sources),
        })

    return {
        "input": str(root),
        "counts": {
            "html": len(html_files),
            "css": len(css_files),
            "js": len(js_files),
            "other": len(other_files),
        },
        "html_files": [{"file": f, "lines": ln} for f, ln, _ in html_files],
        "css_files": [{"file": f, "lines": ln} for f, ln in css_files],
        "js_files": [{"file": f, "lines": ln} for f, ln in js_files],
        "other_files": [{"file": f, "kind": k} for f, _, k in other_files],
        "pages": pages,
        "shared_resources": shared,
        "tokens": {
            "colors": colors.most_common(top),
            "border_radius": radius.most_common(top),
            "font_size": font_size.most_common(top),
            "font_weight": font_weight.most_common(top),
        },
        "library_prefixes": {
            name: {"count": len(names), "samples": sorted(names)[:8]}
            for name, names in sorted(prefix_counter.items())
        },
        "js_selectors": selector_list,
    }


def render_markdown(data: dict, top: int) -> str:
    out = ["# 页面盘点报告", "", f"- 输入：`{data['input']}`"]
    c = data["counts"]
    out += [f"- 扫描文件：html {c['html']} / css {c['css']} / js {c['js']} / 其他 {c['other']}", ""]

    out += ["## 1. 文件清单", ""]
    out += ["| 文件 | 类型 | 行数 |", "| --- | --- | --- |"]
    for f in data["html_files"]:
        out.append(f"| `{f['file']}` | html | {f['lines']} |")
    for f in data["css_files"]:
        out.append(f"| `{f['file']}` | css | {f['lines']} |")
    for f in data["js_files"]:
        out.append(f"| `{f['file']}` | js | {f['lines']} |")
    for f in data["other_files"]:
        out.append(f"| `{f['file']}` | {f['kind']} | - |")
    out.append("")

    out += ["## 2. 共享资源（被多个页面引用，改造时只改一份）", ""]
    if data["shared_resources"]:
        out += ["| 资源 | 引用页面 |", "| --- | --- |"]
        for ref, used_by in data["shared_resources"].items():
            out.append(f"| `{ref}` | {', '.join('`%s`' % u for u in used_by)} |")
    else:
        out.append("（无共享资源，各页面自包含）")
    out.append("")

    out += ["## 3. 页面概览", ""]
    out += ["| 页面 | title | 行数 | 内联 style | 外链 css | 外链 js |", "| --- | --- | --- | --- | --- | --- |"]
    for p in data["pages"]:
        out.append(
            f"| `{p['file']}` | {p['title'] or '-'} | {p['lines']} | "
            f"{p['inline_style_blocks']} | {len(p['external_css'])} | {len(p['external_js'])} |"
        )
    out.append("")

    out += ["## 4. token 盘点（按出现次数降序）", ""]
    for key, label in (
        ("colors", "色值"),
        ("border_radius", "圆角 border-radius"),
        ("font_size", "字号 font-size"),
        ("font_weight", "字重 font-weight"),
    ):
        items = data["tokens"][key]
        out.append(f"### {label}")
        out.append("")
        if items:
            out += ["| 值 | 次数 |", "| --- | --- |"]
            for value, count in items:
                out.append(f"| `{value}` | {count} |")
        else:
            out.append("（未采集到）")
        out.append("")

    out += ["## 5. 组件库前缀识别", ""]
    if data["library_prefixes"]:
        out += ["| 组件库 | 不同类名数 | 示例 |", "| --- | --- | --- |"]
        for name, info in data["library_prefixes"].items():
            samples = "、".join(f"`.{s}`" for s in info["samples"])
            out.append(f"| {name} | {info['count']} | {samples} |")
    else:
        out.append("（未识别到组件库前缀，可能是裸类名自绘页面）")
    out.append("")

    out += ["## 6. JS 选择器依赖（改造类名 / 结构时必须同步）", ""]
    if data["js_selectors"]:
        out += ["| 类型 | 选择器 | 涉及 | 出现文件 |", "| --- | --- | --- | --- |"]
        for item in data["js_selectors"][:top]:
            tokens = "、".join(f"`{t}`" for t in item["tokens"]) or "-"
            files = "、".join(f"`{f}`" for f in item["files"])
            out.append(f"| {item['kind']} | `{item['selector']}` | {tokens} | {files} |")
        if len(data["js_selectors"]) > top:
            out.append(f"| ... | 其余 {len(data['js_selectors']) - top} 条已省略（--top 调整） | | |")
    else:
        out.append("（未发现 JS 选择器依赖，纯静态页面）")
    out.append("")

    out += [
        "## 7. 改造提示",
        "",
        "- token 盘点的取值需映射到目标风格 `design/foundation.md` 的值；出现次数高的值优先处理",
        "- 第 6 节列出的类名 / id 一旦改名，必须同步修改对应 JS，否则交互失效",
        "- 第 2 节的共享资源在输出目录中保持一份，各页面相对引用路径不变",
        "",
    ]
    return "\n".join(out)


def main() -> int:
    parser = argparse.ArgumentParser(description="盘点页面或 demo 目录的视觉现状（demo-design 改造流程）")
    parser.add_argument("target", help="待盘点的目录或单个 HTML 文件")
    parser.add_argument("--json", action="store_true", help="输出 JSON 而非 Markdown")
    parser.add_argument("--top", type=int, default=20, help="各类列表最多展示条数（默认 20）")
    args = parser.parse_args()

    root = Path(args.target).expanduser()
    if not root.exists():
        print(f"错误：输入不存在 -> {root}", file=sys.stderr)
        return 1
    if root.is_file() and root.suffix.lower() not in HTML_EXT | CSS_EXT | JS_EXT:
        print(f"错误：输入文件不是 html / css / js -> {root}", file=sys.stderr)
        return 1

    data = scan(root, args.top)
    if sum(data["counts"].values()) == 0:
        print(f"错误：未找到可扫描文件 -> {root}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(data, args.top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
