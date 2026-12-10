#!/usr/bin/env python3
"""
render.py — 读取 api_data.json，用 Jinja2 模板渲染为 Confluence Storage Format，输出 page_body.xml。

渲染时自动将返回参数包装为固定的响应结构：code / message / taskId / time / data，
其中 data 内包含接口的实际返回字段。

用法（在 Java 工程根目录下执行）：
    uv run --with jinja2 python3 <skill_dir>/scripts/render.py            # 单文件：api_data.json -> page_body.xml
    uv run --with jinja2 python3 <skill_dir>/scripts/render.py --all      # 批量：api_data_*.json -> page_body_*.xml
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Optional

# Windows 控制台/重定向输出统一用 UTF-8，避免中文乱码或 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

try:
    from jinja2 import Environment, FileSystemLoader
except ImportError:
    print("Error: jinja2 is required. Run: uv run --with jinja2 python3 render.py", file=sys.stderr)
    sys.exit(1)


RESPONSE_WRAPPER = [
    {"name": "code", "type": "int", "desc": "操作状态（200：成功，其他：失败）", "children": []},
    {"name": "message", "type": "String", "desc": "操作消息", "children": []},
    {"name": "taskId", "type": "String", "desc": "任务号", "children": []},
    {"name": "time", "type": "String", "desc": "操作时间", "children": []},
    {"name": "data", "type": "Object", "desc": "数据", "children": []},
]

DEFAULT_RESPONSE_EXAMPLE = {
    "code": 200,
    "message": "操作成功",
    "taskId": "TASK00000000001",
    "time": "2026-08-17 10:00:00",
    "data": {},
}


def compute_depth(params, current=0):
    """递归计算参数树的最大嵌套深度。"""
    max_d = current
    for p in params:
        if p.get("children"):
            d = compute_depth(p["children"], current + 1)
            if d > max_d:
                max_d = d
    return max_d


CONFIG_FILE = ".ai/gen-wiki-doc.yaml"
CONFIG_REQUIRED_KEYS = ["domain", "preDomain", "internalDomain", "requestPath"]


def _unquote(value: str) -> str:
    """剥掉 YAML 标量值两侧成对的单/双引号（requestPath: "" → 空字符串）。"""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    return value


def load_config(cwd: Path) -> dict:
    """
    从当前工作目录读取 .ai/gen-wiki-doc.yaml。
    缺少时输出引导说明并退出。
    """
    config_path = cwd / CONFIG_FILE
    if not config_path.exists():
        print(
            f"Error: 未找到配置文件 {CONFIG_FILE}\n"
            f"请在 Java 工程根目录创建该文件并填写以下字段：\n"
            f"\n"
            f"  mkdir -p .ai\n"
            f"  cat > .ai/gen-wiki-doc.yaml << 'EOF'\n"
            f"  domain: https://your-domain.com\n"
            f"  preDomain: https://your-pre-internal-domain.com\n"
            f"  internalDomain: https://your-prod-internal-domain.com\n"
            f"  requestPath: /your-path-prefix\n"
            f"  EOF",
            file=sys.stderr,
        )
        sys.exit(1)

    config = {}
    with open(config_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line.startswith("#") or ":" not in line:
                continue
            key, _, value = line.partition(":")
            config[key.strip()] = _unquote(value.strip())

    # requestPath 允许为空（requestPath: "" 表示无路径前缀，域名后直接拼 route）
    missing = [k for k in CONFIG_REQUIRED_KEYS if k not in config or (k != "requestPath" and not config[k])]
    if missing:
        print(
            f"Error: {CONFIG_FILE} 缺少必填字段：{', '.join(missing)}\n"
            f"请补充后重试。",
            file=sys.stderr,
        )
        sys.exit(1)

    return config


def validate_data(data: dict) -> list:
    """校验 api_data.json 必填字段，返回错误列表（为空表示通过）。"""
    errors = []
    for key in ("title", "route", "http_method"):
        if not str(data.get(key, "")).strip():
            errors.append(f"缺少必填字段 {key}，请在 api_data.json 中补充")
    for key in ("request_params", "response_params"):
        if not isinstance(data.get(key), list):
            errors.append(f"字段 {key} 必须是数组")
    for key in ("request_example", "response_example"):
        if not str(data.get(key, "")).strip():
            errors.append(f"缺少必填字段 {key}，请在 api_data.json 中补充")
    return errors


def wrap_response(data: dict) -> dict:
    """
    将响应参数和响应示例包装为固定默认结构：
      code (int) + message (String) + taskId (String) + time (String) + data (Object)
    接口的实际返回字段放在 data 的 children 中。
    """
    data = dict(data)

    # 包装返回参数字段
    wrapper = [dict(item) for item in RESPONSE_WRAPPER]
    wrapper[-1]["children"] = data.get("response_params", [])
    data["response_params"] = wrapper

    # 包装返回示例
    original_example = data.get("response_example", "")
    try:
        original_data = json.loads(original_example) if original_example else {}
    except (json.JSONDecodeError, TypeError):
        original_data = {}

    wrapped_example = dict(DEFAULT_RESPONSE_EXAMPLE)
    wrapped_example["data"] = original_data
    data["response_example"] = json.dumps(wrapped_example, ensure_ascii=False, indent=2)

    return data


def collect_tasks(cwd: Path, all_mode: bool):
    """
    收集渲染任务。返回 [(data_file, out_file), ...]。
    批量模式扫描 api_data_*.json；单文件模式只处理 api_data.json。
    """
    single = cwd / "api_data.json"
    tasks = []
    if single.exists():
        tasks.append((single, cwd / "page_body.xml"))
    if all_mode:
        for f in sorted(cwd.glob("api_data_*.json")):
            method = f.stem[len("api_data_"):]
            tasks.append((f, cwd / f"page_body_{method}.xml"))
    if not tasks:
        print(f"Error: 未找到 api_data.json（或 api_data_*.json）in {cwd}", file=sys.stderr)
        sys.exit(1)
    return tasks


def render_one(data_file: Path, out_file: Path, env, template, cwd: Path) -> Optional[str]:
    """渲染单个任务，返回错误信息；成功返回 None。"""
    with open(data_file, "r", encoding="utf-8") as f:
        data = json.load(f)

    errors = validate_data(data)
    if errors:
        return "; ".join(errors)

    config = load_config(cwd)
    data["domain"] = config["domain"]
    data["pre_domain"] = config["preDomain"]
    data["internal_domain"] = config["internalDomain"]
    data["request_path"] = config["requestPath"]

    # 将返回参数和示例包装为固定默认响应结构
    data = wrap_response(data)

    data["req_depth"] = compute_depth(data.get("request_params", []))
    data["resp_depth"] = compute_depth(data.get("response_params", []))

    output = template.render(**data)
    with open(out_file, "w", encoding="utf-8", newline="\n") as f:
        f.write(output)
    print(f"Rendered: {out_file.name}")
    return None


def main():
    parser = argparse.ArgumentParser(description="渲染 api_data.json 为 Confluence Storage Format")
    parser.add_argument("--all", action="store_true", help="批量渲染所有 api_data_*.json -> page_body_*.xml")
    args_all = parser.parse_args().all

    skill_dir = Path(__file__).parent.parent.resolve()  # scripts/ 的上一级即 skill 根目录
    assets_dir = skill_dir / "assets"
    cwd = Path.cwd()

    env = Environment(
        loader=FileSystemLoader(str(assets_dir)),
        autoescape=True,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    template = env.get_template("api-doc-template.xml.j2")

    failed = []
    for data_file, out_file in collect_tasks(cwd, args_all):
        err = render_one(data_file, out_file, env, template, cwd)
        if err:
            failed.append((data_file.name, err))
            print(f"[FAIL] {data_file.name}: {err}", file=sys.stderr)

    if failed:
        print("\n以下文件校验/渲染失败，请修正 api_data.json 后重试：", file=sys.stderr)
        for name, err in failed:
            print(f"  - {name}: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()