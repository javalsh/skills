#!/usr/bin/env python3
"""
collect_diff.py — 基于本地 git 分支差异提取上线准备项，生成 release_data.json 骨架。

不依赖 GitLab API，直接在工程仓库内对比两个分支。

用法（在工程根目录下执行）：
    python3 <skill_dir>/scripts/collect_diff.py --source <需求分支> \
        [--target <目标分支>] [--output release_data.json]

    --target 缺省为 origin/master。

流程：
    1. 入参校验（分支名合法、两分支不同、--output 非空），失败一次性列出全部错误（退出码 2）；
    2. git 环境检查：在 git 仓库内、分支可解析；脏工作区仅告警（分支间 diff 与工作区无关）
       （远端 origin/<分支> 优先，回退本地分支）；先尝试 git fetch origin，失败仅告警；
    3. git diff --name-status + 逐文件 diff 获取差异；新增文件用
       git show <head>:<path> 补齐全文为 + 行；
    4. 确定性提取四类准备项：
       - 数据库变更：从 JPA Entity 反查（不扫描 *.sql）；新增 Entity 文件 → 新增表并
         收录全部实例字段，修改型 Entity 只认 @Column 锚定的新增字段 → 改表新增列；
         表名取 @Table(name=) 并剥 schema 前缀；列名取 @Column(name=)，无注解时按
         JPA 隐式命名策略驼峰转下划线；列注释取字段 Javadoc 首行；
         本阶段只产骨架（列名/Java 类型/注释），PG 类型一律留待 db_schema_check.py
         经 DBServe 查 PRE 库元数据反查，绝不按 Java 类型猜；
       - Apollo 配置：.java 中 @Value("${key}")、getProperty("key") 的引用，
         同时扫描 + 行与 - 行：仅 + 行 → 新增；- 与 + 行均出现 → 推测修改
         （记录旧/新引用行作为变更依据）；仅 - 行 → 清理候选；
         application*.yml/properties 新增 key 也一并提取；
         namespace 按类级 @EnableApolloConfig 推断（修改文件读源分支全文补判）；
       - 上游依赖：pom.xml 的 <dependency> 块，artifactId 以 -api 结尾且非本工程坐标；
       - XXL-JOB：新增行 @JobHandler("任务名") → 任务名 + 所在类；
         执行器 app-name 取 zhaopin.xxljob.app-name 配置（diff 新增行或本地工程配置）；
         diff 内新增该配置时标注 executor_register；cron 留空，后续由 xxljob_check.py 从 PRE 平台拉取存量任务自动补全，未命中时留空由上线负责人在 wiki 补充；
    5. 生成 release_data.json 骨架（含固定"代码上线"条目、manual 类空占位），
       控制台输出 "===== AI 补充提示 =====" 清单。
"""

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

_SCRIPT_DIR = Path(__file__).resolve().parent
_tp_spec = importlib.util.spec_from_file_location(
    "team_profile", _SCRIPT_DIR / "team_profile.py")
team_profile = importlib.util.module_from_spec(_tp_spec)
sys.modules.setdefault("team_profile", team_profile)
_tp_spec.loader.exec_module(team_profile)
PROFILE, PROFILE_WARNINGS = team_profile.load()
team_profile.warn_to_stderr(PROFILE_WARNINGS)

DEFAULT_OUTPUT = "release_data.json"
# 差异比对的默认目标分支；其他团队主干可能叫 main/develop，改 team_profile 即可
DEFAULT_TARGET = PROFILE["repo"]["default_target"]

GIT_ILLEGAL_CHARS = set("~^:?*[")
# 从工程配置文件里反查 XXL-JOB 执行器 app-name 的键名
XXLJOB_APP_NAME_KEY = PROFILE["repo"]["xxljob_app_name_key"]
BOOTSTRAP_NAMESPACES_KEY = "apollo.bootstrap.namespaces"

VALUE_RE = re.compile(r'@Value\(\s*"\$\{([^"]+?)\}"\s*\)')
GETPROP_RE = re.compile(r'getProperty\(\s*"([^"]*)"')
JOBHANDLER_RE = re.compile(r'@JobHandler\(\s*"([^"]+)"\s*\)')
YML_KEY_RE = re.compile(r"^(\s*)([A-Za-z0-9_.\-]+)\s*:\s*(.*)$")
ENABLE_APOLLO_RE = re.compile(
    r'@EnableApolloConfig\(\s*(?:value\s*=\s*)?(?:"([^"]+)"|\{([^}]*)\})')
TABLE_RE = re.compile(r'@Table\(\s*name\s*=\s*"([^"]+)"')
COLUMN_RE = re.compile(r'@Column\(\s*name\s*=\s*"([^"]+)"')
TRANSIENT_RE = re.compile(r'@Transient\b')
ID_RE = re.compile(r'@Id\b')
# 必须要求显式访问修饰符且排除关键字：`return motBusinessMessageId;`、
# `public Long getId() {`、`private static final long serialVersionUID = 1L;` 都不该命中
FIELD_DECL_RE = re.compile(
    r'^\s*(?:private|protected|public)\s+'
    r'(?!(?:static|final|transient|abstract|native|class|interface|enum|void|'
    r'return|new|if|for|while|throw|super|this)\b)'
    r'([\w$.]+(?:\s*<[^>]*>)?(?:\[\])*)\s+'
    r'([A-Za-z_$][\w$]*)\s*(?:=[^;]*)?;')

NEW_TABLE = "新增表"
CHANGED_TABLE = "改表新增列"
DEFAULT_SCHEMA = "public"


# ─────────────────────────────────────────────
# 入参校验
# ─────────────────────────────────────────────

def _validate_branch_name(value: str, label: str) -> List[str]:
    if any(ch.isspace() or ch in GIT_ILLEGAL_CHARS for ch in value):
        return [f"{label} 含空白或 git 非法字符（~ ^ : ? * [）: {value!r}"]
    return []


def validate_args(args) -> List[str]:
    """收集全部入参错误后一次性返回，调用方统一输出并退出。"""
    errors: List[str] = []
    if args.source is None or not str(args.source).strip():
        errors.append("--source 必填（需求分支名）")
    else:
        errors.extend(_validate_branch_name(str(args.source), "--source"))
    if args.target is not None:
        if not str(args.target).strip():
            errors.append("--target 不能为空")
        else:
            errors.extend(_validate_branch_name(str(args.target), "--target"))
    if args.source and args.target and str(args.source).strip() == str(args.target).strip():
        errors.append("--source 与 --target 不能相同")
    if args.output is not None and not str(args.output).strip():
        errors.append("--output 不能为空")
    return errors


# ─────────────────────────────────────────────
# 本地 git 仓库访问（runner 可注入以便测试）
# ─────────────────────────────────────────────

class GitRepo:
    """本地 git 仓库只读操作；命令经 runner 执行，测试以替身注入。"""

    def __init__(self, cwd: Path, runner: Optional[Callable] = None):
        self.cwd = Path(cwd)
        self.runner = runner or self._run
        # (机器可读原因, 告警原文)；只打 stderr 的话跑完就没了，还要留给 checks.collect
        self.warnings: List[Tuple[str, str]] = []

    def _run(self, args: List[str]) -> subprocess.CompletedProcess:
        return subprocess.run(["git"] + args, cwd=self.cwd,
                              capture_output=True, text=True)

    def is_repo(self) -> bool:
        return self.runner(["rev-parse", "--is-inside-work-tree"]).returncode == 0

    def worktree_clean(self) -> bool:
        result = self.runner(["status", "--porcelain"])
        return result.returncode == 0 and not result.stdout.strip()

    def rev_exists(self, ref: str) -> bool:
        return self.runner(["rev-parse", "--verify", "--quiet", ref]).returncode == 0

    def resolve(self, branch: str) -> Optional[str]:
        """解析分支为可用 ref：带 origin/ 前缀直接校验；否则远端优先、本地回退。"""
        if branch.startswith("origin/"):
            return branch if self.rev_exists(branch) else None
        if self.rev_exists(f"origin/{branch}"):
            return f"origin/{branch}"
        if self.rev_exists(branch):
            return branch
        return None

    def fetch(self) -> bool:
        return self.runner(["fetch", "origin"]).returncode == 0

    def name_status(self, base: str, head: str) -> List[Tuple[str, str, str]]:
        """返回 (状态, 旧路径, 新路径) 列表；rename 为两段路径，其余旧=新。"""
        result = self.runner(["diff", "--name-status", base, head])
        if result.returncode != 0:
            print(f"Error: git diff --name-status 失败：{result.stderr.strip()[:300]}",
                  file=sys.stderr)
            sys.exit(1)
        entries: List[Tuple[str, str, str]] = []
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            status = parts[0]
            if status.startswith("R") and len(parts) >= 3:
                entries.append((status, parts[1], parts[2]))
            else:
                entries.append((status, parts[1], parts[1]))
        return entries

    def file_diff(self, base: str, head: str, path: str) -> str:
        result = self.runner(["diff", base, head, "--", path])
        return result.stdout if result.returncode == 0 else ""

    def show(self, ref: str, path: str) -> str:
        result = self.runner(["show", f"{ref}:{path}"])
        return result.stdout if result.returncode == 0 else ""

    def preflight(self, source: str, target: str) -> Tuple[List[str], Optional[str], Optional[str]]:
        """环境检查，返回 (错误列表, 解析后的 base, 解析后的 head)。"""
        errors: List[str] = []
        if not self.is_repo():
            errors.append(f"{self.cwd} 不是 git 仓库，请在工程根目录运行")
            return errors, None, None
        if not self.worktree_clean():
            text = "工作区存在未提交改动；分支间 diff 不受影响，未提交改动不会纳入分析"
            print(f"Warning: {text}", file=sys.stderr)
            self.warnings.append(("dirty_worktree", text))
        if not self.fetch():
            text = "git fetch origin 失败（可能离线），将使用本地已有的远端引用"
            print(f"Warning: {text}", file=sys.stderr)
            self.warnings.append(("fetch_failed", text))
        base = self.resolve(target)
        if base is None:
            errors.append(f"目标分支无法解析：{target!r}（远端与本地均不存在）")
        head = self.resolve(source)
        if head is None:
            errors.append(f"需求分支无法解析：{source!r}（远端与本地均不存在）")
        if base and head and base == head:
            errors.append(f"两分支解析到同一 ref：{base}")
        return errors, base, head


def build_diffs(repo: GitRepo, base: str, head: str) -> List[dict]:
    """由 name-status 与逐文件 diff 构造统一差异列表（结构与原 GitLab diff 一致）。

    新增文件的完整 + 行差异由 git diff 直接给出；为空时经
    git show <head>:<path> 拉全文补齐，保证提取器按统一的 + 行扫描。
    """
    diffs: List[dict] = []
    for status, old_path, new_path in repo.name_status(base, head):
        deleted = status.startswith("D")
        entry = {
            "old_path": old_path,
            "new_path": new_path,
            "new_file": status.startswith("A"),
            "deleted_file": deleted,
        }
        if not deleted:
            text = repo.file_diff(base, head, new_path)
            if entry["new_file"] and not text.strip():
                content = repo.show(head, new_path)
                lines = content.splitlines()
                text = "\n".join(f"+{line}" for line in lines)
                if content.endswith("\n") and lines:
                    text += "\n"
            entry["diff"] = text
        diffs.append(entry)
    return diffs


# ─────────────────────────────────────────────
# diff 文本工具
# ─────────────────────────────────────────────

def added_lines(diff_text: str) -> List[str]:
    """提取统一差异中的新增行（'+' 前缀，去掉 '+++' 头）。"""
    result = []
    for line in diff_text.splitlines():
        if line.startswith("+++"):
            continue
        if line.startswith("+"):
            result.append(line[1:])
    return result


def removed_lines(diff_text: str) -> List[str]:
    """提取统一差异中的删除行（'-' 前缀，去掉 '---' 头）。"""
    result = []
    for line in diff_text.splitlines():
        if line.startswith("---"):
            continue
        if line.startswith("-"):
            result.append(line[1:])
    return result


def reconstruct_views(diff_text: str) -> Tuple[str, str]:
    """由 patch 重建 (旧文件视图, 新文件视图)：上下文行两侧共享，- 行只进旧视图，+ 行只进新视图。"""
    old_lines: List[str] = []
    new_lines: List[str] = []
    for line in diff_text.splitlines():
        if line.startswith("@@") or line.startswith("---") or line.startswith("+++"):
            continue
        if line.startswith("+"):
            new_lines.append(line[1:])
        elif line.startswith("-"):
            old_lines.append(line[1:])
        else:
            content = line[1:] if line.startswith(" ") else line
            old_lines.append(content)
            new_lines.append(content)
    return "\n".join(old_lines), "\n".join(new_lines)


# ─────────────────────────────────────────────
# 数据库表结构提取（JPA Entity 反查）
# ─────────────────────────────────────────────
#
# 为什么不再扫描 *.sql：团队不在仓库里维护建表脚本，上线 DDL 由 Entity 变更反推后
# 交 PRE 库元数据核对（db_schema_check.py 经 DBServe 只读通道）。扫描 .sql 只能命中
# 极少数仓库，且命中时也无法保证与真实库结构一致——这段 SQL 要拿到生产执行，
# `character varying(255)` 与实际 `(256)` 之差就是生产事故，所以本阶段只产
# 「哪些表哪些列变了」的骨架，PG 类型一律留空由 PRE 库回填。

def snake_case(name: str) -> str:
    """JPA 隐式命名策略：驼峰字段名转下划线列名（字段无 @Column 时的映射约定）。"""
    out = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    out = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", "_", out)
    return out.lower()


def _split_table_name(raw: str) -> Tuple[str, str]:
    """`public.job_direction_recommend` → ("public", "job_direction_recommend")。"""
    schema, _, table = raw.strip().rpartition(".")
    return (schema or DEFAULT_SCHEMA), table


def _annotations_above(lines: List[str], idx: int) -> List[str]:
    """取 idx 行上方紧邻的注解行（遇注释、空行或代码即停）。"""
    out: List[str] = []
    j = idx - 1
    while j >= 0:
        s = lines[j].strip()
        if s.startswith("@") and not s.startswith(("//", "/*")):
            out.append(s)
            j -= 1
            continue
        break
    return out


def parse_entity(source: str) -> Optional[dict]:
    """解析 JPA Entity 源码，返回 {"schema","table","fields"}；无 @Table 即非实体，返回 None。

    字段按声明顺序收录：列名取 @Column(name=)，缺省按 snake_case(字段名)；
    注释取字段 Javadoc 首行；@Id 标记主键；static/final/@Transient 字段不是列。
    """
    m = TABLE_RE.search(source)
    if not m:
        return None
    schema, table = _split_table_name(m.group(1))
    lines = source.splitlines()
    fields: List[dict] = []
    for idx, line in enumerate(lines):
        fm = FIELD_DECL_RE.match(line)
        if not fm:
            continue
        annos = _annotations_above(lines, idx)
        if any(TRANSIENT_RE.search(a) for a in annos):
            continue
        column = None
        for anno in annos:
            cm = COLUMN_RE.search(anno)
            if cm:
                column = cm.group(1)
        fields.append({
            "name": column or snake_case(fm.group(2)),
            "java_type": fm.group(1),
            "comment": _comment_first_line(lines, idx),
            "primary_key": any(ID_RE.search(a) for a in annos),
        })
    return {"schema": schema, "table": table, "fields": fields}


def _field_decl_after(lines: List[str], idx: int, tail: str = ""):
    """从 @Column 所在行向后锚定字段声明：先看同行尾部，再跳过空行与注解行。

    必须锚定字段声明而非裸搜列名——getter Javadoc 里的
    `@return open_recommend_status - ...` 与 @Column 声明同列名，裸搜会双命中。
    """
    if tail:
        decl = FIELD_DECL_RE.match(tail)
        if decl:
            return decl
    for j in range(idx + 1, len(lines)):
        s = lines[j].strip()
        if not s or s.startswith("@"):
            continue
        return FIELD_DECL_RE.match(lines[j])
    return None


def added_columns(plus: List[str], minus: List[str]) -> List[dict]:
    """改表场景：从 + 行里锚定真新增的列。

    同时出现在 - 行的列名是「字段挪了位置」而非新增（实测 JobDirectionPreference 的
    order_tag 就是这种），必须排除，否则 11 列会数成 12 列；
    仅出现在 - 行的列是删列，不生成 DDL（生产删列有风险，交人工判断）。
    """
    removed = {m.group(1) for line in minus for m in [COLUMN_RE.search(line)] if m}
    out: List[dict] = []
    seen: set = set()
    for idx, line in enumerate(plus):
        m = COLUMN_RE.search(line)
        if not m:
            continue
        column = m.group(1)
        if column in removed or column in seen:
            continue
        decl = _field_decl_after(plus, idx, line[m.end():])
        if decl is None:
            continue
        seen.add(column)
        out.append({"name": column, "java_type": decl.group(1),
                    "comment": _comment_first_line(plus, idx),
                    "primary_key": False})
    return out


def extract_db_tables(diffs: List[dict],
                      read_source: Optional[Callable[[str], str]] = None
                      ) -> Tuple[List[dict], List[str]]:
    """提取数据库表结构变更骨架与待人工确认清单。返回 (tables, pending)。

    - 新增 Entity 文件 → 新增表，收录全部实例字段（建表要建全列）；
    - 修改型 Entity → 改表新增列，只认 @Column 锚定的新增字段（保守：
      没有 @Column 的新字段可能是 @Transient 或漏写注解，交人工判断）；
    - @Table 通常不在修改文件的 hunk 内，经 read_source 读源分支全文补判；
      读不到就写 pending 交人工，绝不猜表名；源码可读但无 @Table（如 MyBatis
      Example 类）则静默跳过，不制造噪声。
    """
    source_of = _make_source_reader(read_source)
    tables: List[dict] = []
    pending: List[str] = []
    seen: set = set()
    for d in diffs:
        if d.get("deleted_file"):
            continue
        path = d.get("new_path", "")
        if not path.endswith(".java"):
            continue
        diff_text = d.get("diff", "")
        plus = added_lines(diff_text)
        if d.get("new_file"):
            entity = parse_entity("\n".join(plus))
            if entity is None:
                continue
            columns = entity["fields"]
            change_type = NEW_TABLE
        else:
            columns = added_columns(plus, removed_lines(diff_text))
            if not columns:
                continue
            source = source_of(path)
            if not source.strip():
                pending.append(
                    f"{path}: 新增 @Column 字段但读不到 @Table 声明（git show 失败？），"
                    "未纳入数据库变更，需人工核对")
                continue
            entity = parse_entity(source)
            if entity is None:
                continue
            change_type = CHANGED_TABLE
        key = (entity["schema"], entity["table"])
        if key in seen:
            continue
        seen.add(key)
        tables.append({"table": entity["table"], "schema": entity["schema"],
                       "change_type": change_type,
                       "source_entity": class_from_path(path),
                       "columns": columns})
    return tables, pending


# ─────────────────────────────────────────────
# Apollo 配置提取
# ─────────────────────────────────────────────

def _is_application_config_file(path: str) -> bool:
    name = Path(path).name
    return bool(re.match(r"^application([-.].*)?\.(yml|yaml|properties)$", name))


def _is_config_file(path: str) -> bool:
    return Path(path).suffix in (".yml", ".yaml", ".properties")


def _strip_yml_comment(value: str) -> str:
    """剥离 yml 行内注释：未加引号的值中，前置空白的 # 起为注释；引号内的 # 保留。"""
    quote = value[:1] if value[:1] in ("'", '"') else None
    if quote:
        end = value.find(quote, 1)
        return value[1:end] if end > 0 else value.strip(quote)
    m = re.search(r"\s#", value)
    if m:
        value = value[:m.start()]
    return value.strip()


def extract_config_keys(lines: List[str], is_properties: bool) -> List[Tuple[str, str]]:
    """从新增行提取配置 key：properties 为 key=value；yml 按缩进栈还原点分路径，仅取有值的叶子。"""
    result: List[Tuple[str, str]] = []
    if is_properties:
        for line in lines:
            stripped = line.strip()
            if not stripped or stripped.startswith("#") or "=" not in stripped:
                continue
            key, _, value = stripped.partition("=")
            key = key.strip()
            if key:
                result.append((key, value.strip().strip("'\"")))
        return result
    stack: List[Tuple[int, str]] = []  # (缩进, key)
    for line in lines:
        if not line.strip() or line.strip().startswith("#") or line.strip().startswith("-"):
            continue
        m = YML_KEY_RE.match(line)
        if not m:
            continue
        indent, key, value = len(m.group(1)), m.group(2), _strip_yml_comment(m.group(3).strip())
        while stack and stack[-1][0] >= indent:
            stack.pop()
        full_key = ".".join([k for _, k in stack] + [key])
        if value:
            result.append((full_key, value))
        else:
            stack.append((indent, key))
    return result


def _app_id_from_yml(text: str) -> Optional[str]:
    """从 yml 文本提取顶层 app.id（Apollo appId 的常见声明位置）。"""
    in_app = False
    for line in text.splitlines():
        if re.match(r"^app:\s*$", line):
            in_app = True
            continue
        if in_app:
            m = re.match(r"^\s+id:\s*(\S+)\s*$", line)
            if m:
                return m.group(1).strip("'\"")
            if line.strip() and not line[0].isspace():
                in_app = False
    return None


def resolve_project_name(cwd: Path) -> str:
    """项目（部署）名：settings.gradle 的 rootProject.name，兜底仓库目录名。
    与 Apollo appId（resolve_service_name）区分：执行表/回滚表资源名称用项目名。"""
    for settings in (cwd / "settings.gradle", cwd / "settings.gradle.kts"):
        if not settings.exists():
            continue
        for line in settings.read_text(encoding="utf-8", errors="ignore").splitlines():
            match = re.search(r"rootProject\.name\s*=\s*['\"]([^'\"]+)['\"]", line)
            if match:
                return match.group(1)
    return cwd.name


LOG4J2_LOGPATH_RE = re.compile(r'<property\s+name="logPath"\s*>([^<]+)</property>', re.IGNORECASE)


def _logpath_app_name(text: str) -> str:
    """log4j2.xml 的 logPath（/data/logs/<app>）末段即部署 app_name；含 ${} 变量返回空串。"""
    m = LOG4J2_LOGPATH_RE.search(text)
    if not m:
        return ""
    raw = m.group(1).strip()
    if not raw or "${" in raw:
        return ""
    return raw.rstrip("/").rsplit("/", 1)[-1].strip()


def resolve_deploy_app_name(cwd: Path) -> str:
    """部署 app_name（kibana 日志 index 后缀 / grafana var-app_name）：取 log4j2.xml 的
    logPath 末段。多环境时 prodDocker 优先；排除 out/build/target 编译产物与 test 目录。
    与工程名（resolve_project_name）、Apollo appId（resolve_service_name）相互独立——
    部署名常含业务线中缀（与工程名可能不同，如 java-a-jobhunt-hero 的部署名以 log4j2.xml 实测为准），不可字符串推导。"""
    skip_parts = {"out", "build", "target", ".git", "node_modules", "test", "tests"}

    def viable(p: Path) -> bool:
        return p.is_file() and not (skip_parts & set(p.relative_to(cwd).parts))

    log_glob = PROFILE["repo"]["log_config_glob"]
    prod_keyword = PROFILE["repo"]["prod_env_keyword"].lower()
    files = [p for p in cwd.glob(log_glob) if viable(p)]
    env_files = [p for p in files if "env" in p.relative_to(cwd).parts]
    ordered = ([p for p in env_files if prod_keyword in str(p.relative_to(cwd)).lower()]
               + [p for p in env_files if prod_keyword not in str(p.relative_to(cwd)).lower()]
               + [p for p in files if p not in env_files])
    for f in ordered:
        name = _logpath_app_name(f.read_text(encoding="utf-8", errors="ignore"))
        if name:
            return name
    return ""


def resolve_service_name(cwd: Path) -> str:
    """服务名（Apollo app.id）：优先仓库 META-INF/app.properties 的 app.id，
    其次多环境目录 yml 的顶层 app.id（Gradle 工程常见布局），再其次
    settings.gradle 的 rootProject.name，均取不到回退本地仓库短名。"""
    for f in sorted(cwd.glob(PROFILE["repo"]["app_properties_glob"])):
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith("app.id="):
                value = line.split("=", 1)[1].strip()
                if value:
                    return value
    env_ymls = sorted(cwd.glob("**/env/**/application*.yml")) + \
        sorted(cwd.glob("**/env/**/application*.yaml"))
    for f in env_ymls:
        if f.is_file():
            value = _app_id_from_yml(f.read_text(encoding="utf-8", errors="ignore"))
            if value:
                return value
    for settings in (cwd / "settings.gradle", cwd / "settings.gradle.kts"):
        if not settings.exists():
            continue
        for line in settings.read_text(encoding="utf-8", errors="ignore").splitlines():
            match = re.search(r"rootProject\.name\s*=\s*['\"]([^'\"]+)['\"]", line)
            if match:
                return match.group(1)
    return cwd.name


def _file_declared_namespace(new_view: str) -> Tuple[Optional[str], bool]:
    """从文件新视图解析类级 @EnableApolloConfig 声明（类注解通常不在 + 行内，需看全文）。

    返回 (namespace 或 None, 是否多值声明)。方法级的 @ApolloConfigChangeListener
    只是变更监听，不影响字段 @Value 的注入来源，不参与归属判定。
    """
    for line in new_view.splitlines():
        m = ENABLE_APOLLO_RE.search(line)
        if not m:
            continue
        if m.group(1):
            return m.group(1), False
        values = [v.strip().strip("'\"") for v in m.group(2).split(",") if v.strip()]
        if len(values) == 1:
            return values[0], False
        return None, bool(values)
    return None, False


def _scan_config_refs(lines: List[str]) -> List[Tuple[str, str, str, bool]]:
    """从一组代码行提取 (key, default_value, 原始行, 是否动态拼接)。"""
    refs: List[Tuple[str, str, str, bool]] = []
    for line in lines:
        for m in VALUE_RE.finditer(line):
            raw_key = m.group(1)
            if "${" in raw_key:
                refs.append((raw_key, "", line, True))
                continue
            # 拆分 key:default（如 ${quick.push.auth.expire.days:7}）
            parts = raw_key.split(":", 1)
            key = parts[0].strip()
            default_value = parts[1].strip() if len(parts) > 1 else ""
            if key:
                refs.append((key, default_value, line, False))
        for m in GETPROP_RE.finditer(line):
            key = m.group(1)
            rest = line[m.end():]
            close = rest.find(")")
            dynamic = close == -1 or "+" in rest[:close]
            if key:
                refs.append((key, "", line, dynamic))  # getProperty 没有默认值语法
    return refs


def _comment_first_line(lines: List[str], idx: int) -> str:
    """取 idx 行上方紧邻注释块的首行正文；无注释则返回空串。

    向上跳过空行与其他注解行（如 @ApiModelProperty），支持 /** 块注释与 // 行注释；
    多行块注释取起始行正文，起始行为空标记时取下一行。
    """
    j = idx - 1
    while j >= 0:
        s = lines[j].strip()
        if not s or (s.startswith("@") and not s.startswith(("//", "/*"))):
            j -= 1
            continue
        break
    if j < 0:
        return ""
    tail = lines[j].strip()
    if tail.startswith("//"):
        return tail.lstrip("/").strip()
    if not tail.endswith("*/"):
        return ""  # 上一行是字段声明等普通代码，无注释
    start = j
    while start >= 0 and not lines[start].strip().startswith("/*"):
        start -= 1
    if start < 0:
        return ""
    inner = lines[start].strip()[2:]
    if inner.endswith("*/"):
        inner = inner[:-2]
    # 剥掉 Javadoc 的 * 前缀；/** 单独起行时剩下纯 *，归为空后取下一行
    inner = inner.lstrip("*").strip()
    if inner:
        return inner
    if start + 1 <= j:
        return lines[start + 1].strip().lstrip("*").strip()
    return ""


def extract_config_descs(source: str) -> Dict[str, str]:
    """扫描 Java 源码，返回 {配置 key: @Value 上方注释首行}。

    团队约定在 @Value 字段上方写 Javadoc 说明用途，据此自动填充配置表的
    「说明」列；动态拼接（${ 嵌套）的 key 不参与。同 key 多处声明取首处。
    """
    lines = source.splitlines()
    descs: Dict[str, str] = {}
    for idx, line in enumerate(lines):
        for m in VALUE_RE.finditer(line):
            raw_key = m.group(1)
            if "${" in raw_key:
                continue
            key = raw_key.split(":", 1)[0].strip()
            if not key or key in descs:
                continue
            desc = _comment_first_line(lines, idx)
            if desc:
                descs[key] = desc
    return descs


def extract_job_descs(source: str) -> Dict[str, str]:
    """扫描 Java 源码，返回 {任务名 handler: @JobHandler 上方类注释首行}。

    任务类上方的 Javadoc 首行就是业务用途（@Slf4j / @Component 等注解会被跳过），
    据此自动填充定时任务表的「用途」列。
    """
    lines = source.splitlines()
    descs: Dict[str, str] = {}
    for idx, line in enumerate(lines):
        m = JOBHANDLER_RE.search(line)
        if not m:
            continue
        handler = m.group(1).strip()
        if not handler or handler in descs:
            continue
        desc = _comment_first_line(lines, idx)
        if desc:
            descs[handler] = desc
    return descs


def _make_source_reader(read_source: Optional[Callable[[str], str]]):
    """返回带缓存的源分支全文读取器；read_source 缺省或抛异常时降级为空串。"""
    cache: Dict[str, str] = {}

    def source_of(path: str) -> str:
        if path not in cache:
            text = ""
            if read_source is not None:
                try:
                    text = read_source(path) or ""
                except Exception:
                    text = ""
            cache[path] = text
        return cache[path]

    return source_of


def extract_apollo(diffs: List[dict], service_name: str,
                   read_source: Optional[Callable[[str], str]] = None
                   ) -> Tuple[List[dict], List[str]]:
    """提取 Apollo 配置项与待人工确认清单。返回 (items, pending)。

    同时扫描 + 行与 - 行的配置引用：
    - 仅 + 行出现 → 新增（action=新增）；
    - - 与 + 行均出现 → 推测修改（action=推测修改），变更依据为旧/新引用行，
      需保留基线不臆断改值，风险由备注列与 report.py 汇总；
    - 仅 - 行出现 → 清理候选（action=清理候选），代码已不再引用，仅提示。

    namespace 归属按类级 @EnableApolloConfig 声明推断；修改文件的类注解通常不在
    diff hunk 内，传入 read_source 时会读源分支全文补判（仅对含配置引用的 .java）。
    """
    added: Dict[str, dict] = {}
    removed: Dict[str, dict] = {}
    pending: List[str] = []
    source_of = _make_source_reader(read_source)

    def descs_of(path: str, plus: List[str]) -> Dict[str, str]:
        """配置 key → 用途说明；优先源分支全文，读不到时回退新增行序列。"""
        return extract_config_descs(source_of(path) or "\n".join(plus))

    for d in diffs:
        if d.get("deleted_file"):
            continue
        path = d.get("new_path", "")
        diff_text = d.get("diff", "")
        plus = added_lines(diff_text)
        minus = removed_lines(diff_text)

        declared_ns, multi_ns = (None, False)
        is_java = path.endswith(".java")
        if is_java:
            _, new_view = reconstruct_views(diff_text)
            declared_ns, multi_ns = _file_declared_namespace(new_view)
            # 修改文件的类级注解不在 hunk 内：含配置引用时读源分支全文补判
            has_config_ref = any(VALUE_RE.search(l) or GETPROP_RE.search(l)
                                 for l in plus + minus)
            if (declared_ns is None and not multi_ns and has_config_ref
                    and not d.get("new_file") and read_source is not None):
                declared_ns, multi_ns = _file_declared_namespace(source_of(path))

        def ns_of() -> Tuple[str, Optional[str]]:
            """当前文件的 namespace 归属与多值声明备注。"""
            if multi_ns:
                return "application", (f"{path} 的 @EnableApolloConfig 声明了多个命名空间，"
                                       "归属无法判定，待人工确认")
            return declared_ns or "application", None

        if _is_application_config_file(path):
            ns, _ = ns_of()
            for key, value in extract_config_keys(plus, path.endswith(".properties")):
                if key not in added:
                    added[key] = {"ns": ns, "value": value, "path": path, "line": "",
                                  "desc": ""}
                if key == BOOTSTRAP_NAMESPACES_KEY:
                    for ns_ref in value.split(","):
                        ns_ref = ns_ref.strip()
                        if ns_ref and ns_ref != "application":
                            pending.append(
                                f"{BOOTSTRAP_NAMESPACES_KEY} 新增引用 namespace「{ns_ref}」，"
                                f"请确认该 namespace 已在 Apollo 创建并配置")
            continue

        if not is_java:
            continue

        descs = descs_of(path, plus)
        for key, default_value, line, dynamic in _scan_config_refs(plus):
            if dynamic:
                pending.append(f"{path} 中配置 key 疑似动态拼接（{key}），待人工确认")
                if key not in added:
                    ns, note = ns_of()
                    if note:
                        pending.append(note)
                    added[key] = {"ns": ns, "value": default_value, "path": path,
                                  "line": line.strip(), "note": "待人工确认",
                                  "desc": descs.get(key, "")}
                continue
            if key not in added:
                ns, note = ns_of()
                if note:
                    pending.append(note)
                added[key] = {"ns": ns, "value": default_value, "path": path,
                              "line": line.strip(), "note": note,
                              "desc": descs.get(key, "")}
        for key, default_value, line, dynamic in _scan_config_refs(minus):
            if dynamic or key in removed:
                continue
            removed[key] = {"path": path, "line": line.strip()}

    items: List[dict] = []
    for key, info in added.items():
        # target_value 基线取代码默认值；apollo_check.py 命中平台后会用平台真值覆盖
        item = {"namespace": info["ns"], "key": key, "desc": info.get("desc", ""),
                "default_value": info["value"], "target_value": info["value"]}
        if info.get("note"):
            item["note"] = info["note"]
        if key in removed:
            item["action"] = "推测修改"
            item["change_evidence"] = (f"{removed[key]['line']} → {info['line']}"
                                       if info["line"] else removed[key]["line"])
        else:
            item["action"] = "新增"
        items.append(item)
    for key, info in removed.items():
        if key in added:
            continue
        items.append({
            "namespace": "application", "key": key, "action": "清理候选",
            "desc": "", "default_value": "", "target_value": "",
            "change_evidence": f"代码引用已删除：{info['line']}",
            "note": "代码不再引用该配置，请确认平台侧是否可下线（原归属未知，下线前核实）",
        })
    return items, pending


# ─────────────────────────────────────────────
# 上游依赖提取（pom.xml）
# ─────────────────────────────────────────────

def read_project_group_id(cwd: Path) -> Optional[str]:
    """读取根 pom.xml 的 groupId（无则取 parent 的），用于排除本工程坐标。"""
    pom = cwd / "pom.xml"
    if not pom.is_file():
        return None
    try:
        root = ET.fromstring(pom.read_text(encoding="utf-8"))
    except ET.ParseError:
        return None

    def local(tag: str) -> str:
        return tag.rsplit("}", 1)[-1]

    def find_text(elem, name: str) -> Optional[str]:
        for child in elem:
            if local(child.tag) == name and child.text:
                return child.text.strip()
        return None

    group = find_text(root, "groupId")
    if group:
        return group
    parent = next((c for c in root if local(c.tag) == "parent"), None)
    return find_text(parent, "groupId") if parent is not None else None


def parse_pom_deps(text: str) -> Dict[Tuple[Optional[str], str], str]:
    """就近扫描 <version> 行，向上关联同一 <dependency> 块的 artifactId/groupId。

    diff 重建视图只覆盖变更 hunk，块边界可能不完整，因此不用整块正则而用就近关联。
    """
    deps: Dict[Tuple[Optional[str], str], str] = {}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = re.search(r"<version>([^<]+)</version>", line)
        if not m:
            continue
        version = m.group(1).strip()
        group = artifact = None
        for j in range(i - 1, max(i - 11, -1), -1):
            if "</dependency>" in lines[j] or "<dependency>" in lines[j]:
                break
            if artifact is None:
                am = re.search(r"<artifactId>([^<]+)</artifactId>", lines[j])
                if am:
                    artifact = am.group(1).strip()
            if group is None:
                gm = re.search(r"<groupId>([^<]+)</groupId>", lines[j])
                if gm:
                    group = gm.group(1).strip()
            if artifact and group:
                break
        if artifact:
            deps[(group, artifact)] = version
    return deps


def extract_deps(diffs: List[dict], project_group_id: Optional[str]) -> List[dict]:
    """提取他服务 *-api 依赖的新增/版本升级（对比 patch 重建的新旧视图）。"""
    deps: List[dict] = []
    seen = set()
    for d in diffs:
        if d.get("deleted_file") or Path(d.get("new_path", "")).name != "pom.xml":
            continue
        old_text, new_text = reconstruct_views(d.get("diff", ""))
        old_deps = parse_pom_deps(old_text)
        for (group, artifact), version in parse_pom_deps(new_text).items():
            if not artifact.endswith(PROFILE["repo"]["api_artifact_suffix"]):
                continue
            if project_group_id and group == project_group_id:
                continue
            old_version = old_deps.get((group, artifact))
            if old_version == version:
                continue
            mark = (group, artifact, old_version or "", version)
            if mark in seen:
                continue
            seen.add(mark)
            deps.append({"group_id": group or "", "artifact_id": artifact,
                         "old": old_version or "", "new": version})
    return deps


# ─────────────────────────────────────────────
# XXL-JOB 定时任务提取
# ─────────────────────────────────────────────

def class_from_path(path: str) -> str:
    """由文件路径推导全限定类名：取 src/main/java/ 之后的路径。"""
    marker = "src/main/java/"
    idx = path.find(marker)
    if idx >= 0:
        rel = path[idx + len(marker):]
    else:
        idx = path.rfind("/java/")
        rel = path[idx + len("/java/"):] if idx >= 0 else Path(path).name
    if rel.endswith(".java"):
        rel = rel[: -len(".java")]
    return rel.replace("/", ".")


def _find_local_xxljob_app_name(cwd: Path) -> str:
    """本地回退查找执行器 app-name：标准 resources 目录优先，其次多环境目录（如 Gradle 工程 env/<profile>/，prod 优先）。"""
    standard = ("**/src/main/resources/application*.yml", "**/src/main/resources/application*.yaml",
                "**/src/main/resources/application*.properties", "**/src/main/resources/bootstrap*.yml",
                "**/src/main/resources/bootstrap*.yaml", "**/src/main/resources/bootstrap*.properties")
    env_dirs = ("**/env/**/application*.yml", "**/env/**/application*.yaml",
                "**/env/**/application*.properties")

    def app_name_in(files):
        for f in files:
            lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
            for key, value in extract_config_keys(lines, f.suffix == ".properties"):
                if key == XXLJOB_APP_NAME_KEY and value:
                    return value
        return ""

    value = app_name_in(sorted({p for pattern in standard for p in cwd.glob(pattern) if p.is_file()}))
    if value:
        return value
    # 用相对路径过滤，避免仓库外的临时目录名（如测试目录）误伤；同样先按目录名兜底排除 test
    env_files = sorted({p for pattern in env_dirs for p in cwd.glob(pattern)
                        if p.is_file() and "test" not in str(p.relative_to(cwd)).lower()})
    return app_name_in([f for f in env_files if "prod" in str(f.relative_to(cwd)).lower()] +
                       [f for f in env_files if "prod" not in str(f.relative_to(cwd)).lower()])


def find_xxljob_app_name(diffs: List[dict], cwd: Path) -> Tuple[str, bool]:
    """返回 (执行器 app-name, executor_register)。

    diff 新增 zhaopin.xxljob.app-name 配置 → 视为首次接入调度，标注执行器需注册；
    否则回退本地工程配置读取。
    """
    for d in diffs:
        if d.get("deleted_file") or not _is_config_file(d.get("new_path", "")):
            continue
        added = added_lines(d.get("diff", ""))
        for key, value in extract_config_keys(added, d.get("new_path", "").endswith(".properties")):
            if key == XXLJOB_APP_NAME_KEY and value:
                return value, True
    local_value = _find_local_xxljob_app_name(cwd)
    return local_value, False


def extract_jobs(diffs: List[dict], app_name: str, executor_register: bool,
                 read_source: Optional[Callable[[str], str]] = None) -> List[dict]:
    """新增行 @JobHandler("任务名") → 任务名 + 所在类 + 用途说明。

    cron 留空，后续由 xxljob_check.py 从 PRE 平台拉取存量任务自动补全；
    desc（用途）取 @JobHandler 上方类 Javadoc 首行，优先读源分支全文，
    读不到时回退新增行序列（新建任务类的注释通常同为 + 行）。
    """
    jobs: List[dict] = []
    seen = set()
    source_of = _make_source_reader(read_source)
    for d in diffs:
        if d.get("deleted_file") or not d.get("new_path", "").endswith(".java"):
            continue
        path = d.get("new_path", "")
        plus = added_lines(d.get("diff", ""))
        descs: Optional[Dict[str, str]] = None
        for line in plus:
            m = JOBHANDLER_RE.search(line)
            if not m:
                continue
            handler = m.group(1)
            mark = (handler, path)
            if mark in seen:
                continue
            seen.add(mark)
            if descs is None:
                descs = extract_job_descs(source_of(path) or "\n".join(plus))
            jobs.append({"handler": handler, "class": class_from_path(path),
                         "desc": descs.get(handler, ""),
                         "app_name": app_name, "cron": "",
                         "executor_register": executor_register})
    return jobs


# ─────────────────────────────────────────────
# release_data.json 骨架与 AI 补充提示
# ─────────────────────────────────────────────

def build_release_data(source_branch: str, target_branch: str, project_name: str,
                       app_id: str, db_services: List[dict], services: List[dict],
                       deps: List[dict], jobs: List[dict],
                       deploy_app_name: str = "") -> dict:
    """db_services 与 config services 同构（name/content/…）：content 是规范化 DDL 文本，
    本阶段恒为空串，由 db_schema_check.py 经 DBServe 查 PRE 库回填。"""
    steps: List[dict] = [{"type": "manual", "title": "数据库脚本", "content": "", "source": "user"}]
    if db_services:
        steps.append({"type": "sql", "title": "数据库表结构、基础数据sql",
                      "services": db_services})
    if services:
        steps.append({"type": "config", "title": "阿波罗配置", "services": services})
    if deps:
        steps.append({"type": "dependency", "title": "上游依赖先行上线", "deps": deps})
    if jobs:
        steps.append({"type": "xxljob", "title": "XXL-JOB 定时任务注册", "jobs": jobs})
    steps.append({"type": "fixed", "title": "代码上线"})
    steps.append({"type": "manual", "title": "清洗历史数据", "content": "", "source": "user"})
    ordered = [{"order": order, **step} for order, step in enumerate(steps, 1)]
    title_target = target_branch
    if title_target.startswith("origin/"):
        title_target = title_target[len("origin/"):]
    return {
        "title": f"{title_target} 上线步骤" if title_target else "上线步骤",
        "projects": [{
            "service": project_name,
            "app_id": app_id,
            "deploy_app_name": deploy_app_name,
            "source_branch": source_branch,
            "target_branch": target_branch,
        }],
        "steps": ordered,
    }


def build_check_result(warnings: List[Tuple[str, str]], stats: Dict[str, int]) -> dict:
    """整理为 checks.collect：有降级告警即 partial，否则 ok。

    collect 是链路必经的第一步，数据文件存在即证明它跑过，所以不产出
    not_run/skipped，只区分「干净跑完」与「带告警跑完」。告警必须落盘：fetch 失败
    意味着差异可能漏掉他人已推送的提交，而 report.py 是单独一次运行，看不到
    当时滚过的 stderr——这类上线安全风险不能随控制台消失。
    """
    reasons: List[str] = []
    for reason, _ in warnings:
        if reason not in reasons:
            reasons.append(reason)
    return {
        "status": "partial" if reasons else "ok",
        "reasons": reasons,
        "warnings": [text for _, text in warnings],
        "stats": stats,
    }


def print_ai_hints(data: dict, pending: List[str]):
    config_lines: List[str] = []
    inferred_modify: List[str] = []
    cleanup: List[str] = []
    db_lines: List[str] = []
    jobs: List[dict] = []
    manual_titles: List[str] = []
    for step in data["steps"]:
        if step["type"] == "sql":
            for svc in step.get("services") or []:
                for table in svc.get("tables") or []:
                    db_lines.append(
                        f"{table.get('table')}（{table.get('change_type')}，"
                        f"{len(table.get('columns') or [])} 列，"
                        f"来源 {table.get('source_entity', '未知')}）")
        elif step["type"] == "config":
            for svc in step["services"]:
                for item in svc["items"]:
                    line = f"{svc['name']} | {item['namespace']}:{item['key']}"
                    config_lines.append(line)
                    if item["action"] == "推测修改":
                        inferred_modify.append(f"{line}（依据：{item.get('change_evidence', '')}）")
                    elif item["action"] == "清理候选":
                        cleanup.append(line)
        elif step["type"] == "xxljob":
            jobs.extend(step["jobs"])
        elif step["type"] == "manual":
            manual_titles.append(step["title"])

    print("\n===== AI 补充提示 =====")
    print("[配置语义核对] desc（说明）已取 @Value 上方 Javadoc 首行，target_value（修改值）已填基线"
          "（apollo_check 命中平台后取平台真值，否则取代码默认值）；"
          "缺失的 desc 由 AI 结合代码补写，target_value 保留基线不改写、不提问，"
          "跨环境风险由备注列标注、report.py 汇总给上线负责人：")
    for line in config_lines or ["（无）"]:
        print(f"  - {line}")
    if inferred_modify:
        print("[推测修改项] 以下配置项的代码引用在本次变更中被修改，平台值可能需调整。"
              "保留基线、不得臆断改值，备注列自动标注「代码引用变化，平台值可能需调整」，"
              "由 report.py 汇总给上线负责人在 wiki 定稿：")
        for line in inferred_modify:
            print(f"  - {line}")
    if cleanup:
        print("[清理候选] 以下配置项的代码引用已被删除，留在配置表不删除，"
              "备注列自动标注「代码已不再引用，平台是否下线待确认」，不属于上线必做项：")
        for line in cleanup:
            print(f"  - {line}")
    if config_lines:
        print("[namespace 来源] 以上 namespace 为代码推断值（类级 @EnableApolloConfig）；"
              "经 apollo_check.py 平台核对后以平台实际归属为准，"
              "未核对项由备注列标注来源、report.py 汇总，不提问：")
        for line in config_lines:
            print(f"  - {line}")
    if db_lines:
        print("[数据库变更核对] 以下表结构变更由 JPA Entity 注解反查得到，本 skill 不扫描 .sql 文件；"
              "列的 PG 类型与注释以 PRE 库为准，由 db_schema_check.py 经 DBServe 查 PRE 库回填 DDL，"
              "不按 Java 类型猜 PG 类型；库里查不到的列一律跳过并留缺口，"
              "由 report.py 汇总、上线负责人在 wiki 补充：")
        for line in db_lines:
            print(f"  - {line}")
    print("[零代码改动核对] 不改代码、仅调整配置值的项（开关翻转、白名单增删、阈值调整等）"
          "在 diff 中无痕迹，无法自动提取：不臆造条目、不提问，"
          "report.py 恒列一行自查提示，由上线负责人核对后手工补入配置节。")
    print("[待确认手动项] 以下手动准备项恒保留占位、content 留空"
          "（wiki 渲染为「（内容由上线负责人补充）」）；不得臆造内容，"
          "尤其不得编造含具体 ID 的 SQL，由上线负责人填写：")
    for title in manual_titles:
        print(f"  - {title}")
    print("[待人工确认] 以下条目无法从 diff 确定性判定，保留原样由 report.py 汇总，不提问：")
    for line in pending or ["（无）"]:
        print(f"  - {line}")
    print("[定时任务 cron 待补全] 以下任务的 cron 将由 xxljob_check.py 从 PRE 调度平台拉取存量任务自动补全；平台未命中（新任务）时留空，由 report.py 列出、上线负责人在 wiki 补充：")
    for job in jobs or []:
        print(f"  - {job['handler']}（类：{job['class']}，执行器：{job.get('app_name', '未知')}）")
    if not jobs:
        print("  - （无）")


# ─────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────

def run_collect(repo: GitRepo, args, cwd: Path) -> Tuple[dict, List[str]]:
    """本地 diff 两分支，提取四类准备项，返回 (release_data, 待人工确认清单)。"""
    errors, base, head = repo.preflight(args.source, args.target or DEFAULT_TARGET)
    if errors:
        print("Error: git 环境检查失败：", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        sys.exit(1)

    diffs = build_diffs(repo, base, head)
    read_source = (lambda path: repo.show(head, path))

    service_name = resolve_service_name(cwd)
    project_name = resolve_project_name(cwd)
    deploy_app_name = resolve_deploy_app_name(cwd)
    config_items, pending = extract_apollo(diffs, service_name, read_source=read_source)
    db_tables, db_pending = extract_db_tables(diffs, read_source=read_source)
    pending = db_pending + pending
    services = [{"name": service_name, "items": config_items}] if config_items else []
    # content 留空：类型与注释的权威来源是 PRE 库，由 db_schema_check.py 经 DBServe 回填
    db_services = ([{"name": service_name, "content": "", "tables": db_tables}]
                   if db_tables else [])
    deps = extract_deps(diffs, read_project_group_id(cwd))
    app_name, executor_register = find_xxljob_app_name(diffs, cwd)
    jobs = extract_jobs(diffs, app_name, executor_register, read_source=read_source)
    # 依赖/定时任务标注归属项目，渲染时执行表与回滚表按 service 分节
    for item in deps + jobs:
        item["service"] = project_name

    data = build_release_data(args.source, args.target or DEFAULT_TARGET,
                              project_name, service_name,
                              db_services, services, deps, jobs,
                              deploy_app_name=deploy_app_name)
    data["checks"] = {"collect": build_check_result(repo.warnings, {
        "files": len(diffs), "tables": len(db_tables), "configs": len(config_items),
        "deps": len(deps), "jobs": len(jobs),
    })}
    return data, pending


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="基于本地 git 分支差异提取上线准备项，生成 release_data.json 骨架")
    parser.add_argument("--source", default=None, help="需求分支名")
    parser.add_argument("--target", default=None,
                        help=f"目标分支，缺省为 {DEFAULT_TARGET}")
    parser.add_argument("--output", default=None,
                        help=f"输出文件路径，缺省为当前目录 {DEFAULT_OUTPUT}")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)

    # 1. 入参校验：失败一次性报全
    errors = validate_args(args)
    if errors:
        print("Error: 入参校验失败：", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        sys.exit(2)

    # 2. 本地 diff 提取
    cwd = Path.cwd()
    repo = GitRepo(cwd)
    data, pending = run_collect(repo, args, cwd)

    # 3. 写 release_data.json 骨架
    output = Path(str(args.output).strip()) if args.output else Path(DEFAULT_OUTPUT)
    if not output.is_absolute():
        output = cwd / output
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    counts = {step["type"]: step for step in data["steps"]}
    print(f"已生成 {output}")
    project = data["projects"][0]
    print(f"项目: {project['service']}（appId: {project['app_id']}）"
          f" 分支: {project['source_branch']} → {project['target_branch']}")
    db_tables = [t for svc in counts.get("sql", {}).get("services", [])
                 for t in svc.get("tables", [])]
    print(f"提取结果：数据库变更 {len(db_tables)} 张表"
          f" | 配置 {sum(len(s['items']) for s in counts.get('config', {}).get('services', []))} 项"
          f" | 上游依赖 {len(counts.get('dependency', {}).get('deps', []))} 项"
          f" | 定时任务 {len(counts.get('xxljob', {}).get('jobs', []))} 个")
    print_ai_hints(data, pending)


if __name__ == "__main__":
    main()
