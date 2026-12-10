#!/usr/bin/env python3
"""
render.py — 读取 release_data.json，按 release-data.schema.json 校验必填字段，
通过后用 Jinja2 模板渲染为 Confluence Storage Format XHTML，输出 page_body.xml。

校验为 schema 驱动：针对 release-data.schema.json 使用的 JSON Schema 子集
（type/required/properties/items/minItems/minLength/enum/const/minimum/$ref/oneOf）
做通用校验并一次性列出全部错误；另校验 steps 条目 order 从 1 连续递增（无法用
schema 表达）。新增步骤类型时只需扩展 schema 与模板，校验自动跟随。

用法（在存放 release_data.json 的目录下执行）：
    uv run --with jinja2 python3 <skill_dir>/scripts/render.py                     # 当前目录：release_data.json -> page_body.xml
    uv run --with jinja2 python3 <skill_dir>/scripts/render.py --input <文件或目录> [--output <输出文件>]
"""

import argparse
import importlib.util
import json
import sys
import uuid
from pathlib import Path

try:
    from jinja2 import Environment, FileSystemLoader
    from markupsafe import Markup, escape
except ImportError:
    print("Error: jinja2 is required. Run: uv run --with jinja2 python3 render.py", file=sys.stderr)
    sys.exit(1)

SKILL_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = SKILL_DIR / "assets"
SCHEMA_FILE = ASSETS_DIR / "release-data.schema.json"
TEMPLATE_FILE = "release-steps-template.xml.j2"

# 模板里的 kibana / grafana 深链从 PROFILE 取站点与看板标识，不写死在模板里
_tp_spec = importlib.util.spec_from_file_location(
    "team_profile", SKILL_DIR / "scripts" / "team_profile.py")
team_profile = importlib.util.module_from_spec(_tp_spec)
sys.modules.setdefault("team_profile", team_profile)
_tp_spec.loader.exec_module(team_profile)
PROFILE, PROFILE_WARNINGS = team_profile.load()
team_profile.warn_to_stderr(PROFILE_WARNINGS)

_TYPE_CHECKS = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
}


def load_schema(schema_path: Path) -> dict:
    """加载 release-data.schema.json（release_data.json 的权威结构定义）。"""
    with open(schema_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _resolve_ref(root: dict, ref: str) -> dict:
    node = root
    for part in ref.lstrip("#").strip("/").split("/"):
        node = node[part]
    return node


def _expand(root: dict, node: dict) -> dict:
    while isinstance(node, dict) and "$ref" in node:
        node = _resolve_ref(root, node["$ref"])
    return node


def _validate_node(instance, node, root, path, errors):
    """按 schema 子集递归校验，错误追加到 errors（不提前终止，保证一次报全）。"""
    node = _expand(root, node)

    expected = node.get("type")
    if expected and not _TYPE_CHECKS[expected](instance):
        errors.append(f"{path}: 类型应为 {expected}")
        return
    if "enum" in node and instance not in node["enum"]:
        errors.append(f"{path}: 取值应为 {'/'.join(map(str, node['enum']))} 之一")
        return
    if "const" in node and instance != node["const"]:
        errors.append(f"{path}: 取值应为 {node['const']}")
        return
    if isinstance(instance, str) and node.get("minLength") and not instance.strip():
        errors.append(f"{path}: 不能为空")
        return
    if isinstance(instance, int) and not isinstance(instance, bool) and "minimum" in node and instance < node["minimum"]:
        errors.append(f"{path}: 不能小于 {node['minimum']}")
        return

    if isinstance(instance, dict):
        for req in node.get("required", []):
            if req not in instance:
                errors.append(f"{path}: 缺少必填字段 '{req}'")
        for key, sub in node.get("properties", {}).items():
            if key in instance:
                _validate_node(instance[key], sub, root, f"{path}.{key}", errors)
        for branch in node.get("oneOf", []):
            branch = _expand(root, branch)
            const = branch.get("properties", {}).get("type", {}).get("const")
            if const is None or instance.get("type") != const:
                continue
            for req in branch.get("required", []):
                if req not in instance:
                    errors.append(f"{path}: '{const}' 类型步骤缺少必填字段 '{req}'")
            # 分支自带的属性约束也要走一遍：services 被 sql / config 两种步骤共用，
            # items 的形态（dbService / configService）只在分支里钉死，
            # 不校验分支属性等于这两种结构都没有约束
            for key, sub in branch.get("properties", {}).items():
                if key != "type" and key in instance:
                    _validate_node(instance[key], sub, root, f"{path}.{key}", errors)
            break
    elif isinstance(instance, list):
        min_items = node.get("minItems")
        if min_items and len(instance) < min_items:
            errors.append(f"{path}: 至少需要 {min_items} 个元素")
        item_schema = node.get("items")
        if item_schema:
            for i, item in enumerate(instance):
                _validate_node(item, item_schema, root, f"{path}[{i}]", errors)


def validate_release_data(data: dict, schema: dict) -> list:
    """校验 release_data，返回错误列表（为空表示通过）。"""
    if not isinstance(data, dict):
        return ["release_data: 顶层结构必须是 JSON 对象"]

    errors = []
    _validate_node(data, schema, schema, "release_data", errors)

    # 条目顺序从 1 连续递增（无法用 schema 表达，单独校验）
    steps = data.get("steps")
    if isinstance(steps, list):
        for i, step in enumerate(steps):
            if isinstance(step, dict) and step.get("order") != i + 1:
                errors.append(
                    f"release_data.steps[{i}].order: 条目顺序必须从 1 连续递增"
                    f"（期望 {i + 1}，实际 {step.get('order')}）"
                )
    return errors


def _filter_nl2br(value):
    """先转义再把换行替换为 <br />（多行配置值在段落内保留换行）。"""
    escaped = escape("" if value is None else str(value))
    return Markup("<br />".join(str(escaped).split("\n")))


def _filter_collapse_ws(value):
    """把连续空白（含换行）压成单个空格（配置值与 key 同行输出，不换行）。"""
    return " ".join(("" if value is None else str(value)).split())


def _filter_cdata(value):
    """守卫 CDATA 结束符 ]]>，避免 SQL 内容提前闭合 CDATA 段。"""
    text = "" if value is None else str(value)
    return Markup(text.replace("]]>", "]]]]><![CDATA[>"))


def build_env(assets_dir: Path) -> Environment:
    """构造 Jinja2 环境：autoescape 开启，注册模板专用 filter 与 macro-id 生成。"""
    env = Environment(
        loader=FileSystemLoader(str(assets_dir)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["nl2br"] = _filter_nl2br
    env.filters["collapse_ws"] = _filter_collapse_ws
    env.filters["cdata"] = _filter_cdata
    env.globals["macro_id"] = lambda: str(uuid.uuid4())
    return env


def render_page(data: dict, env: Environment) -> str:
    """用模板渲染页面正文（Confluence Storage Format XHTML）。

    profile 作为模板全局变量传入，提供团队的可观测平台地址与看板标识。
    """
    template = env.get_template(TEMPLATE_FILE)
    return template.render(profile=PROFILE, **data)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="渲染 release_data.json 为 Confluence Storage Format（page_body.xml）")
    parser.add_argument("--input", help="release_data.json 文件或其所在目录（缺省：当前目录下的 release_data.json）")
    parser.add_argument("--output", help="输出文件路径（缺省：与输入同目录的 page_body.xml）")
    args = parser.parse_args(argv)

    input_path = Path(args.input) if args.input else Path.cwd()
    if input_path.is_dir():
        input_path = input_path / "release_data.json"
    if not input_path.is_file():
        print(
            f"Error: 未找到 {input_path}\n"
            f"请先运行 collect_diff.py 生成 release_data.json，并用 --input 指定正确路径。",
            file=sys.stderr,
        )
        return 1

    try:
        with open(input_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        print(f"Error: {input_path.name} 不是合法 JSON：{e}", file=sys.stderr)
        return 1

    schema = load_schema(SCHEMA_FILE)
    errors = validate_release_data(data, schema)
    if errors:
        print(
            f"Error: {input_path.name} 校验未通过，共 {len(errors)} 处，请逐项补充后重试：",
            file=sys.stderr,
        )
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    env = build_env(ASSETS_DIR)
    output = render_page(data, env)

    out_path = Path(args.output) if args.output else input_path.parent / "page_body.xml"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(output)
    print(f"Rendered: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
