#!/usr/bin/env python3
"""
db_schema_check.py — 查 PRE 库（DBServe 只读通道）反查表结构，生成规范化 DDL 文本回填 release_data.json。

collect_diff.py 只能从 JPA Entity 反查出「哪些表哪些列变了」的骨架：Entity 里实测
0 处 `length=`/`columnDefinition`，Java `String` 推不出 `character varying(256)`。
这段 SQL 要拿到生产执行，`character varying(255)` 与实际 `(256)` 之差就是生产事故，
所以列的类型与长度、可空、默认值、表注释一律取自 PRE 库，绝不按 Java 类型猜。
比对基线选 PRE 而非 QA：生成上线文档时 DDL 已在 PRE 执行完毕，PRE 是上线前真实
终态；QA 库混有其他需求的未上线变更，拿来生成 DDL 有噪声。

流程：
    1. 从源分支读库配置文件（路径后缀来自统一配置 gen_release_steps.db_config_suffix，
       git show，不新增凭证文件），只取 dbname/host 用于定位库，MUST NOT 使用其中的凭证
    2. 按 groups 里 `default-data-source` 的顺序，在 DBServe 授权库列表中逐库匹配 db_id
    3. 经 ztc-db-query 的 dbserve.py 子进程反查表清单与列/索引结构
       （databases/tables/describe 三个元数据子命令）
    4. 归一化为团队手写格式（锚定统一配置 gen_release_steps.reference_page_ids.ddl_format 参考页）写入 `services[].content`
    5. 结构化明细写入 `tables[]`（不渲染，供 report.py 点名缺口与重跑幂等）

安全边界：
    - 子进程只发 DBSERVE_SUBCOMMANDS 白名单里的元数据命令，通道本身只读，
      本脚本不调用 dbserve.py 的任何 SQL 执行能力
    - 生成的 DDL 只是文本产物，绝不回写任何库
    - yml 里的凭证不出本进程：告警与 checks 经 redact 过滤，不落任何产物
    - 环境锁死 PRE，不提供切换到其它环境的开关

降级（任何失败均仅告警、退出码 0、机器可读原因写 checks.db）：
    - no_db_config：源分支解析不到、仓库里没有该配置文件、或配置里没有 PG 数据源
    - tool_missing：找不到 ztc-db-query 的 dbserve.py（未安装或未设 ZTC_DB_QUERY_SCRIPT）
    - db_not_authorized：dbname 不在 DBServe 授权库列表，或匹配到多个库无法唯一定位
    - unreachable：DBServe 服务不可达（未连内网/VPN）、子进程超时
    - auth_failed：DBServe 401/403、API Key 缺失或失效、SSO 会话过期
    - table_not_found：PRE 库的 tables 清单里查不到该表（DDL 尚未在 PRE 执行？）
    - column_type_unresolved：某列在 describe 结果里取不到类型或长度

用法：
    python3 db_schema_check.py [--input release_data.json] [--output ...]
                               [--repo ...] [--source <分支或提交>]
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

sys.path.insert(0, str(Path.home() / ".zhaopin"))
from team_config import cfg

# 表级 checked_env：与 Apollo/XXL-JOB 的条目级字符串约定同构，三处核对统一为 PRE。
# 生成上线文档时 DDL 已在 PRE 执行完毕，PRE 才是上线前真实终态；
# QA 库混有其他需求的未上线变更，不作为比对基线。
CHECK_ENV = "PRE"
DB_CONFIG_SUFFIX = cfg("gen_release_steps.db_config_suffix")
# dbserve.py 子进程超时：需覆盖其客户端限流等待（单次最长约 60s）与 429 退避
DEFAULT_TIMEOUT = 300

NEW_TABLE = "新增表"
CHANGED_TABLE = "改表新增列"

# dbserve.py 子命令白名单：只取元数据，绝不发 query/validate 等能执行 SQL 的命令
DBSERVE_SUBCOMMANDS = ("databases", "tables", "describe")

JDBC_PG_RE = re.compile(r"jdbc:postgresql://([^:/]+)(?::\d+)?/([^?'\s]+)")
SERIAL_RE = re.compile(r"^nextval\('(?:[^']+\.)?([^']+)'(?:\s*::\s*regclass)?\)$")
# 取索引定义里第一个括号组（列名/表达式），允许一层嵌套以吃下 lower(col) 这类表达式索引；
# 不能锚定行尾：部分索引在列组后面还有 WHERE
INDEX_COLS_RE = re.compile(r"\(((?:[^()]|\([^()]*\))*)\)")
INDEX_HEAD_RE = re.compile(r"^CREATE (UNIQUE )?INDEX (?!IF NOT EXISTS)")
USING_BTREE_RE = re.compile(r"\s+USING btree(?=\s*\()")
NUMERIC_TYPES = ("numeric", "decimal")

# 连接层失败：一条都没核对上时状态是 skipped；有表核对上了则是 partial
CONNECTION_REASONS = ("no_db_config", "tool_missing", "db_not_authorized",
                      "unreachable", "auth_failed")
# overall reason 的优先级：认证失败最可能是「凭证没配」，比工具缺失更值得先报
REASON_PRIORITY = ("auth_failed", "tool_missing", "db_not_authorized", "unreachable")

BLOCK_SEP = "\n\n\n"          # 参考页各 DDL 块之间是两个空行
INDENT = "    "               # CREATE TABLE 的列缩进


class DbError(Exception):
    """PRE 库核对失败的基类；reason 是写进 checks.db 的机器可读原因。"""

    reason = "unreachable"


class UnreachableError(DbError):
    """DBServe 服务不可达（未连内网/VPN）、子进程超时、输出无法解析。"""

    reason = "unreachable"


class AuthError(DbError):
    """DBServe 401/403、API Key 缺失或失效、SSO 会话过期。

    告警只说认证失败，不回显 yml 里的连接串与密码。
    """

    reason = "auth_failed"


class NotAuthorizedError(DbError):
    """dbname 不在 DBServe 授权库列表中，或匹配到多个库且 host 无法唯一定位。"""

    reason = "db_not_authorized"


# ─────────────────────────────────────────────
# 密码零泄露
# ─────────────────────────────────────────────

def redact(text: str, secrets: List[str]) -> str:
    """把密码值替换为 ***。

    yml 里的 password 只用于组装 secrets 名单，MUST NOT 打印、进日志、进 checks、
    进 release_data.json 或出现在告警文本里（本脚本走 DBServe，凭证根本不参与连接）。
    dbserve.py 的异常偶尔会回显上下文，所有对外文本都过这一道。
    """
    out = text or ""
    for secret in secrets:
        if secret and secret in out:
            out = out.replace(secret, "***")
    return out


# ─────────────────────────────────────────────
# 仓库配置读取（git show，不新增凭证文件）
# ─────────────────────────────────────────────

class GitReader:
    """本地 git 仓库只读访问；命令经 runner 执行，测试以替身注入。"""

    def __init__(self, cwd, runner: Optional[Callable] = None):
        self.cwd = Path(cwd)
        self.runner = runner or self._run

    def _run(self, args: List[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["git"] + args, cwd=self.cwd,
                              capture_output=True, text=True)

    def rev_exists(self, ref: str) -> bool:
        return self.runner(["rev-parse", "--verify", "--quiet", ref]).returncode == 0

    def ls_tree(self, ref: str) -> List[str]:
        result = self.runner(["ls-tree", "-r", "--name-only", ref])
        return result.stdout.splitlines() if result.returncode == 0 else []

    def show(self, ref: str, path: str) -> str:
        result = self.runner(["show", f"{ref}:{path}"])
        return result.stdout if result.returncode == 0 else ""


def resolve_ref(reader: GitReader, branch: str) -> Optional[str]:
    """解析为可用 ref：远端优先、本地回退；提交号原样命中。"""
    if not branch:
        return None
    if branch.startswith("origin/"):
        return branch if reader.rev_exists(branch) else None
    if reader.rev_exists(f"origin/{branch}"):
        return f"origin/{branch}"
    if reader.rev_exists(branch):
        return branch
    return None


def find_config_path(reader: GitReader, ref: str) -> Tuple[Optional[str], List[str]]:
    """在 ref 的文件树里找 PRE 库配置文件；多模块工程可能有多个，取路径最短的。"""
    paths = sorted((p for p in reader.ls_tree(ref) if p.endswith(DB_CONFIG_SUFFIX)),
                   key=lambda p: (len(p), p))
    if not paths:
        return None, []
    warnings = []
    if len(paths) > 1:
        warnings.append(f"仓库中有 {len(paths)} 个 {DB_CONFIG_SUFFIX}，"
                        f"取路径最短的 {paths[0]}")
    return paths[0], warnings


def read_db_config(reader: GitReader, branch: str
                   ) -> Tuple[str, Optional[str], List[str]]:
    """读源分支上的 PRE 库配置，返回 (yml 文本, 配置文件路径, 告警)。读不到返回 ("", None, [原因])。

    路径只由 find_config_path 按 DB_CONFIG_SUFFIX 在源分支文件树里反查，MUST NOT 接受外部指定：
    本脚本产出的 DDL 要由人拿到生产库执行，比对基线一旦来自非 PRE 环境，就会把「生产现状」
    当成「变更后终态」，漏掉本该执行的 DDL。
    """
    ref = resolve_ref(reader, branch)
    if ref is None:
        return "", None, [f"源分支 {branch!r} 在本地 git 仓库中无法解析，"
                          f"未找到 {DB_CONFIG_SUFFIX}"]
    path, warnings = find_config_path(reader, ref)
    if path is None:
        return "", None, [f"{ref} 的文件树里未找到 {DB_CONFIG_SUFFIX}"]
    return reader.show(ref, path), path, warnings


# ─────────────────────────────────────────────
# yml 最小解析（不引入第三方 YAML 依赖，保持 scripts/ 纯标准库）
# ─────────────────────────────────────────────

def _strip_quotes(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _indent_of(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _datasource_block(lines: List[str]) -> List[str]:
    """取 zhaopin.datasource 段的行；spring.datasource 是连接池缺省值，不是候选数据源。"""
    start = None
    for idx, line in enumerate(lines):
        if line.rstrip() == "zhaopin:":
            start = idx
            break
    if start is None:
        return []
    ds_at = None
    for idx in range(start + 1, len(lines)):
        line = lines[idx]
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if _indent_of(line) == 0:
            break
        if _indent_of(line) == 2 and line.strip() == "datasource:":
            ds_at = idx
            break
    if ds_at is None:
        return []
    out: List[str] = []
    for line in lines[ds_at + 1:]:
        if not line.strip() or line.lstrip().startswith("#"):
            out.append(line)
            continue
        if _indent_of(line) <= 2:
            break
        out.append(line)
    return out


def parse_datasources(text: str) -> List[dict]:
    """解析 zhaopin.datasource，返回按 default-data-source 顺序排列的候选数据源。

    只认 url 是 `jdbc:postgresql://` 的块（端口可省略，两种写法工程里都有）；
    非 PG 数据源查不了 PG 元数据；整行注释掉的旧 url 不生效（否则会定位到废弃库）；
    探测顺序取 groups 里的 default-data-source 顺序而非文件出现顺序（工程按分组指定默认数据源）。

    产物里只有 dbname（`database`）与 host 会被用到——分别用于在 DBServe 授权库
    列表中精确匹配与同名库消歧；username/password 仅为组装 redact 名单而保留，
    MUST NOT 参与任何连接或输出。
    """
    if not text or not text.strip():
        return []
    lines = text.splitlines()
    block = _datasource_block(lines)
    if not block:
        return []

    order: List[str] = []
    for line in block:
        stripped = line.strip()
        if stripped.startswith("default-data-source:"):
            name = _strip_quotes(stripped.split(":", 1)[1])
            if name and name not in order:
                order.append(name)

    found: List[dict] = []
    current: Optional[dict] = None
    for line in block:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = _indent_of(line)
        stripped = line.strip()
        if indent <= 4 and stripped.startswith("-"):
            current = None            # groups 列表项，其子键不属于任何数据源
            continue
        if indent == 4 and stripped.endswith(":") and ":" in stripped:
            name = _strip_quotes(stripped[:-1])
            current = None if name == "groups" else {"name": name}
            if current is not None:
                found.append(current)
            continue
        if indent > 4 and current is not None and ":" in stripped:
            key, _, value = stripped.partition(":")
            current[_strip_quotes(key)] = _strip_quotes(value)

    sources: List[dict] = []
    for raw in found:
        match = JDBC_PG_RE.search(raw.get("url", "") or "")
        if not match:
            continue
        sources.append({
            "name": raw["name"],
            "host": match.group(1),
            "database": match.group(2).strip(),
            "user": raw.get("username", "") or "",
            "password": raw.get("password", "") or "",
        })
    sources.sort(key=lambda s: order.index(s["name"]) if s["name"] in order
                 else len(order))
    return sources


# ─────────────────────────────────────────────
# ztc-db-query 软依赖：定位 dbserve.py
# ─────────────────────────────────────────────

SKILL_ROOT = Path(__file__).resolve().parents[1]


def find_dbserve_script(skill_root: Optional[Path] = None) -> Optional[Path]:
    """按序找 ztc-db-query 的 dbserve.py：env 覆盖 > 安装后同级布局 > 仓库布局。

    软依赖：找不到只降级为 tool_missing，不阻塞上线文档生成。鉴权（API Key / SSO）、
    限流节流、429 退避与元数据缓存全由 dbserve.py 负责，本脚本不重复实现。
    """
    root = Path(skill_root) if skill_root else SKILL_ROOT
    override = (os.environ.get("ZTC_DB_QUERY_SCRIPT") or "").strip()
    candidates = ([Path(override)] if override else []) + [
        root.parent / "ztc-db-query" / "scripts" / "dbserve.py",
        root.parents[1] / "data" / "ztc-db-query" / "scripts" / "dbserve.py",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


# ─────────────────────────────────────────────
# DBServe 元数据通道（子进程调用 dbserve.py）
# ─────────────────────────────────────────────

AUTH_ERROR_MARKERS = ("HTTP 401", "HTTP 403", "API Key", "SSO")


def _classify_dbserve(stderr: str) -> DbError:
    """把 dbserve.py 的 stderr 归类为 auth_failed / unreachable；归类不了算不可达。"""
    text = stderr or ""
    if any(marker in text for marker in AUTH_ERROR_MARKERS):
        return AuthError(text)
    return UnreachableError(text)


class DbserveClient:
    """dbserve.py 子进程封装；runner 可注入，测试以替身断言命令形状。"""

    def __init__(self, script, runner: Optional[Callable] = None,
                 timeout: int = DEFAULT_TIMEOUT):
        self.script = Path(script)
        self.runner = runner or subprocess.run
        self.timeout = timeout

    def _call(self, args: List[str]):
        subcommand = args[0]
        if subcommand not in DBSERVE_SUBCOMMANDS:
            raise UnreachableError(f"dbserve.py 子命令 {subcommand} 不在元数据白名单内")
        try:
            result = self.runner([sys.executable, str(self.script)] + args,
                                 capture_output=True, text=True,
                                 timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise UnreachableError(
                f"dbserve.py {subcommand} 超时（>{self.timeout}s）") from None
        if result.returncode != 0:
            raise _classify_dbserve(result.stderr)
        try:
            return json.loads(result.stdout or "[]")
        except ValueError:
            raise UnreachableError(
                f"dbserve.py {subcommand} 输出不是合法 JSON") from None

    def databases(self) -> List[dict]:
        return self._call(["databases"]) or []

    def tables(self, db_id) -> List[dict]:
        return self._call(["tables", "--db-id", str(db_id)]) or []

    def describe(self, db_id, table: str) -> List[dict]:
        return self._call(["describe", "--db-id", str(db_id), "--table", table]) or []


class DbserveSession:
    """命中某张表的元数据会话：describe 的一条输出，形状对齐 resolve_table 的入参。

    columns 是 (column_name, data_type, char_max_length, numeric_precision,
    numeric_scale, is_nullable, column_default) 七元组，按 ordinal_position 排序。
    """

    def __init__(self, table: str, schema: str, entry: dict,
                 table_comment: str = ""):
        self.table = table
        self.schema = schema
        self._table_comment = table_comment or ""
        raw = sorted(entry.get("columns") or [],
                     key=lambda c: c.get("ordinal_position") or 0)
        self._raw_columns = raw
        self.columns = [(c.get("column_name"), c.get("data_type"),
                         c.get("char_max_length"), c.get("numeric_precision"),
                         c.get("numeric_scale"), c.get("is_nullable"),
                         c.get("column_default")) for c in raw]
        self._indexes = entry.get("indexes") or []

    def primary_key(self) -> List[str]:
        return [e.get("column_name") for e in self._indexes
                if e.get("is_primary") and e.get("column_name")]

    def table_comment(self) -> str:
        return self._table_comment

    def column_comments(self) -> Dict[str, str]:
        return {c.get("column_name"): (c.get("column_comment") or "")
                for c in self._raw_columns if c.get("column_name")}

    def indexes(self) -> List[Tuple[str, str]]:
        """IndexInfo 每（索引,列）一条：按 index_name 归并成一条 CREATE INDEX。

        ``index_definition`` 是**该列在索引里的表达式**（不是整条 DDL）——把它当整条
        语句用会把索引渲染成一个裸列名。``index_method`` 与 ``index_predicate``
        同样不能丢：gin/gist 换成默认 btree、部分索引丢了 WHERE，重建出来的索引语义
        就与原索引不同。表达式缺失时退回 column_name，仍只涉及列名，不猜任何类型。
        """
        grouped: Dict[str, dict] = {}
        for entry in self._indexes:
            name = entry.get("index_name") or ""
            if not name:
                continue
            group = grouped.setdefault(
                name, {"parts": [], "unique": False, "primary": False,
                       "method": "", "predicate": ""})
            group["unique"] = group["unique"] or bool(entry.get("is_unique"))
            group["primary"] = group["primary"] or bool(entry.get("is_primary"))
            expression = (entry.get("index_definition") or "").strip() \
                or (entry.get("column_name") or "").strip()
            if expression and expression not in group["parts"]:
                group["parts"].append(expression)
            if not group["method"]:
                group["method"] = (entry.get("index_method") or "").strip()
            if not group["predicate"]:
                group["predicate"] = (entry.get("index_predicate") or "").strip()

        out: List[Tuple[str, str]] = []
        for name, group in grouped.items():
            if group["primary"] or not group["parts"]:
                continue
            using = f" USING {group['method']}" if group["method"] else ""
            where = f" WHERE {group['predicate']}" if group["predicate"] else ""
            definition = (f"CREATE {'UNIQUE ' if group['unique'] else ''}INDEX {name} "
                          f"ON {self.schema}.{self.table}{using} "
                          f"({', '.join(group['parts'])}){where}")
            out.append((name, definition))
        return out


class DbservePool:
    """按 default-data-source 顺序逐库匹配 db_id 并探测，命中即停；失败的数据源不重试。"""

    def __init__(self, sources: List[dict], client):
        self.sources = list(sources)
        self.client = client
        self.failures: List[Tuple[str, str, str]] = []   # (数据源, reason, 原文)
        self._databases: Optional[List[dict]] = None
        self._tables: Dict[object, List[dict]] = {}
        self._dead: set = set()
        self._absent: set = set()

    def _authorized(self) -> List[dict]:
        """DBServe 授权库列表：进程内只拉一次（dbserve.py 自己还有磁盘缓存）。"""
        if self._databases is None:
            self._databases = self.client.databases() or []
        return self._databases

    def _db_id(self, source: dict):
        """yml 的 dbname → DBServe db_id：dbname 精确匹配，同名库用 host 消歧。"""
        dbname = source["database"]
        matches = [d for d in self._authorized() if d.get("dbname") == dbname]
        if not matches:
            raise NotAuthorizedError(
                f"库 {dbname} 不在 DBServe 授权库列表中，请在 DBServe 平台申请授权")
        doubled = [d for d in matches if d.get("domainname") == source["host"]]
        if len(doubled) == 1:
            return doubled[0]["id"]
        if not doubled and len(matches) == 1:
            return matches[0]["id"]
        raise NotAuthorizedError(
            f"库名 {dbname} 在 DBServe 授权列表中匹配到 {len(matches)} 个库，"
            f"且 host {source['host']} 无法唯一定位，请核对源分支的数据库配置")

    def _table_entries(self, db_id) -> List[dict]:
        if db_id not in self._tables:
            self._tables[db_id] = self.client.tables(db_id) or []
        return self._tables[db_id]

    def find_table(self, table: str, schema: str) -> Optional[DbserveSession]:
        qualified = f"{schema}.{table}"
        for source in self.sources:
            name = source["name"]
            if name in self._dead or (name, table, schema) in self._absent:
                continue
            try:
                db_id = self._db_id(source)
                entry = next((t for t in self._table_entries(db_id)
                              if t.get("table_name") in (qualified, table)), None)
                if entry is None:
                    self._absent.add((name, table, schema))
                    continue
                described = self.client.describe(
                    db_id, entry.get("table_name") or qualified) or []
                first = described[0] if described else {}
                if not (first.get("columns") or []):
                    self._absent.add((name, table, schema))
                    continue
                return DbserveSession(table, schema, first,
                                      entry.get("table_comment") or "")
            except DbError as exc:
                self._dead.add(name)
                self.failures.append((name, exc.reason, str(exc)))
                continue
        return None

    def all_dead(self) -> bool:
        """所有数据源都没匹配上库或调用失败：一张表也没查过，缺口由连接层失败解释。"""
        return bool(self.sources) and all(s["name"] in self._dead for s in self.sources)

    def overall_failure_reason(self) -> str:
        """连接层失败的机器可读原因；认证失败优先（最可能是凭证没配）。"""
        reasons = [f[1] for f in self.failures]
        for reason in REASON_PRIORITY:
            if reason in reasons:
                return reason
        return reasons[0] if reasons else ""

    def close(self) -> None:
        """子进程调用无长连接可关；保留方法以对齐原 pool 的生命周期用法。"""


# ─────────────────────────────────────────────
# 归一化三规则（探针实测：PRE 库原始输出 → 团队手写格式）
# ─────────────────────────────────────────────

def pg_type_name(data_type: Optional[str], char_len: Optional[int] = None,
                 num_prec: Optional[int] = None,
                 num_scale: Optional[int] = None) -> str:
    """PG 类型列 → 规范类型名；取不到类型即返回空串（不猜）。

    DBServe 的 data_type 自带修饰符（``character varying(500)`` / ``numeric(12,2)`` /
    ``timestamp(6) without time zone``），同时 char_max_length 与 numeric_precision
    也照给；此时再拼一次会得到 ``character varying(500)(500)`` 这种执行不了的类型名，
    故已带括号的一律原样返回。
    """
    dt = (data_type or "").strip()
    if not dt:
        return ""
    if "(" in dt:
        return dt
    if char_len:
        return f"{dt}({char_len})"
    if dt in NUMERIC_TYPES and num_prec:
        return f"{dt}({num_prec},{num_scale})" if num_scale else f"{dt}({num_prec})"
    return dt


def is_serial_default(default: Optional[str], table: str, column: str) -> bool:
    """default 是否为 `nextval('<表>_<列>_seq')` 标准模式（BIGSERIAL 的还原条件）。"""
    if not default:
        return False
    match = SERIAL_RE.match(default.strip())
    return bool(match) and match.group(1) == f"{table}_{column}_seq"


def normalize_index(indexdef: str, table: str, schema: str = "public") -> str:
    """pg_indexes.indexdef → 参考页格式：注入 IF NOT EXISTS、剥 schema 前缀、剥默认 USING btree。"""
    text = INDEX_HEAD_RE.sub(lambda m: f"CREATE {m.group(1) or ''}INDEX IF NOT EXISTS ",
                             (indexdef or "").strip())
    text = text.replace(f"ON {schema}.{table}", f"ON {table}")
    text = USING_BTREE_RE.sub("", text)
    return text.rstrip().rstrip(";") + ";"


def index_columns(definition: str) -> set:
    """取索引定义里的列名集合（剥掉 DESC / NULLS LAST 等排序修饰）。"""
    match = INDEX_COLS_RE.search(definition or "")
    if not match:
        return set()
    out = set()
    for part in match.group(1).split(","):
        tokens = part.strip().split()
        if tokens:
            out.add(tokens[0].strip('"'))
    return out


def is_primary_index(name: str, indexdef: str = "") -> bool:
    """主键索引 MUST 排除：CREATE TABLE 已含 PRIMARY KEY，不排会重复建。"""
    if (name or "").endswith("_pkey"):
        return True
    return "PRIMARY KEY" in (indexdef or "").upper()


# ─────────────────────────────────────────────
# 表结构核对
# ─────────────────────────────────────────────

def _column_of(skeleton: dict, name: str) -> Optional[dict]:
    for col in skeleton.get("columns") or []:
        if col.get("name") == name:
            return col
    return None


def resolve_table(skeleton: dict, pool: DbservePool) -> dict:
    """用 PRE 库元数据补全一张表；查不到表则 resolved=false，绝不拿变更前结构充终态。

    - 新增表：列取库里全量并按 ordinal_position 排序（参考页的 CREATE TABLE
      就是库里的列序），Entity 只提供 java_type、声明序与注释兜底；
    - 改表：只输出本次新增的列（Entity 骨架），MUST NOT 输出未变更的已有列，
      也 MUST NOT 生成索引 DDL（PRE 库只能给出「现在有哪些索引」，无法区分本次新增，
      区分需比对生产库，属红线）。
    """
    table = dict(skeleton)
    name = table.get("table", "")
    schema = table.get("schema") or "public"
    table["schema"] = schema
    skeleton_columns = list(skeleton.get("columns") or [])
    session = pool.find_table(name, schema)
    if session is None:
        table["resolved"] = False
        table["columns"] = [dict(c, resolved=False) for c in skeleton_columns]
        table["indexes"] = []
        return table

    actual = {row[0]: row for row in session.columns}
    comments = session.column_comments()
    pk_cols = set(session.primary_key())
    table["comment"] = session.table_comment()
    table["checked_env"] = CHECK_ENV

    if table.get("change_type") == CHANGED_TABLE:
        rows = [(col["name"], actual[col["name"]]) for col in skeleton_columns
                if col["name"] in actual]
        missing = [col["name"] for col in skeleton_columns if col["name"] not in actual]
        declared = {col["name"]: idx + 1 for idx, col in enumerate(skeleton_columns)}
    else:
        rows = [(row[0], row) for row in session.columns]
        missing = [col["name"] for col in skeleton_columns if col["name"] not in actual]
        declared = {col["name"]: idx + 1 for idx, col in enumerate(skeleton_columns)}

    resolved_columns: List[dict] = []
    for col_name, row in rows:
        origin = _column_of(skeleton, col_name) or {}
        pg_type = pg_type_name(row[1], row[2], row[3], row[4])
        comment = comments.get(col_name) or origin.get("comment") or ""
        column = {
            "name": col_name,
            "java_type": origin.get("java_type", "") or "",
            "comment": comment,
            "primary_key": col_name in pk_cols,
            "pg_type": pg_type,
            "nullable": (row[5] or "") != "NO",
            "column_default": row[6] or "",
            "resolved": bool(pg_type),
        }
        if col_name in declared:
            column["declared_order"] = declared[col_name]
        resolved_columns.append(column)
    # Entity 声明了但库里没有的列：不生成、不猜，只标缺口交报告点名
    for col_name in missing:
        origin = _column_of(skeleton, col_name) or {}
        resolved_columns.append({
            "name": col_name,
            "java_type": origin.get("java_type", "") or "",
            "comment": origin.get("comment", "") or "",
            "primary_key": bool(origin.get("primary_key")),
            "pg_type": "",
            "resolved": False,
        })
    table["columns"] = resolved_columns
    table["resolved"] = True

    unresolved_names = {c["name"] for c in resolved_columns if not c["resolved"]}
    indexes: List[dict] = []
    if table.get("change_type") != CHANGED_TABLE:
        for idx_name, indexdef in session.indexes():
            if is_primary_index(idx_name, indexdef):
                continue
            definition = normalize_index(indexdef, name, schema)
            if index_columns(definition) & unresolved_names:
                # 建在「类型查不到的列」上的索引不输出：CREATE TABLE 里没这列，
                # 这条索引执行必然失败；标 resolved=false 交报告点名
                indexes.append({"name": idx_name, "definition": "", "resolved": False})
                continue
            indexes.append({"name": idx_name, "definition": definition, "resolved": True})
    table["indexes"] = indexes
    return table


# ─────────────────────────────────────────────
# DDL 渲染（顺序与措辞锚定统一配置 gen_release_steps.reference_page_ids.ddl_format 参考页）
# ─────────────────────────────────────────────

def _literal(value: str) -> str:
    return "'" + (value or "").replace("'", "''") + "'"


def render_column_def(table_name: str, column: dict) -> str:
    """CREATE TABLE 里的一行列定义：`<列> <类型>[ NOT NULL][ DEFAULT x][ PRIMARY KEY]`。"""
    name = column["name"]
    pg_type = column.get("pg_type") or ""
    default = column.get("column_default") or ""
    if (column.get("primary_key") and pg_type == "bigint"
            and is_serial_default(default, table_name, name)):
        # 归一化规则一：标准序列模式还原为 BIGSERIAL；不匹配则退回忠实输出，不反推
        return f"{INDENT}{name} BIGSERIAL PRIMARY KEY"
    parts = [f"{INDENT}{name} {pg_type}"]
    if not column.get("nullable", True):
        parts.append("NOT NULL")
    if default:
        parts.append(f"DEFAULT {default}")
    if column.get("primary_key"):
        parts.append("PRIMARY KEY")
    return " ".join(parts)


def render_create_table(table: dict) -> str:
    """新增表的 CREATE TABLE：列取库里全量与库里的列序，未解析列不生成。"""
    name = table["table"]
    lines = [render_column_def(name, col) for col in table.get("columns") or []
             if col.get("resolved")]
    return f"CREATE TABLE {name} (\n" + ",\n".join(lines) + "\n);"


def render_add_column(table: dict, column: dict) -> str:
    """改表的一行 ADD COLUMN；新增列不可能是主键，故不带 PRIMARY KEY。"""
    parts = [f"alter table {table['table']} ADD COLUMN {column['name']} "
             f"{column.get('pg_type') or ''}"]
    if not column.get("nullable", True):
        parts.append("NOT NULL")
    if column.get("column_default"):
        parts.append(f"DEFAULT {column['column_default']}")
    return " ".join(parts) + ";"


def render_table_comment(table: dict, comment: str) -> str:
    return f"COMMENT ON TABLE {table['table']} IS {_literal(comment)};"


def render_column_comment(table: dict, column: dict) -> str:
    return (f"COMMENT ON COLUMN {table['table']}.{column['name']} "
            f"IS {_literal(column.get('comment') or '')};")


def _comment_columns(table: dict) -> List[dict]:
    """COMMENT ON COLUMN 的顺序：Entity 声明序优先，库里多出的列排在后面。

    参考页正是这个形态（mot_business_message_id 在库里是第 7 列，注释却排在最后），
    因为注释是照着 Entity 手写的。
    """
    columns = [c for c in table.get("columns") or [] if c.get("resolved")]
    return sorted(columns, key=lambda c: (c.get("declared_order") is None,
                                          c.get("declared_order") or 0))


def build_ddl(tables: List[dict]) -> str:
    """拼规范化 DDL 文本：改表 ALTER + COMMENT → 新表 CREATE TABLE + COMMENT → 末尾集中索引。"""
    usable = [t for t in tables or [] if t.get("resolved")]
    blocks: List[str] = []
    for table in usable:
        if table.get("change_type") != CHANGED_TABLE:
            continue
        columns = [c for c in table.get("columns") or [] if c.get("resolved")]
        alters = [render_add_column(table, c) for c in columns]
        if alters:
            blocks.append("\n".join(alters))
        comments = [render_column_comment(table, c) for c in columns if c.get("comment")]
        if comments:
            blocks.append("\n".join(comments))
    new_tables = [t for t in usable if t.get("change_type") != CHANGED_TABLE]
    for table in new_tables:
        lines = [render_create_table(table)]
        if table.get("comment"):
            lines.append(render_table_comment(table, table["comment"]))
        lines += [render_column_comment(table, c) for c in _comment_columns(table)
                  if c.get("comment")]
        blocks.append("\n".join(lines))
    index_lines = [i["definition"] for t in new_tables
                   for i in t.get("indexes") or []
                   if i.get("resolved") and i.get("definition")]
    if index_lines:
        blocks.append("\n".join(index_lines))
    return BLOCK_SEP.join(blocks)


# ─────────────────────────────────────────────
# 回填 release_data.json（只填空缺、重跑幂等）
# ─────────────────────────────────────────────

def _sql_steps(data: dict) -> List[dict]:
    return [s for s in data.get("steps") or [] if s.get("type") == "sql"]


def fill_services(data: dict, pool: Optional[DbservePool]) -> dict:
    """逐服务核对并回填 content，返回统计与缺口清单。pool 为 None 表示没能查库。"""
    report: dict = {"tables": 0, "resolved": 0, "kept_existing": 0, "filled": 0,
                    "indexes": 0, "missing_tables": [], "unresolved_columns": []}
    not_found: List[str] = []
    for step in _sql_steps(data):
        for svc in step.get("services") or []:
            skeletons = list(svc.get("tables") or [])
            if pool is None:
                tables = [dict(t, resolved=False) for t in skeletons]
            else:
                tables = [resolve_table(t, pool) for t in skeletons]
            svc["tables"] = tables
            for table in tables:
                report["tables"] += 1
                if table.get("resolved"):
                    report["resolved"] += 1
                    report["indexes"] += sum(1 for i in table.get("indexes") or []
                                             if i.get("resolved"))
                else:
                    # 表都没查到，其列的缺口由 table_not_found 一并解释，不再逐列记
                    not_found.append(table.get("table", ""))
                    continue
                report["unresolved_columns"] += [
                    (table.get("table", ""), col["name"])
                    for col in table.get("columns") or [] if not col.get("resolved")]
            if (svc.get("content") or "").strip():
                report["kept_existing"] += 1        # 已定稿的人工 DDL 不洗掉
                continue
            ddl = build_ddl(tables)
            if ddl:
                svc["content"] = ddl + "\n"
                report["filled"] += 1
    if pool is not None and not pool.all_dead():
        # 所有数据源都没匹配上库或调用失败时，表根本没查过：缺口原因由连接层失败解释，
        # 不能再逐表记 table_not_found（否则 skipped 会被误判成 partial）
        report["missing_tables"] = not_found
    return report


def build_check_result(report: dict, conn_reason: str = "",
                       warnings: Optional[List[str]] = None,
                       secrets: Optional[List[str]] = None) -> dict:
    """整理为 checks.db：连接层失败且一张表都没核对上是 skipped，有缺口是 partial。"""
    secrets = secrets or []
    reasons: List[str] = []
    texts = [redact(w, secrets) for w in (warnings or [])]
    if conn_reason:
        reasons.append(conn_reason)
    if report["missing_tables"]:
        reasons.append("table_not_found")
        texts += [redact(f"{name}: {CHECK_ENV} 库（DBServe）的 tables 清单中查不到该表"
                         f"（DDL 尚未在 {CHECK_ENV} 执行？），未生成 DDL，"
                         "需上线负责人在 wiki 手工补全", secrets)
                  for name in report["missing_tables"]]
    if report["unresolved_columns"]:
        reasons.append("column_type_unresolved")
        texts += [redact(f"{table}.{column}: {CHECK_ENV} 库（DBServe）describe 结果里"
                         "取不到该列的类型或长度，该列未生成（不按 Java 类型猜 PG 类型），"
                         "需上线负责人核对",
                         secrets)
                  for table, column in report["unresolved_columns"]]
    if reasons and not report["resolved"] and set(reasons) <= set(CONNECTION_REASONS):
        status = "skipped"
    elif reasons:
        status = "partial"
    else:
        status = "ok"
    return {
        "status": status,
        "reasons": reasons,
        "warnings": texts,
        "stats": {"tables": report["tables"], "resolved": report["resolved"],
                  "filled": report["filled"],
                  "kept_existing": report["kept_existing"],
                  "indexes": report["indexes"]},
    }


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=f"查 {CHECK_ENV} 库（DBServe 只读通道）反查表结构，"
                    "生成规范化 DDL 文本回填数据文件")
    parser.add_argument("--input", default="release_data.json",
                        help="collect_diff.py 输出的 release_data.json（默认同名）")
    parser.add_argument("--output", default=None,
                        help="结果输出路径（缺省原地更新 --input）")
    parser.add_argument("--repo", default=".",
                        help="工程 git 仓库路径（默认当前目录）")
    parser.add_argument("--source", default=None,
                        help="需求分支或提交号（缺省取数据文件里的 source_branch）")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT,
                        help=f"dbserve.py 子进程超时秒数（默认 {DEFAULT_TIMEOUT}，"
                             "需覆盖其限流等待与 429 退避）")
    return parser


def validate_args(args) -> List[str]:
    errors: List[str] = []
    if not Path(str(args.input)).is_file():
        errors.append(f"输入文件不存在：{args.input}"
                      "（先跑 collect_diff.py，或用 --input 指定路径）")
    if args.output is not None and not str(args.output).strip():
        errors.append("--output 不能为空白")
    if args.timeout is not None and args.timeout <= 0:
        errors.append("--timeout 必须是正整数")
    return errors


def _resolve_source_branch(data: dict, explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    projects = data.get("projects") or []
    return (projects[0].get("source_branch") or "") if projects else ""


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    errors = validate_args(args)
    if errors:
        for error in errors:
            print(f"Error: {error}", file=sys.stderr)
        return 2
    try:
        data = json.loads(Path(str(args.input)).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"Error: 读取 {args.input} 失败：{exc}", file=sys.stderr)
        return 2

    output = Path(str(args.output or args.input))
    steps = _sql_steps(data)
    if not steps:
        print(f"无数据库表结构变更，跳过 {CHECK_ENV} 库核对")
        data.setdefault("checks", {})["db"] = build_check_result(
            {"tables": 0, "resolved": 0, "kept_existing": 0, "filled": 0,
             "indexes": 0, "missing_tables": [], "unresolved_columns": []})
        output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                          encoding="utf-8")
        return 0

    warnings: List[str] = []
    reader = GitReader(args.repo)
    branch = _resolve_source_branch(data, args.source)
    yml, config_path, read_warnings = read_db_config(reader, branch)
    sources = parse_datasources(yml)
    secrets = [s["password"] for s in sources if s.get("password")]
    pool: Optional[DbservePool] = None
    conn_reason = ""

    script = find_dbserve_script()
    if not sources:
        conn_reason = "no_db_config"
        warnings += read_warnings or [f"未从 {DB_CONFIG_SUFFIX} 解析到 PG 数据源"]
    elif script is None:
        conn_reason = "tool_missing"
        warnings += read_warnings
        warnings.append("未找到 ztc-db-query 的 dbserve.py：请安装 ztc-db-query skill，"
                        "或设环境变量 ZTC_DB_QUERY_SCRIPT 指定脚本路径")
    else:
        print(f"{CHECK_ENV} 库配置：{config_path}，解析到 {len(sources)} 个数据源"
              f"（{', '.join(s['name'] for s in sources)}），"
              "按 default-data-source 顺序在 DBServe 授权库列表中逐个匹配")
        warnings += read_warnings
        pool = DbservePool(sources, DbserveClient(script, timeout=args.timeout))

    try:
        report = fill_services(data, pool)
    finally:
        if pool is not None:
            reason = pool.overall_failure_reason()
            if reason and not conn_reason:
                conn_reason = reason
            for name, failure_reason, detail in pool.failures:
                if failure_reason == "auth_failed":
                    # 告警只说认证失败：不回显连接串，也不带可能含凭证的原文
                    warnings.append(f"数据源 {name}: DBServe 认证失败"
                                    "（API Key 缺失/失效或 SSO 会话过期），"
                                    "请按 ztc-db-query 的 SKILL.md 配置后重跑")
                elif failure_reason == "db_not_authorized":
                    warnings.append(f"数据源 {name}: {detail[:160]}")
                else:
                    warnings.append(f"数据源 {name}: DBServe 不可达"
                                    f"（{failure_reason}）：{detail[:160]}")
            pool.close()

    check = build_check_result(report, conn_reason, warnings, secrets)
    for text in check["warnings"]:
        print(f"Warning: {text}", file=sys.stderr)
    data.setdefault("checks", {})["db"] = check
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8")

    print(f"===== {CHECK_ENV} 库表结构核对完成：{report['resolved']}/{report['tables']} 张表已核对，"
          f"回填 {report['filled']} 个服务的 DDL，保留 {report['kept_existing']} 个已定稿内容，"
          f"结果写入 {output} =====")
    if report["indexes"]:
        print(f"  索引取自 {CHECK_ENV} 库当前全量（已排除主键索引），可能含非本次新增项；"
              "IF NOT EXISTS 幂等使其无害，漏输出会造成缺索引")
    if report["missing_tables"]:
        print(f"  查不到的表：{', '.join(report['missing_tables'])}")
    if report["unresolved_columns"]:
        print("  查不到类型的列：" + ", ".join(f"{t}.{c}" for t, c
                                              in report["unresolved_columns"]))
    return 0



if __name__ == "__main__":
    sys.exit(main())
