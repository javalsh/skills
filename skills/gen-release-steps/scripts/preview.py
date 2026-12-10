#!/usr/bin/env python3
"""preview.py — 将 render.py 产出的 Confluence XHTML（page_body.xml）转为
本地可直接打开的 HTML 预览，发布前先肉眼检查排版与内容。

只做展示层转换，不修改任何文件：
- status 宏        → 彩色徽标
- expand 宏        → <details> 折叠
- code 宏          → 带标题的 <pre> 代码块（CDATA 内容转义）
- info/note/warning → 带标题的提示框
- ac:task-list     → ☐/☑ 复选清单
- ac:link + ri:user → @姓名 标签（本地预览拿不到 wiki 显示名，故只读同目录
  release_data.json 取 userkey→姓名映射；映射缺失时显示「@未知账号」并把 userkey
  放进 title，绝不静默留空）
- 其余 ac:/ri: 命名空间标签解包保留内容

用法：
    python3 preview.py [--input page_body.xml] [--output preview.html] [--open]
    --output 缺省为 <input 同目录>/preview.html；--open 用默认浏览器打开。
"""

import argparse
import html
import json
import re
import sys
import webbrowser
from pathlib import Path
from typing import Dict, Optional

# Confluence status 宏配色 → CSS 颜色（文字色按底色深浅选择）
STATUS_COLOURS = {
    "Blue": ("#3572B0", "#ffffff"),
    "Green": ("#14892C", "#ffffff"),
    "Yellow": ("#F6C342", "#333333"),
    "Grey": ("#707070", "#ffffff"),
    "Red": ("#D04437", "#ffffff"),
    "Purple": ("#654982", "#ffffff"),
}

_MACRO_RE = re.compile(
    r'<ac:structured-macro[^>]*ac:name="(?P<name>[^"]+)"[^>]*>'
    r"(?P<body>.*?)</ac:structured-macro>", re.S)

# wiki 上的 @人：<ac:link><ri:user ri:userkey="…" /></ac:link>，无可见文本
_MENTION_RE = re.compile(
    r'<ac:link>\s*<ri:user ri:userkey="(?P<userkey>[^"]+)"\s*/>\s*</ac:link>')


def _param(block: str, name: str) -> Optional[str]:
    m = re.search(rf'<ac:parameter ac:name="{name}">(.*?)</ac:parameter>',
                  block, re.S)
    return m.group(1).strip() if m else None


def _rich_body(block: str) -> str:
    m = re.search(r"<ac:rich-text-body>(.*?)</ac:rich-text-body>", block, re.S)
    return m.group(1) if m else block


def _convert_status(block: str) -> str:
    title = _param(block, "title") or ""
    bg, fg = STATUS_COLOURS.get(_param(block, "colour") or "Grey",
                                STATUS_COLOURS["Grey"])
    return (f'<span class="status-badge" style="background:{bg};color:{fg};">'
            f"{title}</span>")


def _convert_expand(block: str) -> str:
    title = _param(block, "title") or "展开"
    return (f'<details class="expand"><summary>{title}</summary>'
            f"<div>{_rich_body(block)}</div></details>")


def _convert_code(block: str) -> str:
    m = re.search(r"<!\[CDATA\[(.*?)\]\]>", block, re.S)
    content = html.escape(m.group(1)) if m else ""
    title = _param(block, "title") or ""
    header = f'<div class="code-title">{title}</div>' if title else ""
    return f'<div class="codeblock">{header}<pre>{content}</pre></div>'


def _convert_callout(name: str, block: str) -> str:
    title = _param(block, "title")
    header = f"<strong>{title}</strong> " if title else ""
    return f'<div class="callout callout-{name}">{header}{_rich_body(block)}</div>'


def _convert_macros(body: str) -> str:
    def repl(m: re.Match) -> str:
        name, block = m.group("name"), m.group("body")
        if name == "status":
            return _convert_status(block)
        if name == "expand":
            return _convert_expand(block)
        if name == "code":
            return _convert_code(block)
        if name in ("info", "note", "warning"):
            return _convert_callout(name, block)
        return _rich_body(block)  # 未知宏：解包保留内容

    prev = None
    while prev != body:  # 宏解包后可能露出内层宏，循环到稳定
        prev = body
        body = _MACRO_RE.sub(repl, body)
    return body


def _convert_tasks(body: str) -> str:
    body = body.replace("<ac:task-list>", '<ul class="task-list">') \
               .replace("</ac:task-list>", "</ul>")
    body = body.replace("<ac:task>", "<li>").replace("</ac:task>", "</li>")
    body = re.sub(r"<ac:task-id>.*?</ac:task-id>", "", body, flags=re.S)
    body = re.sub(r"<ac:task-status>\s*complete\s*</ac:task-status>",
                  '<span class="task-box done">☑</span>', body)
    body = re.sub(r"<ac:task-status>.*?</ac:task-status>",
                  '<span class="task-box">☐</span>', body, flags=re.S)
    body = re.sub(r"</?ac:task-body>", "", body)
    return body


def _convert_mentions(body: str, names: Dict[str, str]) -> str:
    """@人 转为可读标签；姓名未知时保留 userkey 线索，不留空。"""
    def repl(m: re.Match) -> str:
        userkey = m.group("userkey").strip()
        name = str(names.get(userkey) or "").strip()
        if name:
            return f'<span class="mention">@{html.escape(name)}</span>'
        return (f'<span class="mention mention-unknown" '
                f'title="userkey {html.escape(userkey)}">@未知账号</span>')

    return _MENTION_RE.sub(repl, body)


def _collect_user_names(node: object, out: Dict[str, str]) -> None:
    """递归收集所有带 userkey 的人员对象；不限定字段名，后续新增人员字段无需改这里。"""
    if isinstance(node, dict):
        userkey = str(node.get("userkey") or "").strip()
        name = str(node.get("name") or "").strip()
        if userkey and name:
            out.setdefault(userkey, name)
        for value in node.values():
            _collect_user_names(value, out)
    elif isinstance(node, list):
        for item in node:
            _collect_user_names(item, out)


def load_user_names(path: Optional[Path]) -> Dict[str, str]:
    """从 release_data.json 取 userkey → 姓名映射（只读），供预览显示 @人。

    文件缺失或非法时返回空映射，预览降级为「@未知账号」而不报错。
    """
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    names: Dict[str, str] = {}
    _collect_user_names(data, names)
    return names


def to_html(body: str, names: Optional[Dict[str, str]] = None) -> str:
    """Confluence XHTML → 独立可打开的 HTML 文档；names 为 userkey→姓名。"""
    body = _convert_macros(body)
    body = _convert_mentions(body, names or {})
    body = _convert_tasks(body)
    # 兜底：剥掉剩余 ac:/ri: 命名空间标签，保留内容
    body = re.sub(r"</?(?:ac|ri):[a-zA-Z-]+(?:\s[^>]*)?/?>", "", body)
    return _wrap(body)


CSS = """
body { font-family: -apple-system, "PingFang SC", "Microsoft YaHei", sans-serif;
       max-width: 1080px; margin: 24px auto; padding: 0 16px; color: #172b4d; }
table { border-collapse: collapse; margin: 8px 0 16px; width: 100%; }
th, td { border: 1px solid #dfe1e6; padding: 6px 10px; text-align: left;
         vertical-align: top; }
th { background: #f4f5f7; }
code { background: #f4f5f7; border-radius: 3px; padding: 1px 4px;
       font-family: Menlo, Consolas, monospace; font-size: 0.9em;
       word-break: break-all; }
.status-badge { border-radius: 3em; padding: 2px 10px; font-size: 0.85em;
                font-weight: 600; white-space: nowrap; }
.callout { border-radius: 4px; padding: 10px 14px; margin: 8px 0; }
.callout-info { background: #deebff; }
.callout-note { background: #f4f5f7; }
.callout-warning { background: #fffae6; }
details.expand { display: inline; }
details.expand summary { display: inline; cursor: pointer; color: #0052cc; }
details.expand > div { margin: 6px 0; }
.codeblock { border: 1px solid #dfe1e6; border-radius: 4px; margin: 8px 0; }
.code-title { background: #f4f5f7; padding: 4px 10px; font-size: 0.85em;
              border-bottom: 1px solid #dfe1e6; }
.codeblock pre { margin: 0; padding: 10px; overflow-x: auto; font-size: 0.85em; }
ul.task-list { list-style: none; padding-left: 4px; }
.task-box { margin-right: 6px; color: #707070; }
.task-box.done { color: #14892C; }
.mention { background: #deebff; border-radius: 3px; padding: 1px 5px;
           color: #0052cc; white-space: nowrap; }
.mention-unknown { background: #f4f5f7; color: #707070; }
"""


def _wrap(body: str) -> str:
    return ("<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n"
            "<meta charset=\"utf-8\">\n<title>上线步骤预览</title>\n"
            f"<style>{CSS}</style>\n</head>\n<body>\n"
            "<p style=\"color:#707070;font-size:0.85em;\">"
            "本地预览（样式与 Confluence 实际渲染略有差异）</p>\n"
            f"{body}\n</body>\n</html>\n")


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="page_body.xml 转本地 HTML 预览")
    parser.add_argument("--input", default="page_body.xml",
                        help="render.py 的输出文件（默认 page_body.xml）")
    parser.add_argument("--output", default=None,
                        help="预览 HTML 输出路径（默认 <input 同目录>/preview.html）")
    parser.add_argument("--data", default=None,
                        help="release_data.json 路径，只读取其中 userkey→姓名 以显示 @人"
                             "（缺省取 --input 同目录下的 release_data.json）")
    parser.add_argument("--open", action="store_true",
                        help="生成后用默认浏览器打开")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    source = Path(args.input)
    if not source.is_file():
        print(f"Error: 输入文件不存在：{source}", file=sys.stderr)
        return 2
    output = Path(args.output) if args.output else source.parent / "preview.html"
    data_path = Path(args.data) if args.data else source.parent / "release_data.json"
    output.write_text(to_html(source.read_text(encoding="utf-8"),
                              load_user_names(data_path)),
                      encoding="utf-8")
    print(f"===== 预览已生成：{output} =====")
    if args.open:
        webbrowser.open(output.resolve().as_uri())
    return 0


if __name__ == "__main__":
    sys.exit(main())
