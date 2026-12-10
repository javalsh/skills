#!/usr/bin/env python3
"""需求接口文档索引页生成器（wiki 地址、空间、默认目录均读统一配置 ~/.zhaopin/team-config.yaml）。

用法：
  python3 req_link_page.py --requirement "需求名" --items "接口名1
接口名2|说明
接口名3|说明|https://wiki.zhaopin.com/pages/viewpage.action?pageId=123" [--dry-run]

  --items-file FILE   从文件读取与 --items 相同的行格式
  --search 关键词     只列出标题匹配的候选页面，不写任何内容
"""
import argparse
import base64
import html
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

BASE = cfg("urls.wiki") + "/rest/api"
WIKI_LINK = cfg("urls.wiki") + "/pages/viewpage.action?pageId={}"
CRED_FILE = os.path.expanduser(cfg("credential_files.wiki"))
SPACE_KEY = cfg("wiki_req_interface_link.space_key")


def _utf8_console():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def load_cred():
    if not os.path.exists(CRED_FILE):
        sys.exit(f"错误：未找到凭据文件 {CRED_FILE}（路径来自统一配置 credential_files.wiki）")
    with open(CRED_FILE, encoding="utf-8") as f:
        return f.read().strip()


def curl(method, path, body=None, tries=2):
    """纯标准库 HTTP（Windows 无 curl 也能跑）。"""
    cred = load_cred()
    token = base64.b64encode(cred.encode("utf-8")).decode("ascii")
    headers = {"Content-Type": "application/json", "Authorization": "Basic " + token}
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    last = {"_error": "retry_exhausted"}
    for i in range(tries):
        req = urllib.request.Request(BASE + path, data=payload, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=40) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", errors="replace")
            try:
                j = json.loads(raw)
            except Exception:
                j = {"statusCode": e.code, "_raw": raw[:200]}
            if e.code >= 500 and i < tries - 1:
                time.sleep(1)
                continue
            return j
        except Exception as e:
            last = {"_error": str(e)}
            if i < tries - 1:
                time.sleep(1)
                continue
            return last
        try:
            j = json.loads(raw)
        except Exception:
            j = {"_raw": raw[:200]}
        if isinstance(j, dict) and j.get("statusCode", 0) >= 500 and i < tries - 1:
            time.sleep(1)
            continue
        return j
    return last


def children_of(pid):
    out = {}
    start = 0
    while True:
        j = curl("GET", f"/content/{pid}/child/page?limit=200&start={start}")
        if not isinstance(j, dict) or not j.get("results"):
            break
        for c in j["results"]:
            out[c.get("title")] = c.get("id")
        if len(j["results"]) < 200:
            break
        start += 200
    return out


def search_title(title, ancestor=None, space_limited=True):
    parts = []
    if space_limited:
        parts.append(f"space={SPACE_KEY}")
    parts.append('title="%s"' % title.replace('"', '\\"'))
    if ancestor:
        parts.append(f"ancestor={ancestor}")
    cql = " AND ".join(parts)
    j = curl("GET", "/content/search?cql=" + urllib.parse.quote(cql) + "&limit=10")
    results = j.get("results") if isinstance(j, dict) else []
    for c in results:
        if c.get("title") == title:
            return str(c["id"])
    return None


def search_title_global(title):
    """全局（跨空间）精确标题搜索；多处命中时返回所有 id。"""
    cql = 'title="%s"' % title.replace('"', '\\"')
    j = curl("GET", "/content/search?cql=" + urllib.parse.quote(cql) + "&limit=10")
    results = j.get("results") if isinstance(j, dict) else []
    ids = [str(c["id"]) for c in results if c.get("title") == title]
    return ids


def find_in_subtree(pid, title, budget):
    """child API 有界兜底：索引滞后时按标题逐层找，超过预算即放弃。"""
    visited = 0
    stack = [pid]
    while stack:
        node = stack.pop()
        visited += 1
        if visited > budget:
            return None
        kids = children_of(node)
        if title in kids:
            return kids[title]
        stack.extend(kids.values())
    return None


def page_exists(pid):
    j = curl("GET", f"/content/{pid}")
    return isinstance(j, dict) and j.get("id")


def get_info(pid):
    return curl("GET", f"/content/{pid}?expand=ancestors,version")


INDEX_PKG_ID = [None]
PARENT_ID = [None]


def target_parent(root, pkg_title, custom_parent):
    """返回 (父页面id, 是否默认包模式)。"""
    if custom_parent:
        return custom_parent, False
    if PARENT_ID[0] is None:
        pkg = index_pkg_id(root, pkg_title)
        PARENT_ID[0] = pkg or ""
    return PARENT_ID[0], True


def index_pkg_id(root, pkg_title):
    if INDEX_PKG_ID[0] is None:
        INDEX_PKG_ID[0] = children_of(root).get(pkg_title) or ""
    return INDEX_PKG_ID[0]


def under_parent(pid, parent):
    if not parent:
        return False
    info = get_info(pid)
    if not isinstance(info, dict) or not info.get("ancestors"):
        return False
    return any(str(a["id"]) == str(parent) for a in info["ancestors"])


def resolve_item(name, link, deep_fallback, budget, exclude_parent, verify_links=False, search_root=""):
    if link:
        pid = link.rstrip("/").split("pageId=")[-1] if "pageId=" in link else None
        if pid and (not verify_links or page_exists(pid)):
            return pid, "直接链接"
        return None, "链接无效"
    pid = search_title(name, ancestor=search_root) if search_root else None
    if pid and not under_parent(pid, exclude_parent):
        return pid, "标题搜索(指定目录树)"
    ids = [i for i in search_title_global(name) if not under_parent(i, exclude_parent)]
    if len(ids) == 1:
        return ids[0], "标题搜索(全 wiki)"
    if len(ids) > 1:
        return None, f"多处命中({len(ids)}个)，请用 --items 第三列给链接"
    if deep_fallback and search_root:
        pid = find_in_subtree(search_root, name, budget)
        if pid and not under_parent(pid, exclude_parent):
            return pid, "child API 兜底"
    return None, "未定位"


def ensure_package(root, pkg_title):
    kids = children_of(root)
    if pkg_title in kids:
        return kids[pkg_title], "已有"
    j = curl("POST", "/content",
             {"type": "page", "title": pkg_title, "space": {"key": SPACE_KEY},
              "ancestors": [{"id": root}]})
    if isinstance(j, dict) and j.get("id"):
        return str(j["id"]), "新建"
    return None, str(j)[:120]


def build_table(items_resolved):
    rows = ["<table><tbody>",
            "<tr><th>名称</th><th>wiki</th><th>说明</th></tr>"]
    for name, desc, pid in items_resolved:
        if not pid:
            rows.append(
                f"<tr><td>{html.escape(name)}</td><td>（未定位，待补充）</td>"
                f"<td>{html.escape(desc)}</td></tr>")
            continue
        url = WIKI_LINK.format(pid)
        desc_html = "<br/>".join(html.escape(x) for x in desc.split("\n"))
        rows.append(
            f'<tr><td><a href="{url}">{html.escape(name)}</a></td>'
            f'<td><a href="{url}">{url}</a></td>'
            f"<td>{desc_html}</td></tr>")
    rows.append("</tbody></table>")
    return "\n".join(rows)


def upsert_page(pkg_id, title, body_html):
    pid = search_title(title, ancestor=pkg_id) or find_in_subtree(pkg_id, title, 100)
    if pid:
        info = get_info(pid)
        ver = info.get("version", {}).get("number") if isinstance(info, dict) else None
        if ver is None:
            return None, "更新失败：取不到版本号"
        anc = [a["id"] for a in (info.get("ancestors") or [])]
        j = curl("PUT", f"/content/{pid}",
                 {"version": {"number": ver + 1}, "title": title, "type": "page",
                  "ancestors": [{"id": anc[-1]}],
                  "body": {"storage": {"value": body_html, "representation": "storage"}}})
        ok = isinstance(j, dict) and j.get("id") and not j.get("statusCode")
        return (str(j["id"]), "更新") if ok else (None, str(j)[:120])
    j = curl("POST", "/content",
             {"type": "page", "title": title, "space": {"key": SPACE_KEY},
              "ancestors": [{"id": pkg_id}],
              "body": {"storage": {"value": body_html, "representation": "storage"}}})
    if isinstance(j, dict) and j.get("id"):
        return str(j["id"]), "新建"
    return None, str(j)[:120]


def parse_items(text):
    items = []
    for raw in [ln for ln in (text or "").splitlines() if ln.strip()]:
        parts = raw.rstrip("\n").split("|")
        name = parts[0].strip()
        desc = parts[1].strip() if len(parts) > 1 else ""
        link = parts[2].strip() if len(parts) > 2 else None
        items.append((name, desc, link))
    return items


def main():
    _utf8_console()
    ap = argparse.ArgumentParser(description="需求接口文档索引页生成器")
    ap.add_argument("--requirement", help="需求名称（页面标题）")
    ap.add_argument("--items", help="接口清单：每行 名称 或 名称|说明 或 名称|说明|链接")
    ap.add_argument("--items-file", help="从文件读取接口清单")
    ap.add_argument("--search", help="只搜索标题匹配候选，不写 wiki")
    ap.add_argument("--root", default=cfg("wiki_req_interface_link.default_root"),
                    help="索引页总目录 id（缺省用统一配置 wiki_req_interface_link.default_root；配置为空时必填，须先经用户确认）")
    ap.add_argument("--package", default=cfg("wiki_req_interface_link.package_name"),
                    help="需求索引包名（缺省用统一配置 wiki_req_interface_link.package_name）")
    ap.add_argument("--dry-run", action="store_true", help="只输出计划，不写 wiki")
    ap.add_argument("--deep-fallback", action="store_true",
                    help="标题搜索未命中时用 child API 全树有界兜底（慢，按需开启）")
    ap.add_argument("--fallback-budget", type=int, default=800,
                    help="child API 兜底最多访问的页面数（默认 800）")
    ap.add_argument("--parent-id", default=None,
                    help="自定义父页面 ID 或 wiki URL：汇总页直接建在该目录下（可选，覆盖 --root/默认目录）")
    ap.add_argument("--verify-links", action="store_true",
                    help="校验 --items 中显式传入的链接是否可访问（默认直接信任，省一次请求）")
    args = ap.parse_args()

    custom_parent = args.parent_id
    if custom_parent and "pageId=" in custom_parent:
        custom_parent = custom_parent.rstrip("/").split("pageId=")[-1]

    if args.search:
        j = curl("GET", "/content/search?cql=" + urllib.parse.quote(
            f'title ~ "{args.search}"') + "&limit=30")
        results = j.get("results") if isinstance(j, dict) else []
        print(f"候选 {len(results)} 个：")
        for c in results:
            sp = (c.get("_expandable", {}) or {}).get("space", "")
            print(f"- {c.get('title')}  {WIKI_LINK.format(c.get('id'))}  ({sp})")
        return

    if not args.requirement:
        sys.exit("错误：--requirement 必填（除非用 --search）")
    if not custom_parent and not str(args.root or "").strip():
        sys.exit("错误：目标目录未指定，且统一配置 wiki_req_interface_link.default_root 为空。\n"
                 "请先向用户询问目标目录 ID 或 wiki URL 并获得确认，再用 --parent-id 或 --root 传入执行。")
    text = args.items
    if args.items_file:
        with open(args.items_file, encoding="utf-8-sig") as f:
            text = (text or "") + "\n" + f.read()
    items = parse_items(text)
    if not items:
        sys.exit("错误：--items 或 --items-file 至少要有一条接口")

    print(f"需求：{args.requirement}，接口 {len(items)} 条")
    exclude_parent = custom_parent or index_pkg_id(args.root, args.package)
    resolved = []
    missing = []
    # 只读查询限 3 并发；写入仍严格串行
    with ThreadPoolExecutor(max_workers=3) as pool:
        futures = [pool.submit(resolve_item, name, link, args.deep_fallback,
                               args.fallback_budget, exclude_parent, args.verify_links,
                               custom_parent or args.root)
                   for name, _, link in items]
        outcomes = [f.result() for f in futures]
    for (name, desc, _), (pid, how) in zip(items, outcomes):
        resolved.append((name, desc, pid))
        print(f"  {name[:40]:42s} -> {pid or '未定位'}（{how}）")
        if not pid:
            missing.append(name)
    if missing and not args.dry_run:
        print(f"警告：{len(missing)} 条未定位：{'、'.join(missing)}")

    if args.dry_run:
        dest = f"自定义目录 {custom_parent}" if custom_parent else f"{args.root}/{args.package}"
        print(f"DRY-RUN：未写入 wiki。目标目录：{dest}/{args.requirement}")
        return

    if custom_parent:
        pkg_id, how = custom_parent, "用户指定目录"
    else:
        pkg_id, how = ensure_package(args.root, args.package)
        if not pkg_id:
            sys.exit(f"错误：无法创建/找到「{args.package}」包：{how}")
    print(f"目标目录：{pkg_id}（{how}）")
    time.sleep(0.2)

    body = build_table(resolved)
    page_id, how = upsert_page(pkg_id, args.requirement, body)
    if not page_id:
        sys.exit(f"错误：页面创建/更新失败：{how}")
    print(f"页面「{args.requirement}」：{how}，链接 {WIKI_LINK.format(page_id)}")
    print("完成")


if __name__ == "__main__":
    main()
