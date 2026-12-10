#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""定位 ZPFE API 请求的来源工程与 entries 目录，并输出封装方式与后端调用候选。

正向（默认）：
  输入：
    - 后端请求地址（含 host，如 https://zhuopin.zhaopin.com/api/recruitOrder/listOrderPhase）
    - API 请求路径（仅 path，如 /api/recruitOrder/listOrderPhase，全工程搜索）
    - entries 目录名（点分隔，如 recruitOrder.listOrderPhase，全工程搜索）
  输出：
    - 工程目录名、zpfe 名称、GitLab 地址、匹配的环境与 host、url root
    - entries 目录位置与文件构成
    - 封装方式（graphql / http / 其他）与 http 封装的 baseURL（env key + 具体值）
    - 后端调用候选（URL 字面量、env key、http 方法调用）

反向（--reverse）：
  输入：一个后端接口地址（如 http://crm-highpin-recruit.zpidc.com/recruit/recruitOrder/listOrderPhase）
  输出：哪个前端 API 工程、哪个 entries 目录调用了它，以及对应的前端预发与线上地址
     （匹配 env/*.json 中 host 相同的 env key，剥离 key 值的路径前缀后在全工程 entries 中搜索）

用法：
  python3 lookup.py <url-or-path> [--workspace DIR] [--remote] [--branch master|pre] [--env production|pre] [--json]
  python3 lookup.py <backend-url> --reverse [--workspace DIR] [--remote] [--branch master|pre] [--json]

说明：
  - 默认查 GitLab 远端：正向按 host 匹配后 clone 对应工程扫描，反向并行 sparse clone 全部注册工程查询（默认分支取统一配置 locate_api_source.default_branch，用 --branch 改，分支不存在按注册表 branches 回退）
  - 指定本地工作区（--workspace DIR 或环境变量 $ZPFE_WORKSPACE）后改走本地扫描；--remote 可强制远端
  - 纯 path/目录名输入没有 host，远端无法全工程搜索，需指定 --workspace 或提供带 host 的完整地址
  - --reverse --remote：并行 sparse clone（--filter=blob:none，只拉 env/）定位候选工程，再拉候选工程的 entries/ 搜索接口路径
"""

from __future__ import annotations

import argparse
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg  # noqa: E402

DEFAULT_BRANCH = cfg("locate_api_source.default_branch")
ENVS = ("local", "qa", "pre", "production")
ENV_SUFFIX_RE = re.compile(r"-(local|qa|dev|pre|test)\b")
CODE_EXTS = (".js", ".ts", ".jsx", ".tsx")

# 正向远端查询 clone 的临时目录，进程退出时统一清理
_CLEANUP_DIRS: list[Path] = []


def _cleanup_dirs() -> None:
    for d in _CLEANUP_DIRS:
        shutil.rmtree(d, ignore_errors=True)


atexit.register(_cleanup_dirs)


# ---------------------------------------------------------------- 基础工具

def warn(msg: str) -> None:
    print(f"[warn] {msg}", file=sys.stderr)


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def find_block(text: str, key: str) -> str:
    """从 JS 源码中提取 `key: { ... }` 代码块（大括号配对，容忍嵌套与函数体）。"""
    idx = text.find(key)
    while idx != -1:
        j = idx + len(key)
        while j < len(text) and text[j] in " \t":
            j += 1
        if j < len(text) and text[j] == ":":
            k = j + 1
            while k < len(text) and text[k] in " \t":
                k += 1
            if k < len(text) and text[k] == "{":
                depth = 0
                for i in range(k, len(text)):
                    if text[i] == "{":
                        depth += 1
                    elif text[i] == "}":
                        depth -= 1
                        if depth == 0:
                            return text[k:i + 1]
                return ""
        idx = text.find(key, idx + 1)
    return ""


def parse_zpfe_config(path: Path) -> dict:
    text = read_text(path)
    cfg: dict = {"name": "", "root": "", "hosts": {}}
    m = re.search(r"name\s*:\s*['\"]([^'\"]+)['\"]", text)
    if m:
        cfg["name"] = m.group(1)
    url_block = find_block(text, "url")
    if url_block:
        m = re.search(r"root\s*:\s*['\"]([^'\"]+)['\"]", url_block)
        if m:
            cfg["root"] = m.group(1)
    env_block = find_block(text, "env")
    for env in ENVS:
        block = find_block(env_block, env)
        if block:
            m = re.search(r"host\s*:\s*['\"]([^'\"]+)['\"]", block)
            if m:
                cfg["hosts"][env] = m.group(1)
    return cfg


def git_remote(project_dir: Path) -> str:
    try:
        out = subprocess.run(
            ["git", "-C", str(project_dir), "remote", "get-url", "origin"],
            capture_output=True, text=True, timeout=10,
        )
        url = out.stdout.strip()
        return re.sub(r"\.git$", "", url)
    except Exception:
        return ""


def normalize_host(raw: str) -> str:
    host = raw.lower().strip()
    host = re.sub(r"^https?://", "", host)
    host = host.split("/", 1)[0]
    host = host.split(":", 1)[0]  # 去端口
    return host.strip(".")


def strip_env_suffix(host: str) -> str:
    return ENV_SUFFIX_RE.sub("", host)


# ---------------------------------------------------------------- 项目收集

def scan_workspace(workspace: Path) -> list[dict]:
    """扫描工作区下所有含 zpfe-config.js 的工程。"""
    projects = []
    if not workspace.is_dir():
        return projects
    for child in sorted(workspace.iterdir()):
        config = child / "zpfe-config.js"
        if child.is_dir() and config.is_file() and (child / "entries").is_dir():
            cfg = parse_zpfe_config(config)
            entry: dict = {
                "dir": child.name,
                "path": str(child),
                "name": cfg["name"],
                "root": cfg["root"],
                "hosts": cfg["hosts"],
                "gitlab": git_remote(child),
                "branches": [],
            }
            projects.append(entry)
    return projects


def load_registry() -> list[dict]:
    data = cfg("locate_api_source")
    projects = []
    for p in data.get("projects", []):
        projects.append({
            "dir": p["dir"],
            "path": None,
            "name": p["name"],
            "root": p["root"],
            "hosts": p["hosts"],
            "gitlab": f"{data['gitlab_base']}/{p['gitlab']}",
            "branches": p.get("branches", []),
            "pattern": p.get("pattern", ""),
            "base_url_env": p.get("base_url_env"),
        })
    return projects


def match_host(host: str, projects: list[dict]) -> list[tuple[dict, str]]:
    """host → [(project, env)]。先精确匹配；再忽略 -local/-qa/-dev/-pre 后缀匹配。"""
    matches: list[tuple[dict, str]] = []
    for p in projects:
        for env, h in p["hosts"].items():
            if h and normalize_host(h) == host:
                matches.append((p, env))
    if matches:
        return matches
    stripped = strip_env_suffix(host)
    for p in projects:
        for env, h in p["hosts"].items():
            if h and normalize_host(h) == stripped:
                matches.append((p, env))
    return matches


def filter_by_root(path: str, matches: list[tuple[dict, str]]) -> list[tuple[dict, str]]:
    """多个工程共享同一 host 时，用 url root 与 path 前缀消歧。"""
    def root_hit(root: str) -> bool:
        if not root:
            return False
        r = root.rstrip("/")
        return path == r or path.startswith(r + "/")
    kept = [m for m in matches if root_hit(m[0]["root"])]
    return kept or matches


# ---------------------------------------------------------------- 目录定位

def path_to_dir_name(rel_path: str) -> str:
    return rel_path.strip("/").replace("/", ".")


def find_entry_dir(entries_root: Path, dir_name: str) -> Path | None:
    if not dir_name or not entries_root.is_dir():
        return None
    exact = entries_root / dir_name
    if exact.is_dir():
        return exact
    folded = dir_name.casefold()
    for child in entries_root.iterdir():
        if child.is_dir() and child.name.casefold() == folded:
            return child
    # 最长前缀匹配（dir 名可能是目录名 + 子路径）
    cands = [c for c in entries_root.iterdir()
             if c.is_dir() and c.name.startswith(dir_name + ".")]
    if cands:
        cands.sort(key=lambda c: len(c.name), reverse=True)
        return cands[0]
    return None


def list_dir_candidates(entries_root: Path, dir_name: str, limit: int = 10) -> list[str]:
    if not entries_root.is_dir():
        return []
    cands = [c.name for c in entries_root.iterdir()
             if c.is_dir() and dir_name.casefold() in c.name.casefold()]
    return sorted(cands)[:limit]


# ---------------------------------------------------------------- 封装与调用分析

def detect_request_module(files: dict[str, str]) -> tuple[str | None, bool]:
    """返回 (http 封装模块, 是否 graphql 形式)。"""
    joined = "\n".join(files.values())
    http_module = None
    for mod in ("common/http", "core/http", "utils/axios", "utils/request", "api/index"):
        if mod in joined:
            http_module = mod
            break
    if http_module is None and re.search(r"from\s+['\"]axios['\"]|require\(['\"]axios['\"]\)", joined):
        http_module = "axios"
    has_schema = any("_schema" in name for name in files)
    graphql_hints = ("common/graphql", "createSchema", "@zpfe/graphql-helper", "GraphqlEntry")
    is_graphql = has_schema or any(h in joined for h in graphql_hints)
    return http_module, is_graphql


def base_url_env_key(project_dir: Path, http_module: str | None) -> str | None:
    if not http_module or not project_dir:
        return None
    candidates = []
    if http_module == "common/http":
        candidates = ["common/http/index.js", "common/http/index.ts"]
    elif http_module == "core/http":
        candidates = ["core/http/index.js", "core/http/index.ts"]
    for rel in candidates:
        p = project_dir / rel
        if p.is_file():
            text = read_text(p)
            m = re.search(r"baseURL\s*[=:]\s*env(?:\s*\.\s*(\w+))?", text)
            if m:
                return m.group(1) or "env"
    return None


def env_value(project_dir: Path | None, key: str, env_name: str) -> str | None:
    if not project_dir or not key:
        return None
    p = project_dir / "env" / f"{env_name}.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
        val = data.get(key)
        return val if isinstance(val, str) else None
    except Exception:
        return None


CALL_RE = re.compile(r"""(['"`])([^'"`\n]{1,300}?)\1""")
METHOD_CALL_RE = re.compile(
    r"\b(get|post|put|delete|postForm|getForm|getUnique|postUnique|post_b|get_b)\s*\(\s*ctx\s*,\s*(['\"`])([^'\"`]+)\2"
)
AXIOS_URL_RE = re.compile(r"url\s*:\s*([A-Za-z_$][\w$.]*|['\"`][^'\"`\n]+['\"`]|`[^`]+`)")
AXIOS_BASE_RE = re.compile(r"baseURL\s*:\s*([A-Za-z_$][\w$.]*)")
ENV_USAGE_RE = re.compile(r"\$\{env\.(\w+)\}")
ENV_DOT_RE = re.compile(r"(?<![\w$.])env\.(\w+)")
REQUEST_MODULE_RE = re.compile(
    r"""from\s+['"]([^'"]+)['"]"""
)
REQUEST_MODULE_PREFIX = ("api/", "server/", "shared/", "common/", "core/", "utils/")


def extract_calls(files: dict[str, str]) -> dict:
    """提取目录内文件的 URL 字面量、http 方法调用、env key 引用。"""
    joined = "\n".join(files.values())
    url_literals: list[str] = []
    for m in CALL_RE.finditer(joined):
        s = m.group(2)
        if "/" not in s:
            continue
        if "wiki.zhaopin.com" in s or "front-end.zhaopin.com" in s:
            continue
        if (s.startswith("/") or s.startswith("http")
                or "zpidc.com" in s or "zhaopin.com" in s or "${" in s):
            url_literals.append(s)
    method_calls: list[tuple[str, str]] = []
    for fname, text in files.items():
        for m in METHOD_CALL_RE.finditer(text):
            method_calls.append((fname, f"{m.group(1)} {m.group(3)}"))
    axios_urls = [m.group(1).strip("'\"`") for m in AXIOS_URL_RE.finditer(joined)]
    axios_bases = sorted(set(AXIOS_BASE_RE.findall(joined)))
    env_keys = sorted(set(ENV_USAGE_RE.findall(joined)) | set(ENV_DOT_RE.findall(joined)))
    request_modules = sorted({
        m.group(1) for m in REQUEST_MODULE_RE.finditer(joined)
        if any(m.group(1).startswith(p) for p in REQUEST_MODULE_PREFIX)
    })
    return {
        "url_literals": sorted(set(url_literals)),
        "method_calls": sorted(set(method_calls)),
        "axios_urls": sorted(set(u for u in axios_urls if "/" in u or u.startswith("${"))),
        "axios_baseurls": axios_bases,
        "env_keys": env_keys,
        "request_modules": request_modules,
    }


def analyze_entry(entry_dir: Path | None, project_dir: Path | None, env_name: str) -> dict:
    files: dict[str, str] = {}
    if entry_dir and entry_dir.is_dir():
        for f in sorted(entry_dir.iterdir()):
            if f.is_file() and f.suffix in CODE_EXTS:
                files[f.name] = read_text(f)
    http_module, is_graphql = detect_request_module(files)
    calls = extract_calls(files)
    base_env = base_url_env_key(project_dir, http_module) if project_dir else None
    base_url = env_value(project_dir, base_env, env_name) if base_env else None
    return {
        "files": list(files.keys()),
        "http_module": http_module,
        "is_graphql": is_graphql,
        "base_url_env": base_env,
        "base_url": base_url,
        "calls": calls,
    }


# ---------------------------------------------------------------- 反向查找（后端地址 → 前端工程）

def load_env_urls(project_dir: Path, env_name: str) -> dict[str, str]:
    """读取 env/<env>.json 中值为 URL 的 key（host 归一化后作为键）。"""
    p = project_dir / "env" / f"{env_name}.json"
    if not p.is_file():
        return {}
    try:
        data = json.loads(p.read_text(encoding="utf-8", errors="replace"))
    except Exception:
        return {}
    out: dict[str, str] = {}
    for key, val in data.items():
        if isinstance(val, str) and "://" in val:
            out[key] = val
    return out


def strip_url_prefix(path: str, prefix: str) -> str | None:
    """path 去掉 env key 值的路径前缀，返回后端接口路径；不匹配返回 None。"""
    prefix = prefix.rstrip("/")
    if not prefix:
        return path or "/"
    if path == prefix:
        return "/"
    if path.startswith(prefix + "/"):
        return path[len(prefix):]
    return None


def search_entries(entries_root: Path, needle: str) -> list[Path]:
    """在 entries 下找引用 needle 的目录/文件。返回命中的 entry 目录列表。"""
    if not entries_root.is_dir() or not needle or len(needle.strip("/")) < 3:
        return []
    hits: list[Path] = []
    # 1) 目录名匹配：needle 的斜杠路径换成点分隔后与目录名相等
    dir_name = needle.strip("/").replace("/", ".")
    direct = entries_root / dir_name
    if direct.is_dir():
        hits.append(direct)
    # 2) 文件内容匹配（rg 优先，Python 扫描兜底）
    matched_files: list[Path] = []
    rg = shutil.which("rg") if hasattr(shutil, "which") else None
    if rg:
        proc = subprocess.run(
            [rg, "-l", "--glob", "*.js", "--glob", "*.ts", "--glob", "*.jsx", "--glob", "*.tsx",
             "-F", needle, str(entries_root)],
            capture_output=True, text=True,
        )
        matched_files = [Path(line) for line in proc.stdout.splitlines() if line.strip()]
    else:
        for root, dirs, files in os.walk(entries_root):
            dirs[:] = [d for d in dirs if d != "node_modules"]
            for f in files:
                if not f.endswith(CODE_EXTS):
                    continue
                fp = Path(root) / f
                try:
                    if needle in fp.read_text(encoding="utf-8", errors="ignore"):
                        matched_files.append(fp)
                except OSError:
                    continue
    seen_dirs = {h.resolve() for h in hits}
    entries_resolved = entries_root.resolve()
    for fp in matched_files:
        entry_dir = fp.parent
        if entry_dir.resolve() not in seen_dirs and entry_dir.parent.resolve() == entries_resolved:
            hits.append(entry_dir)
            seen_dirs.add(entry_dir.resolve())
    return hits


def frontend_urls(project: dict, dir_name: str) -> dict[str, str]:
    """由工程 host/root 与 entry 目录名拼出前端预发/线上地址。"""
    d = dir_name.replace(".", "/")
    urls: dict[str, str] = {}
    scheme = {"local": "http://", "qa": "http://", "pre": "https://", "production": "https://"}
    for env in ENVS:
        h = project["hosts"].get(env)
        if h and h.startswith("<"):
            continue
        if h:
            urls[env] = f"{scheme[env]}{h}{project['root']}{d}"
    return urls


def reverse_lookup(backend_url: str, projects: list[dict]) -> list[dict]:
    """后端接口地址 → 调用它的前端 API 工程、entries 目录与前端地址。"""
    parsed = urlsplit(backend_url if "://" in backend_url else "http://" + backend_url)
    host = normalize_host(parsed.netloc)
    path = unquote(parsed.path) or "/"
    if not host:
        return []
    results: list[dict] = []
    for project in projects:
        project_dir = Path(project["path"]) if project.get("path") else None
        if not project_dir:
            continue
        for env_name in ("production", "pre"):
            env_urls = load_env_urls(project_dir, env_name)
            for key, val in env_urls.items():
                if normalize_host(urlsplit(val).netloc) != host:
                    continue
                iface = strip_url_prefix(path, urlsplit(val).path or "")
                if not iface:
                    continue
                entry_dirs = search_entries(project_dir / "entries", iface)
                if not entry_dirs:
                    entry_dirs = search_entries(project_dir / "entries", path)  # 兜底按完整路径搜
                for entry_dir in entry_dirs:
                    results.append({
                        "backend_host": host,
                        "backend_path": path,
                        "env_key": key,
                        "env_value": val,
                        "env_name": env_name,
                        "iface_path": iface,
                        "project_dir": project["dir"],
                        "project_name": project["name"],
                        "gitlab": project.get("gitlab", ""),
                        "entry_dir": str(entry_dir.relative_to(project_dir)),
                    })
    return results


def fmt_reverse_result(res: dict, project: dict) -> str:
    lines = []
    lines.append(f"工程目录: {res['project_dir']}")
    lines.append(f"zpfe name: {res['project_name']}")
    lines.append(f"GitLab: {res['gitlab']}")
    if res.get("env_keys"):
        lines.append("匹配 env key:")
        for k in res["env_keys"]:
            lines.append(f"  - {k}")
    else:
        lines.append(f"匹配 env key: {res['env_key']} = {res['env_value']}（env/{res['env_name']}.json）")
    lines.append(f"entries 目录: {res['entry_dir']}")
    lines.append("前端地址:")
    dir_name = res["entry_dir"].split("/", 1)[1]
    urls = frontend_urls(project, dir_name)
    if urls.get("pre"):
        lines.append(f"  - pre（预发）: {urls['pre']}")
    if urls.get("production"):
        lines.append(f"  - production（线上）: {urls['production']}")
    for env in ("local", "qa"):
        if urls.get(env):
            lines.append(f"  - {env}: {urls[env]}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 远程 clone

def remote_clone(gitlab_url: str, branch: str) -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="zpfe-locate-"))
    cmd = ["git", "clone", "--depth", "1", "--branch", branch, f"{gitlab_url}.git", str(tmp)]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        shutil.rmtree(tmp, ignore_errors=True)
        err = (proc.stderr or "").strip().splitlines()
        raise RuntimeError("clone 失败：" + (err[-1] if err else "未知错误"))
    _CLEANUP_DIRS.append(tmp)  # 查询结束进程退出时自动删除
    return tmp


def git_clone_sparse(gitlab_url: str, branch: str, dest: Path, sparse_paths: list[str],
                     fallback_branches: list[str] = ()) -> Path:
    """sparse clone 到 dest 并只 checkout sparse_paths（优先 --filter=blob:none，服务器忽略 filter 时自动退化）。
    branch 不存在时按 fallback_branches（注册表 branches）+ 统一配置默认分支回退；仍失败抛 RuntimeError。"""
    url = f"{gitlab_url}.git"
    branches = [branch] + [b for b in fallback_branches if b != branch]
    if DEFAULT_BRANCH not in branches:
        branches.append(DEFAULT_BRANCH)
    last_err = ""
    for b in branches:
        proc = subprocess.run(
            ["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse",
             "--branch", b, url, str(dest)],
            capture_output=True, text=True,
        )
        if proc.returncode == 0:
            if sparse_paths:
                subprocess.run(
                    ["git", "-C", str(dest), "sparse-checkout", "set", *sparse_paths],
                    capture_output=True, text=True,
                )
            return dest
        last_err = (proc.stderr or "").strip()
        shutil.rmtree(dest, ignore_errors=True)
        if "not found" not in last_err.lower():
            # 不是分支缺失，可能是 filter/网络问题：普通 shallow clone 兜底
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", "--branch", b, url, str(dest)],
                capture_output=True, text=True,
            )
            if proc.returncode == 0:
                return dest
            last_err = (proc.stderr or "").strip()
            shutil.rmtree(dest, ignore_errors=True)
        elif b != branch:
            warn(f"{url} 无分支 {branch}，回退 {b}")
    raise RuntimeError("clone 失败：" + (last_err.splitlines()[-1] if last_err else "未知错误"))


def reverse_lookup_remote(backend_url: str, projects: list[dict], branch: str) -> list[dict]:
    """远程反向查找：并行 sparse clone 各工程 env/ 找 host 候选，再拉候选工程 entries/ 搜索接口路径。"""
    parsed = urlsplit(backend_url if "://" in backend_url else "http://" + backend_url)
    host = normalize_host(parsed.netloc)
    path = unquote(parsed.path) or "/"
    if not host:
        return []
    results: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="zpfe-reverse-") as tmp:
        tmp_root = Path(tmp)

        def clone_env(project: dict):
            if not project.get("gitlab"):
                return None
            repo_dir = tmp_root / project["dir"]
            try:
                git_clone_sparse(project["gitlab"], branch, repo_dir, ["env"],
                                 project.get("branches", []))
                return project, repo_dir
            except RuntimeError as e:
                warn(f"{project['dir']} clone 失败: {e}")
                return None

        with ThreadPoolExecutor(max_workers=6) as ex:
            cloned = [r for r in ex.map(clone_env, projects) if r]

        candidates: list[tuple[dict, Path, str, str, str, str]] = []
        for project, repo_dir in cloned:
            for env_name in ("production", "pre"):
                env_urls = load_env_urls(repo_dir, env_name)
                for key, val in env_urls.items():
                    if normalize_host(urlsplit(val).netloc) != host:
                        continue
                    iface = strip_url_prefix(path, urlsplit(val).path or "")
                    if iface:
                        candidates.append((project, repo_dir, env_name, key, val, iface))
        for project, repo_dir, env_name, key, val, iface in candidates:
            subprocess.run(
                ["git", "-C", str(repo_dir), "sparse-checkout", "set", "env", "entries"],
                capture_output=True, text=True,
            )
            entry_dirs = search_entries(repo_dir / "entries", iface)
            if not entry_dirs:
                entry_dirs = search_entries(repo_dir / "entries", path)
            for entry_dir in entry_dirs:
                results.append({
                    "backend_host": host,
                    "backend_path": path,
                    "env_key": key,
                    "env_value": val,
                    "env_name": env_name,
                    "iface_path": iface,
                    "project_dir": project["dir"],
                    "project_name": project["name"],
                    "gitlab": project["gitlab"],
                    "entry_dir": str(entry_dir.relative_to(repo_dir)),
                })
    return results


# ---------------------------------------------------------------- 输出

def fmt_result(res: dict) -> str:
    lines = []
    lines.append(f"工程目录: {res['project_dir']}")
    lines.append(f"zpfe name: {res.get('project_name', '')}")
    lines.append(f"GitLab: {res.get('gitlab', '')}")
    lines.append(f"匹配环境: {res.get('env', '')} (host: {res.get('host', '')})")
    lines.append(f"url root: {res.get('root', '')}")
    lines.append(f"entries 目录: {res['entry_dir']}")
    lines.append(f"文件: {', '.join(res['analysis']['files']) or '(目录为空或不存在)'}")
    a = res["analysis"]
    pattern = "graphql（common/graphql createSchema/execute + _schema）" if a["is_graphql"] else "http / 其他"
    lines.append(f"封装方式: {pattern}")
    if a["http_module"]:
        line = f"HTTP 封装: {a['http_module']}"
        if a["base_url_env"]:
            line += f"，baseURL=env.{a['base_url_env']}"
            if a["base_url"]:
                line += f"（{a['base_url']}）"
            else:
                line += "（值见 env/*.json）"
        lines.append(line)
    c = a["calls"]
    if c["method_calls"]:
        lines.append("http 方法调用:")
        for fname, call in c["method_calls"]:
            lines.append(f"  - {fname}: {call}")
    if c["url_literals"]:
        lines.append("URL 字面量:")
        for u in c["url_literals"]:
            lines.append(f"  - {u}")
    if c["axios_urls"]:
        lines.append("axios url 配置:")
        for u in c["axios_urls"]:
            lines.append(f"  - {u}")
    if c["axios_baseurls"]:
        lines.append(f"axios baseURL 配置: {', '.join(c['axios_baseurls'])}")
    if c["env_keys"]:
        lines.append("引用的 env key: " + ", ".join(c["env_keys"]))
    if c["request_modules"]:
        lines.append("请求模块导入: " + ", ".join(c["request_modules"]))
    return "\n".join(lines)


# ---------------------------------------------------------------- 主流程

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="后端请求地址 / API 路径 / entries 目录名（点分隔）")
    parser.add_argument("--workspace", default=None,
                        help="指定本地工作区根目录（含各 API 工程）后走本地查询；不指定默认查 GitLab 远端")
    parser.add_argument("--remote", action="store_true",
                        help="强制远端查询（默认已是远端；仅在指定 --workspace 时用于覆盖本地查询）")
    parser.add_argument("--branch", default=DEFAULT_BRANCH,
                        help="远端查询使用的分支，默认取统一配置 locate_api_source.default_branch（可传 pre；分支不存在时按注册表 branches 回退）")
    parser.add_argument("--env", default="production", choices=ENVS,
                        help="解析 baseURL 具体值所用的环境文件，默认 production")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出")
    parser.add_argument("--reverse", action="store_true",
                        help="反向查找：输入后端接口地址，输出调用它的前端 API 工程与预发/线上地址")
    args = parser.parse_args()

    # 默认远端（GitLab）查询；仅显式指定本地工作区（--workspace 或 $ZPFE_WORKSPACE）才走本地
    use_local = not args.remote and (bool(args.workspace) or bool(os.environ.get("ZPFE_WORKSPACE")))
    use_remote = not use_local
    workspace = None
    if use_local:
        workspace = Path(args.workspace) if args.workspace else Path(os.environ["ZPFE_WORKSPACE"])

    target = args.target.strip()
    if not target:
        print("错误：缺少输入地址", file=sys.stderr)
        return 2

    # 解析 host 与 path：含 scheme 或首段像域名时按 URL 解析，否则视为纯 path
    if "://" in target:
        parsed = urlsplit(target)
        host = normalize_host(parsed.netloc) if parsed.netloc else None
        raw_path = unquote(parsed.path) or "/"
    else:
        first_seg = target.lstrip("/").split("/", 1)[0]
        if "." in first_seg and (
            first_seg.endswith(".zhaopin.com") or first_seg.endswith(".zpidc.com")
        ):
            parsed = urlsplit("//" + target.lstrip("/"))
            host = normalize_host(parsed.netloc) if parsed.netloc else None
            raw_path = unquote(parsed.path) or "/"
        else:
            host = None
            raw_path = target if target.startswith("/") else "/" + target
    if not raw_path.startswith("/"):
        raw_path = "/" + raw_path

    registry = load_registry()
    if use_local:
        projects = scan_workspace(workspace)
        if not projects:
            warn(f"工作区 {workspace} 下未发现 zpfe-config.js 工程，改查远端 GitLab")
            use_remote = True
            projects = [p for p in registry if p["path"] is None]
    else:
        projects = [p for p in registry if p["path"] is None]

    if args.reverse:
        return main_reverse(target, host, projects, args.json, use_remote, args.branch)

    results: list[dict] = []

    host_matches = filter_by_root(raw_path, match_host(host, projects)) if host else []
    if host and not host_matches:
        if use_remote:
            warn(f"host {host} 不在注册表工程的 host 清单中")
        else:
            warn(f"host {host} 未匹配到 API 工程，尝试按 path 全工程搜索")

    if host_matches:
        seen: set[str] = set()
        for project, env_name in host_matches:
            key = project["dir"]
            if key in seen:
                continue
            seen.add(key)
            project_dir = Path(project["path"]) if project.get("path") else None
            root = project["root"] or ""
            rel = raw_path
            if root and raw_path.startswith(root.rstrip("/")):
                rel = raw_path[len(root.rstrip("/")):]
            dir_name = path_to_dir_name(rel)
            if use_remote:
                gitlab = project.get("gitlab") or (registry_match_gitlab(project, registry))
                if not gitlab:
                    print(f"工程 {project['dir']} 无 GitLab 地址，无法远端查询", file=sys.stderr)
                    return 1
                try:
                    project_dir = remote_clone(gitlab, args.branch)
                except RuntimeError as e:
                    print(str(e), file=sys.stderr)
                    return 1
            entries_root = project_dir / "entries" if project_dir else None
            entry_dir = find_entry_dir(entries_root, dir_name) if entries_root else None
            if entry_dir is None and project_dir is None:
                entry_rel = None
                cands = []
            else:
                entry_rel = str(entry_dir.relative_to(project_dir)) if entry_dir else None
                cands = list_dir_candidates(entries_root, dir_name) if entries_root else []
            analysis = analyze_entry(entry_dir, project_dir, args.env)
            results.append({
                "project_dir": project["dir"],
                "project_name": project["name"],
                "gitlab": project.get("gitlab", ""),
                "env": env_name,
                "host": project["hosts"].get(env_name, ""),
                "root": root,
                "entry_dir": entry_rel or f"(未找到，相关目录: {', '.join(cands) or '无'})",
                "analysis": analysis,
            })
    else:
        # 无 host：按 path 前缀 + 目录名在全工程中搜索
        for project in projects:
            project_dir = Path(project["path"]) if project.get("path") else None
            root = project["root"] or ""
            dir_name = ""
            if root and raw_path.startswith(root.rstrip("/")):
                dir_name = path_to_dir_name(raw_path[len(root.rstrip("/")):])
            elif "/" not in target.strip("/"):
                dir_name = target.strip("/")
            else:
                continue
            entries_root = project_dir / "entries" if project_dir else None
            if not entries_root:
                continue
            entry_dir = find_entry_dir(entries_root, dir_name)
            if entry_dir is None:
                continue
            analysis = analyze_entry(entry_dir, project_dir, args.env)
            results.append({
                "project_dir": project["dir"],
                "project_name": project["name"],
                "gitlab": project.get("gitlab", ""),
                "env": "",
                "host": project["hosts"].get("production", ""),
                "root": root,
                "entry_dir": str(entry_dir.relative_to(project_dir)),
                "analysis": analysis,
            })

    if not results:
        print(f"未找到 {target} 对应的工程与目录", file=sys.stderr)
        if use_remote and not host:
            print("提示：纯 path/目录名输入无法远端全工程搜索，请指定本地工作区（--workspace），或提供带 host 的完整地址", file=sys.stderr)
        return 1

    # 多个工程共享同一 host 时，优先保留真正找到 entry 目录的结果
    found = [r for r in results if not str(r["entry_dir"]).startswith("(未找到")]
    if found:
        results = found

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        for i, res in enumerate(results):
            if len(results) > 1:
                print(f"===== 匹配 {i + 1}/{len(results)} =====")
            print(fmt_result(res))
            print()
    return 0


def main_reverse(target: str, host: str | None, projects: list[dict], as_json: bool,
                 remote: bool, branch: str) -> int:
    if not host:
        print("错误：--reverse 需要带 host 的后端接口地址（如 http://crm-highpin-recruit.zpidc.com/recruit/recruitOrder/listOrderPhase）", file=sys.stderr)
        return 2
    if remote:
        rev = reverse_lookup_remote(target, projects, branch)
    else:
        rev = reverse_lookup(target, projects)
    if not rev:
        print(f"未找到调用 {target} 的前端 API 工程", file=sys.stderr)
        if remote:
            print("提示：已按注册表从 GitLab 拉取全部工程查询；仍无结果说明 host 不在这些工程的 env/production.json、env/pre.json 中，或接口路径未出现在 entries 代码里", file=sys.stderr)
        else:
            print("提示：确认 host 出现在某工程的 env/production.json 或 env/pre.json 中，且该工程在 --workspace 工作区内；本地没有工程代码时可加 --remote 从 GitLab 查询", file=sys.stderr)
        return 1
    # 同一工程同一目录的 production/pre 多匹配合并 env key
    merged: dict[tuple[str, str], dict] = {}
    for res in rev:
        k = (res["project_dir"], res["entry_dir"])
        if k not in merged:
            merged[k] = dict(res)
            merged[k]["env_keys"] = []
        merged[k]["env_keys"].append(f"{res['env_key']}={res['env_value']}（{res['env_name']}）")
    out = list(merged.values())
    for res in out:
        res["env_keys"] = sorted(set(res["env_keys"]))
    proj_by_dir = {p["dir"]: p for p in projects}
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for i, res in enumerate(out):
            if len(out) > 1:
                print(f"===== 匹配 {i + 1}/{len(out)} =====")
            print(fmt_reverse_result(res, proj_by_dir[res["project_dir"]]))
            print()
    return 0


def registry_match_gitlab(project: dict, registry: list[dict]) -> str:
    for p in registry:
        if p["dir"] == project["dir"]:
            return p.get("gitlab", "")
    return ""


if __name__ == "__main__":
    sys.exit(main())
