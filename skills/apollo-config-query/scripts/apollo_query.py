#!/usr/bin/env python3
"""
apollo_query.py — 查询 Apollo Portal OpenAPI，获取指定应用下全部 namespace 及其配置项。

只读操作：仅调用 GET 接口，不修改任何配置。

Apollo Portal OpenAPI 端点：
  - 列出 namespaces: GET /openapi/v1/envs/{env}/apps/{appId}/clusters/{clusterName}/namespaces
  - 获取 namespace 配置项: GET /openapi/v1/envs/{env}/apps/{appId}/clusters/{clusterName}/namespaces/{namespaceName}/items

认证方式（按优先级）：
  1. 环境变量 APOLLO_TOKEN
  2. 文件 ~/.zhaopin/apollo_portal_token（仅存 token 原文）
  3. 无 token 时不带 Authorization 头直连（部分部署允许）

注意：Apollo Portal 的 Web UI 使用 SSO Cookie 认证，OpenAPI 使用独立的 Token 认证，两者不互通。
本脚本使用 OpenAPI 端点，需要 Token；如果只有浏览器登录态，请使用 browser-use MCP 方式。

用法：
    python3 apollo_query.py --app-id java-a-jobhunt-hero --env PRO
    python3 apollo_query.py --app-id java-a-jobhunt-hero --env PRO --cluster default
    python3 apollo_query.py --app-id java-a-jobhunt-hero --env PRO --format json
    python3 apollo_query.py --app-id java-a-jobhunt-hero --env PRO --namespace application
    python3 apollo_query.py --app-id java-a-jobhunt-hero --env PRO --host https://apollo.dev.zhaopin.com
    python3 apollo_query.py --app-id java-a-jobhunt-hero --env PRO --output result.json
"""

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

#: 默认集群
DEFAULT_CLUSTER = "default"
#: 环境变量名：显式指定 token
ENV_TOKEN = "APOLLO_TOKEN"
#: 分页大小
PAGE_SIZE = 200


# ─────────────────────────────────────────────
# HTTP 与认证
# ─────────────────────────────────────────────

def load_token(token_path: Path) -> Optional[str]:
    """按优先级获取 token：环境变量 > 文件 > None。"""
    import os
    env_token = os.environ.get(ENV_TOKEN, "").strip()
    if env_token:
        return env_token
    if token_path.is_file():
        return token_path.read_text(encoding="utf-8").strip() or None
    return None


def sign_headers(secret: str, timestamp_ms: Optional[str] = None) -> Dict[str, str]:
    """Apollo 访问密钥签名：signature = md5(timestamp + "\\n" + secret)。

    部分 Apollo 部署使用 AccessKey/SecretKey 签名认证而非简单 token。
    """
    ts = timestamp_ms or str(int(time.time() * 1000))
    signature = hashlib.md5(f"{ts}\n{secret}".encode("utf-8")).hexdigest()
    return {"Timestamp": ts, "Authorization": signature}


def build_auth_headers(token: Optional[str]) -> Dict[str, str]:
    """构造认证头。token 存在时用 Authorization；不存在时返回空 dict。"""
    if not token:
        return {}
    return {"Authorization": token}


def http_get(url: str, headers: Dict[str, str],
             timeout: int = 15) -> Tuple[int, str]:
    """只读 GET；HTTP 错误码连同响应体一并返回。"""
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        return e.code, body
    except Exception as e:
        return 0, str(e)


def authenticated_get(url: str, token: Optional[str],
                      timeout: int = 15) -> Tuple[int, str]:
    """带认证重试的 GET：先尝试 token 认证，401 时尝试签名模式。"""
    headers = build_auth_headers(token)
    status, body = http_get(url, headers, timeout)
    if status == 401 and token:
        # 尝试签名模式（AccessKey:SecretKey 格式）
        if ":" in token:
            _, secret = token.split(":", 1)
            headers = sign_headers(secret.strip())
            status, body = http_get(url, headers, timeout)
    return status, body


# ─────────────────────────────────────────────
# API 调用
# ─────────────────────────────────────────────

def fetch_json(url: str, token: Optional[str],
               timeout: int = 15) -> Tuple[Optional[Any], Optional[str]]:
    """请求 URL 并解析 JSON；失败时返回 (None, 错误信息)。"""
    status, body = authenticated_get(url, token, timeout)
    if status != 200:
        return None, f"HTTP {status}: {body[:500]}"
    try:
        return json.loads(body), None
    except (ValueError, KeyError) as e:
        return None, f"JSON 解析失败: {e}"


def list_namespaces(host: str, app_id: str, env: str, cluster: str,
                    token: Optional[str],
                    timeout: int = 15) -> Tuple[List[Dict], Optional[str]]:
    """列出指定 app/env/cluster 下的所有 namespace。

    返回 (namespace 列表, 错误信息)。
    """
    url = (f"{host}/apps/{app_id}/envs/{env}"
           f"/clusters/{cluster}/namespaces")
    data, err = fetch_json(url, token, timeout)
    if err:
        return [], err
    if not isinstance(data, list):
        return [], f"响应格式异常：期望列表，实际 {type(data).__name__}"
    return data, None


def fetch_namespace_items(host: str, app_id: str, env: str, cluster: str,
                          namespace: str, token: Optional[str],
                          timeout: int = 15) -> Tuple[List[Dict], Optional[str]]:
    """获取指定 namespace 的全部配置项。

    返回 (items 列表, 错误信息)。
    """
    url = (f"{host}/apps/{app_id}/envs/{env}"
           f"/clusters/{cluster}/namespaces/{namespace}/items")
    data, err = fetch_json(url, token, timeout)
    if err:
        return [], err
    if isinstance(data, dict):
        # 响应可能是 {"items": [...]} 或直接是 items 列表
        items = data.get("items", [])
        if isinstance(items, list):
            return items, None
        return [], f"items 字段格式异常：{type(items).__name__}"
    if isinstance(data, list):
        return data, None
    return [], f"响应格式异常：{type(data).__name__}"


# ─────────────────────────────────────────────
# 数据整理
# ─────────────────────────────────────────────

def extract_namespace_info(ns_data: Dict) -> Dict[str, Any]:
    """从 namespace 原始数据中提取关键信息。"""
    return {
        "name": ns_data.get("namespace", {}).get("namespaceName",
                                                  ns_data.get("namespaceName", "")),
        "is_public": ns_data.get("isPublic", False),
        "format": ns_data.get("format", "properties"),
        "comment": ns_data.get("comment", ""),
        "data_change_created_by": ns_data.get("dataChangeCreatedBy", ""),
        "data_change_last_modified_by": ns_data.get("dataChangeLastModifiedBy", ""),
    }


def extract_item_info(item: Dict) -> Dict[str, str]:
    """从 item 原始数据中提取配置项信息。"""
    return {
        "key": item.get("key", ""),
        "value": item.get("value", ""),
        "comment": item.get("comment", ""),
    }


# ─────────────────────────────────────────────
# 输出格式化
# ─────────────────────────────────────────────

def render_text(result: Dict[str, Any]) -> str:
    """渲染为人类可读的文本格式。"""
    lines: List[str] = []
    app_id = result["app_id"]
    env = result["env"]
    cluster = result["cluster"]
    host = result["host"]

    lines.append(f"{'=' * 60}")
    lines.append(f"Apollo 配置查询结果")
    lines.append(f"{'=' * 60}")
    lines.append(f"Portal:  {host}")
    lines.append(f"App ID:  {app_id}")
    lines.append(f"环境:    {env}")
    lines.append(f"集群:    {cluster}")
    lines.append(f"命名空间: {result['total_namespaces']} 个")
    lines.append(f"配置项:  {result['total_items']} 个")
    lines.append(f"{'=' * 60}")

    for ns in result["namespaces"]:
        ns_name = ns["name"]
        items = ns.get("items", [])
        item_count = len(items)
        error = ns.get("error")

        lines.append("")
        lines.append(f"┌─ Namespace: {ns_name} ({ns.get('format', 'properties')})"
                     f"  [{item_count} 项]")
        if ns.get("is_public"):
            lines.append(f"│  [公共 namespace]")
        if ns.get("comment"):
            lines.append(f"│  备注: {ns['comment']}")
        if error:
            lines.append(f"│  ⚠ 获取失败: {error}")
            lines.append(f"└{'─' * 58}")
            continue

        if not items:
            lines.append(f"│  (无配置项)")
            lines.append(f"└{'─' * 58}")
            continue

        # 计算 key 列宽（最大 40 字符）
        max_key_len = min(max((len(it["key"]) for it in items), default=10), 40)

        for idx, item in enumerate(items):
            key = item["key"]
            value = item["value"]
            comment = item.get("comment", "")

            # 值过长时截断显示
            display_value = value
            if len(display_value) > 120:
                display_value = display_value[:117] + "..."

            prefix = "│" if idx < len(items) - 1 else "└"
            line = f"{prefix}  {key:<{max_key_len}}  =  {display_value}"
            if comment:
                line += f"  # {comment}"
            lines.append(line)

    return "\n".join(lines)


def render_json(result: Dict[str, Any], indent: int = 2) -> str:
    """渲染为 JSON 格式。"""
    return json.dumps(result, ensure_ascii=False, indent=indent)


# ─────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────

def query_all(host: str, app_id: str, env: str, cluster: str,
              token: Optional[str],
              namespace_filter: Optional[str],
              timeout: int = 15) -> Dict[str, Any]:
    """执行完整查询：列出 namespaces → 逐个获取 items → 汇总结果。"""
    # 1. 列出所有 namespaces
    ns_list, err = list_namespaces(host, app_id, env, cluster, token, timeout)
    if err:
        return {"error": f"列出 namespaces 失败: {err}",
                "host": host, "app_id": app_id,
                "env": env, "cluster": cluster,
                "namespaces": [], "total_namespaces": 0, "total_items": 0}

    if not ns_list:
        return {"error": None,
                "host": host, "app_id": app_id,
                "env": env, "cluster": cluster,
                "namespaces": [], "total_namespaces": 0, "total_items": 0}

    # 2. 逐个获取配置项
    namespaces: List[Dict[str, Any]] = []
    total_items = 0

    for ns_data in ns_list:
        ns_info = extract_namespace_info(ns_data)
        ns_name = ns_info["name"]

        # 按名称过滤
        if namespace_filter and ns_name != namespace_filter:
            continue

        items_raw, items_err = fetch_namespace_items(
            host, app_id, env, cluster, ns_name, token, timeout)

        if items_err:
            ns_info["items"] = []
            ns_info["error"] = items_err
        else:
            ns_info["items"] = [extract_item_info(it) for it in items_raw]
            ns_info["error"] = None
            total_items += len(ns_info["items"])

        namespaces.append(ns_info)

    return {
        "error": None,
        "host": host,
        "app_id": app_id,
        "env": env,
        "cluster": cluster,
        "namespaces": namespaces,
        "total_namespaces": len(namespaces),
        "total_items": total_items,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="查询 Apollo 指定应用下所有 namespace 的配置信息（只读）")
    parser.add_argument("--app-id", required=True,
                        help="Apollo 应用 ID，如 java-a-jobhunt-hero")
    parser.add_argument("--env", required=True,
                        help="环境：PRO / PRE / FAT / UAT / TOOLS 等")
    parser.add_argument("--cluster", default=DEFAULT_CLUSTER,
                        help=f"集群名（默认 {DEFAULT_CLUSTER}）")
    parser.add_argument("--host", default=None,
                        help="Apollo Portal 地址（默认读统一配置 urls.apollo_dev）")
    parser.add_argument("--namespace",
                        help="只查询指定 namespace（默认查询全部）")
    parser.add_argument("--token-path", default=None,
                        help="token 文件路径（默认读统一配置 credential_files.apollo_portal_token）")
    parser.add_argument("--format", choices=["text", "json"], default="text",
                        help="输出格式（默认 text 人类可读）")
    parser.add_argument("--indent", type=int, default=2,
                        help="JSON 输出缩进（默认 2）")
    parser.add_argument("--output", default=None,
                        help="输出到文件（默认输出到 stdout）")
    parser.add_argument("--timeout", type=int, default=15,
                        help="HTTP 请求超时秒数（默认 15）")
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if not args.app_id.strip():
        print("Error: --app-id 不能为空", file=sys.stderr)
        return 2
    if not args.env.strip():
        print("Error: --env 不能为空", file=sys.stderr)
        return 2

    token_path = (Path(args.token_path).expanduser() if args.token_path
                  else Path(cfg("credential_files.apollo_portal_token")).expanduser())
    token = load_token(token_path)

    host = (args.host or cfg("urls.apollo_dev")).rstrip("/")

    result = query_all(
        host=host,
        app_id=args.app_id.strip(),
        env=args.env.strip().upper(),
        cluster=args.cluster.strip(),
        token=token,
        namespace_filter=args.namespace,
        timeout=args.timeout,
    )

    # 格式化输出
    if args.format == "json":
        output = render_json(result, args.indent)
    else:
        if result.get("error"):
            print(f"Error: {result['error']}", file=sys.stderr)
        output = render_text(result)

    # 写入目标
    if args.output:
        Path(args.output).write_text(output + "\n", encoding="utf-8")
        print(f"结果已写入 {args.output}", file=sys.stderr)
    else:
        print(output)

    # 退出码
    if result.get("error") and result["total_namespaces"] == 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
