#!/usr/bin/env python3
"""
publish.py — 将 page_body.xml 发布到 Confluence，按目录规则自动定位落点。

目录规则（根目录缺省用统一配置 gen_api_doc.default_parent_page_id，--parent-id 可覆盖）：
  0. 根目录 = --parent-id 指定的父页面，未指定时用统一配置默认父页面
  1. 域名定包：按 .ai/gen-wiki-doc.yaml 的 domain 建一级包，包名 = 域名去掉 .zpidc.com（如 a-jobhunt-hero）
  2. 路径定子包：请求路径（requestPath+route+方法名）剥掉首段网关前缀后，除最后一段外每段建一层子包
  3. 子包命名：<一级包名按 - 切分的最后一段>-<模块段名>（如 hero-resume、hero-cli）
  4. 文档入最深子包，标题用接口名；已存在则更新，存在多份则列出链接提醒开发修改
  5. wiki 标题空间内唯一：同名子包直接复用（全局搜索合并）

用法（在 Java 工程根目录下执行）：
    uv run --with requests python3 <skill_dir>/scripts/publish.py                            # 单页面，根目录用统一配置默认父页面
    uv run --with requests python3 <skill_dir>/scripts/publish.py --parent-id 123          # 单页面，在指定根下自动落位
    uv run --with requests python3 <skill_dir>/scripts/publish.py --parent-id 123 --all    # 批量发布
    uv run --with requests python3 <skill_dir>/scripts/publish.py --parent-id 123 --dry-run # 只输出落点计划，不写 wiki
"""

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

# Windows 控制台/重定向输出统一用 UTF-8，避免中文乱码或 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

try:
    import requests
except ImportError:
    print("Error: requests is required. Run: uv run --with requests python3 publish.py ...", file=sys.stderr)
    sys.exit(1)

WIKI_BASE = cfg("urls.wiki")
CREDENTIAL_FILE = Path(cfg("credential_files.wiki")).expanduser()
CONFIG_FILE = ".ai/gen-wiki-doc.yaml"
CONFIG_REQUIRED_KEYS = ["domain", "preDomain", "internalDomain", "requestPath"]


def load_credential():
    if not CREDENTIAL_FILE.exists():
        print(
            f"Error: 凭证文件 {CREDENTIAL_FILE} 不存在，请创建并写入 username:password\n"
            f"  echo 'your_username:your_password' > {CREDENTIAL_FILE}",
            file=sys.stderr,
        )
        sys.exit(1)
    cred = CREDENTIAL_FILE.read_text(encoding="utf-8").strip()
    if ":" not in cred:
        print(f"Error: {CREDENTIAL_FILE} 格式错误，应为 username:password", file=sys.stderr)
        sys.exit(1)
    username, password = cred.split(":", 1)
    return username, password


def get_space_key(session, parent_id):
    url = f"{WIKI_BASE}/rest/api/content/{parent_id}?expand=space"
    resp = session.get(url)
    if resp.status_code == 401:
        print("Error: 认证失败（401），请检查 ~/.zhaopin/credential 是否正确", file=sys.stderr)
        sys.exit(1)
    if resp.status_code != 200:
        print(f"Error: 获取父页面信息失败，HTTP {resp.status_code}: {resp.text[:200]}", file=sys.stderr)
        sys.exit(1)
    data = resp.json()
    return data["space"]["key"]


def list_child_pages(session, parent_id, cache=None):
    """分页获取父页面下全部子页面，返回 {title: page_id}；cache 按父页面 id 缓存整轮结果。"""
    key = str(parent_id)
    if cache is not None and key in cache:
        return cache[key]
    titles = {}
    start = 0
    limit = 500
    while True:
        url = f"{WIKI_BASE}/rest/api/content/{parent_id}/child/page?limit={limit}&start={start}"
        resp = session.get(url)
        if resp.status_code != 200:
            print(f"Error: 获取子页面列表失败，HTTP {resp.status_code}: {resp.text[:200]}", file=sys.stderr)
            sys.exit(1)
        data = resp.json()
        for r in data.get("results", []):
            titles[r["title"]] = r["id"]
        size = data.get("size", 0)
        start += size
        if size == 0 or start >= data.get("totalSize", start):
            break
    if cache is not None:
        cache[key] = titles
    return titles


def _unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
    return value


def load_config(cwd: Path) -> dict:
    """读取 .ai/gen-wiki-doc.yaml（与 render.py 相同的简单解析）。"""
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
    missing = [k for k in CONFIG_REQUIRED_KEYS if k not in config or (k != "requestPath" and not config[k])]
    if missing:
        print(f"Error: {CONFIG_FILE} 缺少必填字段：{', '.join(missing)}\n请补充后重试。", file=sys.stderr)
        sys.exit(1)
    return config


def search_title_global(session, title):
    """全局精确标题搜索（标题空间级唯一），返回 page_id 列表。"""
    import urllib.parse
    cql = urllib.parse.quote('title="%s"' % title.replace('"', '\\"'))
    url = f"{WIKI_BASE}/rest/api/content/search?cql={cql}&limit=10"
    resp = session.get(url)
    if resp.status_code != 200:
        print(f"Error: 标题搜索失败，HTTP {resp.status_code}: {resp.text[:200]}", file=sys.stderr)
        sys.exit(1)
    ids = []
    for c in resp.json().get("results", []):
        if c.get("title") == title:
            ids.append(c["id"])
    return ids


def create_page(session, space_key, parent_id, title, body):
    """在指定父页面下创建页面，返回 page_id；失败返回 None 与错误信息。"""
    url = f"{WIKI_BASE}/rest/api/content"
    payload = {
        "type": "page",
        "title": title,
        "space": {"key": space_key},
        "ancestors": [{"id": int(parent_id)}],
        "body": {"storage": {"value": body, "representation": "storage"}},
    }
    resp = session.post(url, json=payload)
    if resp.status_code == 401:
        print("Error: 认证失败（401），请检查 ~/.zhaopin/credential 是否正确", file=sys.stderr)
        sys.exit(1)
    if resp.status_code not in (200, 201):
        return None, f"HTTP {resp.status_code}: {resp.text[:300]}"
    return resp.json().get("id"), None


def update_page(session, space_key, existing_id, title, body):
    """更新已有页面（保留当前父级，版本号 +1）。返回 page_id 或 (None, err)。"""
    get_url = f"{WIKI_BASE}/rest/api/content/{existing_id}?expand=version,ancestors"
    get_resp = session.get(get_url)
    if get_resp.status_code != 200:
        return None, f"获取页面版本失败，HTTP {get_resp.status_code}: {get_resp.text[:200]}"
    info = get_resp.json()
    version = info["version"]["number"] + 1
    payload = {
        "id": existing_id,
        "type": "page",
        "title": title,
        "space": {"key": space_key},
        "version": {"number": version},
        "body": {"storage": {"value": body, "representation": "storage"}},
    }
    # 本 wiki 的 PUT 只认 ancestors 首元素作直接父级：回传整条祖先链会把页面提到空间首页（根目录）
    chain = info.get("ancestors") or []
    if chain:
        payload["ancestors"] = [{"id": chain[-1]["id"]}]
    resp = session.put(f"{WIKI_BASE}/rest/api/content/{existing_id}", json=payload)
    if resp.status_code == 401:
        print("Error: 认证失败（401），请检查 ~/.zhaopin/credential 是否正确", file=sys.stderr)
        sys.exit(1)
    if resp.status_code not in (200, 201):
        return None, f"HTTP {resp.status_code}: {resp.text[:300]}"
    return resp.json().get("id"), None


def ensure_package(session, space_key, parent_id, title, dry_run, cache=None):
    """按标题找子页 → 全局搜索复用（标题空间唯一）→ 创建。返回 (page_id, 方式)。"""
    children = list_child_pages(session, parent_id, cache)
    if title in children:
        return children[title], "复用子页"
    global_ids = search_title_global(session, title)
    if global_ids:
        return global_ids[0], "复用(空间唯一)"
    if dry_run:
        return None, f"将新建「{title}」"
    new_id, err = create_page(session, space_key, parent_id, title, "")
    if new_id is None:
        print(f"Error: 创建子包「{title}」失败：{err}", file=sys.stderr)
        sys.exit(1)
    if cache is not None:
        cache.setdefault(str(parent_id), {})[title] = new_id
    return new_id, "新建"


def compute_placement(data, config):
    """按规则计算落点：返回 (tree_name, chain 列表)。"""
    domain = config["domain"]
    host = urlparse(domain).hostname or ""
    tree_name = host
    for suffix in (".zpidc.com", ".zhaopin.com"):
        if tree_name.endswith(suffix):
            tree_name = tree_name[: -len(suffix)]
            break
    gateway = ""
    for seg in urlparse(domain).path.split("/"):
        if seg:
            gateway = seg
            break
    request_path = (config.get("requestPath") or "").strip()
    if not gateway:
        # 域名 URL 未带路径时，requestPath 首段即网关段（如 /jobhunthero）
        gateway = next((s for s in request_path.split("/") if s), "")
    route = (data.get("route") or "").strip()
    method = (data.get("method_name") or "").strip()
    segs = [s for s in (request_path + route + "/" + method).split("/") if s]
    if gateway and segs and segs[0] == gateway:
        segs = segs[1:]
    chain = segs[:-1]
    return tree_name, chain


def cleanup(files):
    for f in files:
        p = Path(f)
        if p.exists():
            p.unlink()


def load_data(data_file: Path) -> dict:
    if not data_file.exists():
        print(f"Error: {data_file.name} not found in {Path.cwd()}，无法获取页面数据", file=sys.stderr)
        sys.exit(1)
    data = json.loads(data_file.read_text(encoding="utf-8"))
    title = (data.get("title") or "").strip()
    if not title:
        print(f"Error: {data_file.name} 缺少 title 字段，无法发布", file=sys.stderr)
        sys.exit(1)
    return data


def collect_tasks(all_mode: bool):
    """
    收集发布任务。返回 [(data_file, body_file), ...]。
    批量模式扫描 api_data_*.json + page_body_*.xml 对；单文件模式只处理 api_data.json。
    """
    cwd = Path.cwd()
    single_data = cwd / "api_data.json"
    tasks = []
    if single_data.exists():
        tasks.append((single_data, cwd / "page_body.xml"))
    if all_mode:
        for f in sorted(cwd.glob("api_data_*.json")):
            method = f.stem[len("api_data_"):]
            tasks.append((f, cwd / f"page_body_{method}.xml"))
    if not tasks:
        print(f"Error: 未找到 api_data.json（或 api_data_*.json）in {cwd}", file=sys.stderr)
        sys.exit(1)
    return tasks


def main():
    parser = argparse.ArgumentParser(description="发布接口文档到 Confluence wiki（按目录规则自动落位）")
    parser.add_argument("--parent-id", default=cfg("gen_api_doc.default_parent_page_id"),
                        help="父页面 ID 或 wiki URL（缺省用统一配置 gen_api_doc.default_parent_page_id；配置为空时必填，须先经用户确认）")
    parser.add_argument("--all", action="store_true", help="批量发布所有 api_data_*.json + page_body_*.xml 对")
    parser.add_argument("--update", action="store_true", help="兼容保留：已存在页面默认即更新")
    parser.add_argument("--dry-run", action="store_true", help="只输出落点计划，不写 wiki")
    args = parser.parse_args()

    parent_id = args.parent_id
    if "pageId=" in parent_id:
        import re
        m = re.search(r'pageId=(\d+)', parent_id)
        if m:
            parent_id = m.group(1)

    if not str(parent_id or "").strip():
        print("Error: 父页面未指定，且统一配置 gen_api_doc.default_parent_page_id 为空。\n"
              "请先向用户询问目标父页面 ID 或 wiki URL 并获得确认，再用 --parent-id 传入执行。",
              file=sys.stderr)
        sys.exit(1)

    username, password = load_credential()
    session = requests.Session()
    session.auth = (username, password)
    session.headers.update({"Content-Type": "application/json"})

    space_key = get_space_key(session, parent_id)
    config = load_config(Path.cwd())
    tasks = collect_tasks(args.all)

    results, failed, multi = [], [], []
    tree_cache = {}
    children_cache = {}

    for data_file, body_file in tasks:
        data = load_data(data_file)
        title = data["title"]
        tree_name, chain = compute_placement(data, config)
        tree_last = tree_name.split("-")[-1]
        sub_titles = [f"{tree_last}-{seg}" for seg in chain]
        plan = f"{tree_name}/{'/'.join(sub_titles)}" if sub_titles else f"{tree_name}(根)"

        if args.dry_run:
            print(f"[PLAN] {title} -> {plan}")
            continue

        # 1) 一级包
        if tree_name not in tree_cache:
            node_id, how = ensure_package(session, space_key, parent_id, tree_name,
                                          args.dry_run, children_cache)
            tree_cache[tree_name] = node_id
            print(f"[PKG] {tree_name} ({how}) -> pageId={node_id}")
        node_id = tree_cache[tree_name]
        # 2) 子包逐层
        for sub_title in sub_titles:
            node_id, how = ensure_package(session, space_key, node_id, sub_title,
                                          args.dry_run, children_cache)
            print(f"[PKG] {sub_title} ({how}) -> pageId={node_id}")

        # 3) 文档页
        body = body_file.read_text(encoding="utf-8") if body_file.exists() else None
        if body is None:
            failed.append((data_file.name, f"{body_file.name} 不存在，请先运行 render.py"))
            continue
        children = list_child_pages(session, node_id, children_cache)
        existing_id = children.get(title)
        if existing_id is None:
            existing_ids = search_title_global(session, title)
            if len(existing_ids) == 1:
                existing_id = existing_ids[0]
            elif len(existing_ids) > 1:
                links = "、".join(f"{WIKI_BASE}/pages/viewpage.action?pageId={i}" for i in existing_ids)
                multi.append((title, links))
                print(f"[MULTI] {title} 存在 {len(existing_ids)} 份同名文档，请开发修改重复文档：{links}")
                continue
        if existing_id is not None:
            new_id, err = update_page(session, space_key, existing_id, title, body)
            if new_id is None:
                failed.append((data_file.name, err))
                continue
            print(f"[UPDATED] {title} -> {WIKI_BASE}/pages/viewpage.action?pageId={new_id}")
        else:
            new_id, err = create_page(session, space_key, node_id, title, body)
            if new_id is None:
                failed.append((data_file.name, err))
                continue
            children_cache.setdefault(str(node_id), {})[title] = new_id
            print(f"[OK] {title} -> {WIKI_BASE}/pages/viewpage.action?pageId={new_id}")
        results.append((title, f"{WIKI_BASE}/pages/viewpage.action?pageId={new_id}"))

        if args.all:
            cleanup([str(data_file), str(body_file)])
        else:
            cleanup(["api_data.json", "page_body.xml"])

    if args.dry_run:
        print("\nDRY-RUN：未写入 wiki。去掉 --dry-run 即正式发布。")
        return

    if multi:
        print("\n===== 同名多份（请开发修改重复文档） =====", file=sys.stderr)
        for title, links in multi:
            print(f"  {title}: {links}", file=sys.stderr)

    if failed:
        print("\n===== 失败列表 =====", file=sys.stderr)
        for name, err in failed:
            print(f"  {name}: {err}", file=sys.stderr)
        sys.exit(1)

    print("\n===== 发布汇总 =====")
    for title, url in results:
        print(f"{title} | {url}")


if __name__ == "__main__":
    main()
