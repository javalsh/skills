#!/usr/bin/env python3
"""
api_discovery.py — Java Code → ApiDefinition（API Discovery 层）。

扫描 Java 工程源码，发现 HTTP API 并解析为统一的 ApiDefinition 中间模型，
供 Exporter（Postman Collection v2.1 等）渲染。仅依赖 Python 3 标准库。

支持的入口类：
    - @RestController / @Controller（标准 Spring MVC）
    - @ThriftService 实现类（Thrift-over-HTTP 网关形态）

解析原则：宁可报告无法解析（partial_reasons / notes），也不猜测业务数据。
外部依赖 DTO：默认扫描 .m2/repository 与 ~/.gradle/caches 下的 *-sources.jar，
懒加载类源码后按项目内规则同样展开；找不到 sources jar 时才落 partial。
"""

import os
import re
import sys
import zipfile
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

# ─────────────────────────────────────────────
# 中间模型 ApiDefinition
# ─────────────────────────────────────────────

@dataclass
class ParamDef:
    name: str
    location: str                 # 'path' | 'query'
    java_type: str
    required: Optional[bool]      # None = 无法从代码确定
    description: str = ''


@dataclass
class FieldDoc:
    name: str
    java_type: str
    required: bool
    desc: str
    constraints: List[str] = dc_field(default_factory=list)
    enum_values: List[str] = dc_field(default_factory=list)


@dataclass
class BodyDef:
    type_name: str
    example: Optional[dict]       # None = 无法展开
    fields: List[FieldDoc] = dc_field(default_factory=list)
    unresolved_reason: Optional[str] = None


@dataclass
class ResponseDef:
    raw_type: str
    display_type: str             # 解包 ResponseEntity/Result 等包装器后的类型
    unresolved_reason: Optional[str] = None


@dataclass
class ApiDefinition:
    http_method: str
    path: str                     # 完整路径（含 context-path），path 参数保留 {xxx} 形式
    controller_class: str
    folder: str                   # 分组名（接口名优先，否则类名去 Impl）
    route: str                    # @ThriftService service 名或类级前缀
    method_name: str
    summary: str
    description: str
    folder_desc: str = ''         # 分组业务含义（类/接口级 Javadoc 描述，仅 @author 等标签时为空）
    params: List[ParamDef] = dc_field(default_factory=list)
    body: Optional[BodyDef] = None
    response: Optional[ResponseDef] = None
    partial_reasons: List[str] = dc_field(default_factory=list)
    notes: List[str] = dc_field(default_factory=list)


@dataclass
class DiscoveryResult:
    apis: List[ApiDefinition]
    controllers_scanned: int
    context_path: Optional[str]
    context_path_source: Optional[str]
    notes: List[str] = dc_field(default_factory=list)


class DiscoveryError(Exception):
    pass


# ─────────────────────────────────────────────
# 源码发现
# ─────────────────────────────────────────────

def find_source_roots(root: Path) -> List[Path]:
    """发现工程内所有模块的 src/main/java 目录（排除 build/out 等）。"""
    roots = []
    cand = root / 'src/main/java'
    if cand.exists():
        roots.append(cand)
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name.startswith('.') or d.name in ('build', 'out', 'node_modules'):
            continue
        c = d / 'src/main/java'
        if c.exists() and c not in roots:
            roots.append(c)
    return roots


def find_all_java_files(roots: List[Path]) -> List[Path]:
    files = []
    for root in roots:
        files.extend(root.rglob('*.java'))
    return files


def find_external_source_jars(root: Path) -> Tuple[List[Path], List[str], List[str]]:
    """按工程声明的依赖版本精准定位本地缓存中的 *-sources.jar。

    返回 (命中 jar 列表, 未命中的 GAV 列表, 解析 notes)。
    不匹配到其他版本：工程声明什么版本就用什么版本的 sources jar，避免字段与
    实际运行依赖不一致。未命中时上层将相关 DTO 归为 partial，并提示用户先拉取依赖。
    """
    notes: List[str] = []
    gavs = parse_project_dependencies(root, notes)
    if not gavs:
        return [], [], notes
    hit_jars: List[Path] = []
    missing: List[str] = []
    seen_jars: Set[Path] = set()
    for g, a, v in gavs:
        jar = find_sources_jar_for_gav(g, a, v)
        if jar is None:
            missing.append(f'{g}:{a}:{v}')
            continue
        if jar in seen_jars:
            continue
        seen_jars.add(jar)
        hit_jars.append(jar)
    return hit_jars, missing, notes


# 依赖声明前缀（configuration 名），覆盖 Gradle 常见配置。
GRADLE_DEP_CONFIGS = (
    'compile', 'implementation', 'api', 'runtimeOnly', 'compileOnly',
    'testCompile', 'testImplementation', 'testRuntimeOnly', 'optional',
    'classpath',
)

GRADLE_DEP_RE = re.compile(
    r'\b(' + '|'.join(GRADLE_DEP_CONFIGS) + r')\s*'
    r'(?:\(\s*)?(["\'])([^"\']+)\2',
)

GRADLE_EXT_ASSIGN_RE = re.compile(
    r'^\s*(?:def\s+)?([A-Za-z_][\w]*)\s*=\s*(["\'])([^"\']*)\2',
    re.MULTILINE,
)

GRADLE_EXT_INLINE_RE = re.compile(
    r'\bext\.([A-Za-z_][\w]*)\s*=\s*(["\'])([^"\']*)\2',
)


def _iter_build_gradle_files(root: Path) -> List[Path]:
    """列出工程内所有 build.gradle（排除 build/.gradle/node_modules 等产物目录）。"""
    result: List[Path] = []
    stack = [root]
    while stack:
        d = stack.pop()
        try:
            entries = list(d.iterdir())
        except OSError:
            continue
        for e in entries:
            if e.is_dir():
                if e.name.startswith('.') or e.name in ('build', 'out', 'node_modules'):
                    continue
                stack.append(e)
            elif e.name == 'build.gradle':
                result.append(e)
    return sorted(result)


def parse_gradle_ext_variables(root: Path) -> Dict[str, str]:
    """解析工程内 build.gradle 中的 ext 变量与 gradle.properties。"""
    variables: Dict[str, str] = {}
    for prop_path in list(root.glob('gradle.properties')) + \
            list(root.glob('*/gradle.properties')):
        try:
            text = prop_path.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        for line in text.splitlines():
            s = line.strip()
            if not s or s.startswith('#') or '=' not in s:
                continue
            k, v = s.split('=', 1)
            k = k.strip()
            v = v.strip().strip('"\'')
            if k and v:
                variables[k] = v
    for gradle_file in _iter_build_gradle_files(root):
        try:
            text = gradle_file.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        for m in GRADLE_EXT_INLINE_RE.finditer(text):
            variables[m.group(1)] = m.group(3)
        for m in re.finditer(r'\bext\s*\{', text):
            open_idx = m.end() - 1
            close_idx = find_matching_brace(text, open_idx)
            if close_idx == -1:
                continue
            block = text[open_idx + 1:close_idx]
            for am in GRADLE_EXT_ASSIGN_RE.finditer(block):
                variables[am.group(1)] = am.group(3)
    return variables


def _substitute_gradle_variables(value: str, variables: Dict[str, str]) -> str:
    """替换 $name 与 ${name} 形式的变量引用。"""
    def repl_braced(m):
        return variables.get(m.group(1), m.group(0))

    def repl_plain(m):
        return variables.get(m.group(1), m.group(0))

    value = re.sub(r'\$\{([A-Za-z_][\w]*)\}', repl_braced, value)
    value = re.sub(r'\$([A-Za-z_][\w]*)', repl_plain, value)
    return value


def parse_project_dependencies(root: Path, notes: Optional[List[str]] = None) -> List[Tuple[str, str, str]]:
    """从 build.gradle / pom.xml 提取直接依赖 GAV 列表。"""
    notes = notes if notes is not None else []
    variables = parse_gradle_ext_variables(root)
    result: List[Tuple[str, str, str]] = []
    seen: Set[Tuple[str, str, str]] = set()

    for gradle_file in _iter_build_gradle_files(root):
        try:
            text = gradle_file.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        for m in GRADLE_DEP_RE.finditer(text):
            raw = m.group(3).strip()
            if not raw or raw.startswith('project('):
                continue
            gav = _substitute_gradle_variables(raw, variables)
            parts = gav.split(':')
            if len(parts) != 3:
                continue
            g, a, v = (p.strip() for p in parts)
            if not g or not a or not v:
                continue
            if '$' in v or '$' in g or '$' in a:
                notes.append(f'依赖变量未解析，已跳过：{gav}（于 {gradle_file.name}）')
                continue
            key = (g, a, v)
            if key in seen:
                continue
            seen.add(key)
            result.append(key)

    for pom in list(root.glob('pom.xml')) + list(root.glob('*/pom.xml')):
        try:
            text = pom.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        props: Dict[str, str] = {}
        props_m = re.search(r'<properties>(.*?)</properties>', text, re.S)
        if props_m:
            for pm in re.finditer(r'<([\w.\-]+)>\s*([^<]+?)\s*</\1>', props_m.group(1)):
                props[pm.group(1)] = pm.group(2)
        for dm in re.finditer(r'<dependency>(.*?)</dependency>', text, re.S):
            block = dm.group(1)
            gm = re.search(r'<groupId>\s*([^<]+?)\s*</groupId>', block)
            am = re.search(r'<artifactId>\s*([^<]+?)\s*</artifactId>', block)
            vm = re.search(r'<version>\s*([^<]+?)\s*</version>', block)
            if not (gm and am and vm):
                continue
            g, a, v = gm.group(1), am.group(1), vm.group(1)
            v = re.sub(r'\$\{([^}]+)\}', lambda m: props.get(m.group(1), m.group(0)), v)
            if '$' in v:
                notes.append(f'pom.xml 依赖变量未解析，已跳过：{g}:{a}:{v}')
                continue
            key = (g, a, v)
            if key in seen:
                continue
            seen.add(key)
            result.append(key)
    return result


def find_sources_jar_for_gav(group: str, artifact: str, version: str) -> Optional[Path]:
    """在 ~/.m2/repository 与 ~/.gradle/caches/modules-2/files-2.1 下精准定位 sources jar。"""
    home = Path(os.path.expanduser('~'))
    group_path = group.replace('.', os.sep)
    fname = f'{artifact}-{version}-sources.jar'
    m2 = home / '.m2' / 'repository' / group_path / artifact / version / fname
    if m2.is_file():
        return m2
    gradle_dir = home / '.gradle' / 'caches' / 'modules-2' / 'files-2.1' / group / artifact / version
    if gradle_dir.is_dir():
        try:
            for sub in gradle_dir.iterdir():
                if not sub.is_dir():
                    continue
                cand = sub / fname
                if cand.is_file():
                    return cand
        except OSError:
            pass
    return None


# ─────────────────────────────────────────────
# 通用解析工具
# ─────────────────────────────────────────────

def find_matching_paren(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return i
    return -1


def find_matching_brace(text: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                return i
    return -1


def _find_method_decl(text: str, method_name: str) -> Optional[re.Match]:
    m = re.search(
        rf'^\s*(?:public|private|protected)\s+[^{{;]*?\b{re.escape(method_name)}\s*\(',
        text, re.MULTILINE)
    if not m:
        m = re.search(rf'\b{re.escape(method_name)}\s*\(', text)
    return m


def _crosses_previous_method(between: str) -> bool:
    for ln in between.splitlines():
        # 先去掉字符串字面量，避免 @GetMapping("/{taskId}") 里的 } 被误判为跨越上一个方法
        s = re.sub(r'"(?:\\.|[^"\\])*"', '""', ln).strip()
        if s and ('}' in s or s.endswith(';')):
            return True
    return False


def extract_method_javadoc(text: str, method_name: str) -> str:
    m = _find_method_decl(text, method_name)
    if not m:
        return ''
    head = text[:m.start()]
    end = head.rfind('*/')
    if end == -1:
        return ''
    start = head.rfind('/**', 0, end)
    if start == -1:
        return ''
    if _crosses_previous_method(head[end + 2:m.start()]):
        return ''
    javadoc_lines = []
    tag_desc_lines = []
    for ln in head[start:end].splitlines():
        ln = ln.strip()
        if not ln or ln == '*/':
            continue
        ln = re.sub(r'^/\*+\s*', '', ln)
        ln = re.sub(r'^\*\s*', '', ln)
        ln = re.sub(r'\s*\*/$', '', ln)
        if not ln:
            continue
        if re.match(r'(?:param|return|throws|exception)\b', ln):
            continue  # 漏写 @ 的畸形标签行，不是描述
        if ln.startswith('@param') or ln.startswith('@return'):
            ln_clean = re.sub(r'\{@link\s+([^}\s]+)\s*\}', r'\1', ln)
            parts = ln_clean.split(maxsplit=2)
            desc = (parts[2] if len(parts) > 2 else '') if ln_clean.startswith('@param') \
                else (parts[1] if len(parts) > 1 else '')
            if desc and re.fullmatch(r'[A-Za-z_][\w.]*', desc):
                desc = ''
            if desc.strip():
                tag_desc_lines.append(desc.strip())
        elif not ln.startswith('@'):
            javadoc_lines.append(ln)
    # 描述行与标签衍生描述用换行分隔，first_sentence 取首段作为 summary，标签噪音不混入请求名；
    # 无描述行时首段为空，summary 回退方法名，标签描述仅保留在 description 中
    if not javadoc_lines and tag_desc_lines:
        return '\n' + ' '.join(tag_desc_lines).strip()
    return '\n'.join(x for x in (' '.join(javadoc_lines).strip(),
                                 ' '.join(tag_desc_lines).strip()) if x).strip()


def first_sentence(s: str) -> str:
    if not s or not s.strip():
        return ''
    # 先取首段（\n 前部分）再去首尾空白：首段为空时返回空，不把后续段落提上来
    s = s.split('\n', 1)[0].strip()
    if not s:
        return ''
    for sep in ('<p>', '<br', '\n'):
        idx = s.find(sep)
        if idx != -1:
            s = s[:idx].strip()
            break
    if not s:
        return ''
    for sep in ('。', '？', '！'):
        idx = s.find(sep)
        if idx != -1:
            return s[:idx + 1].strip()
    return s


def extract_api_operation(text: str, method_name: str) -> Tuple[Optional[str], Optional[str]]:
    m = _find_method_decl(text, method_name)
    if not m:
        return None, None
    head = text[:m.start()]
    idx = head.rfind('@ApiOperation')
    if idx == -1:
        return None, None
    if _crosses_previous_method(head[idx + len('@ApiOperation'):m.start()]):
        return None, None
    ann = head[idx:]
    open_idx = ann.find('(')
    close_idx = ann.find(')', open_idx)
    if open_idx == -1 or close_idx == -1:
        return None, None
    inner = ann[open_idx + 1:close_idx]
    value_m = re.search(r'\bvalue\s*=\s*"([^"]*)"', inner)
    notes_m = re.search(r'\bnotes\s*=\s*"([^"]*)"', inner)
    return (value_m.group(1).strip() if value_m else None,
            notes_m.group(1).strip() if notes_m else None)


def get_implemented_interface(text: str) -> Optional[str]:
    m = re.search(r'\bimplements\s+([\w\s,<>]+?)\s*\{', text)
    if not m:
        return None
    first = m.group(1).split(',')[0].strip()
    return first.split('<')[0].strip() or None


def get_parent_class(text: str) -> Optional[str]:
    m = re.search(r'\bextends\s+(\w+)', text)
    return m.group(1) if m else None


def split_top_level(s: str) -> List[str]:
    """按顶层逗号切分参数列表（忽略泛型 <> 与括号内的逗号）。"""
    parts, depth, paren, cur = [], 0, 0, []
    for ch in s:
        if ch == '<':
            depth += 1
        elif ch == '>':
            depth -= 1
        elif ch == '(':
            paren += 1
        elif ch == ')':
            paren -= 1
        if ch == ',' and depth == 0 and paren == 0:
            parts.append(''.join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur:
        parts.append(''.join(cur))
    return parts


# ─────────────────────────────────────────────
# Controller / 路由 / 方法签名
# ─────────────────────────────────────────────

def parse_thrift_service(text: str) -> Tuple[Optional[str], Optional[str]]:
    m = re.search(r'@ThriftService\s*\(([^)]*)\)', text, re.DOTALL)
    if not m:
        return None, None
    inner = m.group(1)
    gm = re.search(r'\bgroup\s*=\s*"([^"]+)"', inner)
    sm = re.search(r'\bservice\s*=\s*"([^"]+)"', inner)
    return (gm.group(1) if gm else None, sm.group(1) if sm else None)


def parse_class_request_mapping(text: str) -> str:
    """类级 @RequestMapping 前缀，返回形如 '/api/task'，无则空串。"""
    m = re.search(r'\bclass\s+\w+', text)
    head = text[:m.start()] if m else text
    idx = head.rfind('@RequestMapping')
    if idx == -1:
        return ''
    ann = head[idx:]
    open_idx = ann.find('(')
    close_idx = ann.find(')', open_idx)
    if open_idx == -1 or close_idx == -1:
        return ''
    inner = ann[open_idx + 1:close_idx]
    pm = re.search(r'(?:value|path)\s*=\s*\{?\s*"([^"]+)"', inner)
    if pm:
        p = pm.group(1).strip()
        return p if p.startswith('/') else '/' + p
    sm = re.search(r'"([^"]+)"', inner)
    if sm:
        p = sm.group(1).strip()
        return p if p.startswith('/') else '/' + p
    return ''


MAPPING_ANNOTATIONS = (
    ('@PostMapping', 'POST'), ('@GetMapping', 'GET'),
    ('@PutMapping', 'PUT'), ('@DeleteMapping', 'DELETE'),
    ('@PatchMapping', 'PATCH'),
)


def _annotation_end(head: str, idx: int) -> int:
    """返回注解结束位置（含括号参数），避免注解字符串里的 } 被误判为跨越方法。"""
    seg = head[idx:]
    op = seg.find('(')
    if op == -1:
        newline = seg.find('\n')
        return idx + (newline if newline != -1 else len(seg))
    cl = find_matching_paren(seg, op)
    return idx + cl + 1 if cl != -1 else idx + len(seg)


def parse_method_mapping(text: str, method_name: str) -> Tuple[Optional[str], Optional[str], bool]:
    """方法级映射注解。返回 (HTTP 方法, 路径, 是否存在映射注解)。"""
    m = _find_method_decl(text, method_name)
    if not m:
        return None, None, False
    head = text[:m.start()]
    for ann, http in MAPPING_ANNOTATIONS:
        idx = head.rfind(ann)
        if idx == -1:
            continue
        if _crosses_previous_method(head[_annotation_end(head, idx):m.start()]):
            continue
        seg = head[idx:]
        path = ''
        open_idx = seg.find('(')
        if open_idx != -1:
            close_idx = seg.find(')', open_idx)
            if close_idx != -1:
                inner = seg[open_idx + 1:close_idx]
                pm = re.search(r'(?:value|path)\s*=\s*\{?\s*"([^"]+)"', inner)
                if pm:
                    path = pm.group(1).strip()
                else:
                    sm = re.search(r'"([^"]+)"', inner)
                    if sm:
                        path = sm.group(1).strip()
        return http, path, True
    idx = head.rfind('@RequestMapping')
    if idx != -1 and not _crosses_previous_method(head[_annotation_end(head, idx):m.start()]):
        seg = head[idx:]
        open_idx = seg.find('(')
        close_idx = seg.find(')', open_idx) if open_idx != -1 else -1
        inner = seg[open_idx + 1:close_idx] if open_idx != -1 and close_idx != -1 else ''
        http = None
        rm = re.search(r'method\s*=\s*RequestMethod\.(\w+)', inner)
        if rm:
            http = rm.group(1).upper()
        path = ''
        pm = re.search(r'(?:value|path)\s*=\s*\{?\s*"([^"]+)"', inner)
        if pm:
            path = pm.group(1).strip()
        return http, path, True
    return None, None, False


def infer_http_method(method_name: str) -> str:
    if re.match(r'^(get|list|query|find|search)', method_name):
        return 'GET'
    return 'POST'


def list_public_methods(text: str) -> List[str]:
    """列出类的 public 方法名（支持嵌套泛型返回值，排除构造方法）。"""
    methods = []
    class_m = re.search(r'\bclass\s+(\w+)', text)
    class_name = class_m.group(1) if class_m else None
    for m in re.finditer(r'^\s*public\s+(?!class\b|enum\b|interface\b|static\s+class\b)'
                         r'(.+?)\s+(\w+)\s*\(', text, re.MULTILINE):
        name = m.group(2)
        if name == class_name:
            continue
        if name not in methods:
            methods.append(name)
    return methods


def parse_signature(text: str, method_name: str) -> Optional[Tuple[str, str]]:
    """返回 (返回类型, 参数串)。返回类型支持嵌套泛型。"""
    m = re.search(rf'^\s*public\s+(?!class\b)(.+?)\s+{re.escape(method_name)}\s*\(',
                  text, re.MULTILINE)
    if not m:
        return None
    ret = m.group(1).strip()
    ret = re.sub(r'^(?:(?:static|final|synchronized|abstract|default)\s+)+', '', ret).strip()
    open_idx = m.end() - 1
    close_idx = find_matching_paren(text, open_idx)
    if close_idx == -1:
        return None
    return ret, text[open_idx + 1:close_idx].strip()


def analyze_param(raw: str,
                  analyzer: Optional['DtoAnalyzer'] = None) -> Optional[dict]:
    """解析单个方法参数：注解 → location/required/别名/描述。"""
    raw = raw.strip()
    if not raw:
        return None
    is_path_var = '@PathVariable' in raw
    has_request_param = '@RequestParam' in raw
    has_body = '@RequestBody' in raw
    alias = None
    required = None
    default = None
    if is_path_var:
        required = True
        am = re.search(r'@PathVariable\s*\(\s*(?:(?:value|name)\s*=\s*)?"([^"]+)"', raw)
        if am:
            alias = am.group(1)
    if has_request_param:
        pm = re.search(r'@RequestParam\s*\(([^)]*)\)', raw)
        inner = pm.group(1) if pm else ''
        am = re.search(r'(?:value|name)\s*=\s*"([^"]+)"', inner) \
            or re.match(r'\s*"([^"]+)"', inner)
        if am:
            alias = am.group(1)
        if re.search(r'required\s*=\s*false', inner):
            required = False
        elif re.search(r'required\s*=\s*true', inner):
            required = True
        dm = re.search(r'defaultValue\s*=\s*"([^"]*)"', inner)
        default = dm.group(1) if dm else None
        if required is None:
            required = default is None  # Spring @RequestParam 默认必填，有默认值则非必填
    if required is None and re.search(r'@Not(?:Null|Blank|Empty)\b', raw):
        required = True
    desc = ''
    am = re.search(r'@ApiParam\s*\(([^)]*)\)', raw)
    if am:
        vm = re.search(r'\bvalue\s*=\s*"([^"]*)"', am.group(1))
        if vm:
            desc = vm.group(1).strip()
    clean = re.sub(r'@\w+(?:\([^)]*\))?', '', raw).strip()
    tm = re.match(r'(?:final\s+)?([\w<>\[\],. ?]+?)\s+(\w+)\s*(?:=.*)?$', clean)
    if not tm:
        return None
    java_type = tm.group(1).strip()
    name = alias or tm.group(2).strip()
    if is_path_var:
        location = 'path'
    elif has_request_param:
        location = 'query'
    elif has_body:
        location = 'body'
    elif is_complex_type(java_type, analyzer):
        location = 'body'   # Thrift 惯例：复杂对象无注解也按 JSON body 处理
    else:
        location = 'query'
    return {'name': name, 'type': java_type, 'location': location,
            'required': required, 'desc': desc, 'default': default}


# ─────────────────────────────────────────────
# DTO / Enum / Validation
# ─────────────────────────────────────────────

SCALAR_EXAMPLES: Dict[str, object] = {
    'String': '', 'Long': 0, 'long': 0, 'Integer': 0, 'int': 0,
    'Short': 0, 'short': 0, 'Byte': 0, 'byte': 0,
    'Double': 0.0, 'double': 0.0, 'Float': 0.0, 'float': 0.0,
    'BigDecimal': 0, 'BigInteger': 0,
    'Boolean': False, 'boolean': False,
    'Date': '', 'LocalDate': '', 'LocalDateTime': '', 'Timestamp': '',
    'Object': {}, 'JSONObject': {}, 'PGJsonObject': {},
    'HashMap': {}, 'LinkedHashMap': {}, 'JSONArray': [],
    'MultipartFile': '',
}

SCALAR_TYPES = set(SCALAR_EXAMPLES.keys())

MODEL_SUFFIXES = ('DTO', 'Request', 'VO', 'BO', 'Response', 'Result',
                  'Bean', 'Model', 'Param', 'Query', 'Form', 'Entity',
                  'Condition', 'Info', 'Data', 'Record', 'Req', 'Resp',
                  'Command', 'Criteria')

# 后缀大小写变体：DTO 同时匹配 Dto/DTO。类名后缀首字母必大写，故不做全小写
# 匹配，避免 Turbo/Combo 这类词尾误判
MODEL_SUFFIX_VARIANTS = tuple(sorted({s for sfx in MODEL_SUFFIXES
                                      for s in (sfx, sfx.capitalize())}))

LIST_TYPE_RE = r'^(?:List|Set|Collection|ArrayList|LinkedList|CopyOnWriteArrayList|HashSet|TreeSet)<(.+)>$'
MAP_TYPE_RE = r'^(?:Map|HashMap|LinkedHashMap|TreeMap|ConcurrentHashMap)<'


def is_complex_type(java_type: str, analyzer: Optional['DtoAnalyzer'] = None) -> bool:
    """判定入参是否为对象类型（对象走 JSON body，其余走 query）。

    analyzer 传入时启用精确兜底：无模型后缀但项目内声明为 class 的类型也算对象；
    enum/interface 与外部类型不兜底（enum 走 query 是 Thrift HTTP 的实际行为）。
    """
    java_type = java_type.strip()
    if re.match(LIST_TYPE_RE, java_type) or re.match(MAP_TYPE_RE, java_type):
        return True
    base = java_type.split('<')[0].split('.')[-1].strip()
    if base in SCALAR_TYPES:
        return False
    if any(base.endswith(sfx) for sfx in MODEL_SUFFIX_VARIANTS):
        return True
    return (analyzer is not None and '<' not in java_type and '[]' not in java_type
            and base[:1].isupper() and analyzer.is_model_class(base))


RESPONSE_WRAPPERS = ('ResponseEntity', 'Result', 'BaseResult', 'CommonResult',
                     'PageResult', 'AjaxResult')


def unwrap_response_type(raw_type: str) -> str:
    """解包 ResponseEntity<T> / Result<T> 等统一响应包装器，List<T> 保留。"""
    t = raw_type.strip()
    changed = True
    while changed:
        changed = False
        m = re.match(r'^(\w+)<(.+)>$', t)
        if m and m.group(1) in RESPONSE_WRAPPERS:
            t = m.group(2).strip()
            changed = True
    return t


def _collect_field_annotations(lines: List[str], anchor: int) -> List[str]:
    """收集字段声明上方紧邻的注解行（支持跨行括号）。"""
    annos = []
    j = anchor - 1
    while j >= 0:
        s = lines[j].strip()
        if re.match(r'@\w+', s) and not re.search(r'(?:private|protected|public)\s+', s):
            annos.append(s)
            j -= 1
            continue
        if annos and s and not s.startswith('@') \
                and ''.join(annos).count('(') > ''.join(annos).count(')'):
            annos.append(s)   # 注解参数换行续行
            j -= 1
            continue
        break
    return list(reversed(annos))


def parse_constraints(annotations: List[str]) -> Tuple[bool, List[str]]:
    """从 Validation 注解提取 (是否必填, 约束描述列表)。"""
    required = False
    constraints = []
    joined = ' '.join(annotations)
    if re.search(r'@Not(?:Null|Blank|Empty)\b', joined):
        required = True
    sm = re.search(r'@Size\s*\(([^)]*)\)', joined)
    if sm:
        inner = sm.group(1)
        mn = re.search(r'\bmin\s*=\s*(\d+)', inner)
        mx = re.search(r'\bmax\s*=\s*(\d+)', inner)
        if mn and mx:
            constraints.append(f'长度限制 {mn.group(1)}~{mx.group(1)}')
        elif mx:
            constraints.append(f'最大长度 {mx.group(1)}')
        elif mn:
            constraints.append(f'最小长度 {mn.group(1)}')
    for ann, label in (('@Min', '最小值'), ('@Max', '最大值')):
        m = re.search(rf'{ann}\s*\(\s*(?:value\s*=\s*)?(-?[\d.]+)', joined)
        if m:
            constraints.append(f'{label} {m.group(1)}')
    pm = re.search(r'@Pattern\s*\([^)]*regexp\s*=\s*"([^"]*)"', joined)
    if pm:
        constraints.append(f'格式约束: {pm.group(1)}')
    if re.search(r'requiredness\s*=\s*Requiredness\.REQUIRED', joined):
        required = True
    return required, constraints


def _collect_field_desc(lines: List[str], anchor: int) -> Tuple[Optional[str], Optional[str]]:
    javadoc_lines = []
    j = anchor - 1
    while j >= 0 and re.match(r'@\w+', lines[j].strip()) \
            and not re.search(r'(?:private|protected|public)\s+', lines[j].strip()):
        j -= 1
    if j >= 0 and lines[j].strip().endswith('*/'):
        end_j = j
        while j >= 0 and '/**' not in lines[j]:
            j -= 1
        if j >= 0 and '/**' in lines[j]:
            texts = []
            for cl in lines[j:end_j + 1]:
                cl = cl.strip()
                if not cl or cl == '*/':
                    continue
                cl = re.sub(r'^/\*+\s*', '', cl)
                cl = re.sub(r'^\*\s*', '', cl)
                cl = re.sub(r'\s*\*/$', '', cl)
                if cl and not cl.startswith('@'):
                    texts.append(cl)
            if texts:
                javadoc_lines = texts
    api_value = None
    jj = anchor - 1
    while jj >= 0 and re.match(r'@\w+', lines[jj].strip()) \
            and not re.search(r'(?:private|protected|public)\s+', lines[jj].strip()):
        if lines[jj].strip().startswith('@ApiModelProperty'):
            vm = re.search(r'value\s*=\s*"([^"]*)"', lines[jj], re.S)
            if vm:
                api_value = vm.group(1).strip()
                break
        jj -= 1
    return (' '.join(javadoc_lines) if javadoc_lines else None, api_value)


def extract_fields(text: str) -> list:
    """提取 DTO 字段：有 @ThriftField 只取 Thrift 字段，否则取全部实例字段。
    返回 [{name, type, required, javadoc, annotations}]"""
    if '@ThriftField' in text:
        lines = text.splitlines()
        fields = []
        i = 0
        while i < len(lines):
            line = lines[i].strip()
            if re.match(r'@ThriftField', line):
                javadoc_text, api_value = _collect_field_desc(lines, i)
                annotations = [line]
                k = i
                if not re.search(r'(?:private|protected|public)\s+', lines[k].strip()):
                    k += 1
                    while k < len(lines) and not re.match(r'(?:private|protected|public)\s+',
                                                          lines[k].strip()):
                        s = lines[k].strip()
                        if s.startswith('@'):
                            annotations.append(s)
                        if api_value is None and s.startswith('@ApiModelProperty'):
                            vm = re.search(r'value\s*=\s*"([^"]*)"', s, re.S)
                            if vm:
                                api_value = vm.group(1).strip()
                        k += 1
                if k < len(lines):
                    decl_line = lines[k].strip().rstrip(';').strip()
                    dm = re.search(r'(?:private|protected|public)\s+', decl_line)
                    declaration = decl_line[dm.start():] if dm else decl_line
                    required, _ = parse_constraints(annotations)
                    decl_m = re.match(r'(?:private|protected|public)\s+([\w<>\[\], ]+?)\s+(\w+)$',
                                      declaration)
                    if decl_m:
                        fields.append({
                            'name': decl_m.group(2).strip(),
                            'type': decl_m.group(1).strip(),
                            'required': required,
                            'javadoc': javadoc_text or api_value or '',
                            'annotations': annotations,
                        })
                    i = k + 1
                    continue
            i += 1
        return fields
    lines = text.splitlines()
    fields = []
    for i, line_raw in enumerate(lines):
        line = line_raw.strip()
        if re.match(r'(?:private|protected|public)\s+', line) \
                and not re.match(r'(?:private|protected|public)\s+(?:class|interface|enum)\b', line) \
                and '(' not in line and 'static' not in line:
            m = re.match(
                r'(?:private|protected|public)\s+(?:final\s+|transient\s+|volatile\s+)*'
                r'([\w<>.\[\], ]+?)\s+(\w+)\s*(?:=|;)', line)
            if m:
                javadoc_text, api_value = _collect_field_desc(lines, i)
                annotations = _collect_field_annotations(lines, i)
                required, _ = parse_constraints(annotations)
                fields.append({
                    'name': m.group(2).strip(),
                    'type': m.group(1).strip(),
                    'required': required,
                    'javadoc': javadoc_text or api_value or '',
                    'annotations': annotations,
                })
    return fields


def extract_enum_constants(text: str) -> List[str]:
    m = re.search(r'\benum\s+\w+[^{]*\{', text)
    if not m:
        return []
    end = find_matching_brace(text, m.end() - 1)
    body = text[m.end():end] if end != -1 else text[m.end():]
    body = re.sub(r'/\*.*?\*/', '', body, flags=re.S)
    body = re.sub(r'//[^\n]*', '', body)
    seg = body.split(';')[0]
    consts = []
    for chunk in seg.split(','):
        cm = re.match(r'\s*(\w+)', chunk)
        if cm:
            consts.append(cm.group(1))
    return consts


class DtoAnalyzer:
    """类型索引 + DTO/Enum 展开（循环引用防护、递归深度上限、外部类型报告）。

    external_source_jars 不为空时开启外部依赖懒加载：项目内 index miss 时，从
    sources jar 中定位同名类、解压读取源码并入 index，使外部 DTO 同样能展开为
    body 骨架。同名类多版本共存时取扫描到的第一个。
    """

    MAX_DEPTH = 10
    _DECL_RE = re.compile(r'\b(?:class|interface|enum)\s+(\w+)')

    def __init__(self, java_files: List[Path],
                 external_source_jars: Optional[Iterable[Path]] = None):
        self.index: Dict[str, Tuple[Path, str]] = {}
        for f in java_files:
            try:
                text = f.read_text(encoding='utf-8', errors='ignore')
            except OSError:
                continue
            for m in self._DECL_RE.finditer(text):
                self.index.setdefault(m.group(1), (f, text))
        # 外部 sources jar 懒加载
        self._external_jars: List[Path] = list(external_source_jars or [])
        self._external_index: Dict[str, Tuple[Path, str]] = {}
        self._external_index_built: bool = False
        self._external_attempted: Set[str] = set()
        self.external_hits: Dict[str, str] = {}

    def _build_external_index(self) -> None:
        if self._external_index_built:
            return
        self._external_index_built = True
        for jar in self._external_jars:
            try:
                with zipfile.ZipFile(jar) as zf:
                    for entry in zf.namelist():
                        if not entry.endswith('.java'):
                            continue
                        base = entry.rsplit('/', 1)[-1]
                        if not base or '$' in base:
                            continue
                        name = base[:-5]
                        if not name:
                            continue
                        self._external_index.setdefault(name, (jar, entry))
            except (zipfile.BadZipFile, OSError):
                continue

    def _load_from_external(self, name: str) -> Optional[Tuple[Path, str]]:
        """尝试从外部 sources jar 加载类源码。"""
        if name in self._external_attempted:
            return self.index.get(name)
        self._external_attempted.add(name)
        if not self._external_jars:
            return None
        self._build_external_index()
        entry = self._external_index.get(name)
        if not entry:
            return None
        jar_path, zip_entry = entry
        try:
            with zipfile.ZipFile(jar_path) as zf:
                text = zf.read(zip_entry).decode('utf-8', errors='ignore')
        except (zipfile.BadZipFile, OSError, KeyError):
            return None
        for m in self._DECL_RE.finditer(text):
            self.index.setdefault(m.group(1), (jar_path, text))
        self.external_hits.setdefault(name, jar_path.name)
        return self.index.get(name)

    def _lookup(self, name: str) -> Optional[Tuple[Path, str]]:
        """统一查找入口：项目内 index 优先，miss 时尝试从外部 sources jar 加载。"""
        src = self.index.get(name)
        if src is not None:
            return src
        return self._load_from_external(name)

    def find_type_source(self, name: str) -> Optional[Tuple[Path, str]]:
        return self._lookup(name)

    def is_enum(self, name: str) -> bool:
        src = self._lookup(name)
        return bool(src and re.search(rf'\benum\s+{re.escape(name)}\b', src[1]))

    def is_model_class(self, name: str) -> bool:
        """项目内或外部 sources jar 中声明为 class 的类型（排除 enum/interface）。"""
        src = self._lookup(name)
        return bool(src and re.search(rf'\bclass\s+{re.escape(name)}\b', src[1]))

    def enum_values(self, name: str) -> List[str]:
        src = self._lookup(name)
        if not src:
            return []
        return extract_enum_constants(src[1])

    def collect_fields_with_parents(self, class_name: str,
                                    notes: Optional[List[str]] = None) -> list:
        chain, names, current = [], set(), class_name
        while current:
            if current in names or len(chain) > self.MAX_DEPTH:
                break
            names.add(current)
            src = self._lookup(current)
            if not src:
                if notes is not None:
                    notes.append(f'找不到 {current} 源码，父类字段可能缺失')
                break
            chain.append(src[1])
            current = get_parent_class(src[1])
        chain.reverse()
        fields, seen = [], set()
        for text in chain:
            for f in extract_fields(text):
                if f['name'] not in seen:
                    seen.add(f['name'])
                    fields.append(f)
        return fields

    def expand_example(self, java_type: str, visited=None, depth=0,
                       partials=None, notes=None):
        """展开类型示例值（不猜业务数据：String→""、数值→0、枚举→首个常量）。
        返回 example（外部类型无法展开返回 None）。
        partials: 外部依赖等无法解析的原因；notes: 循环引用等提示。"""
        visited = visited if visited is not None else set()
        partials = partials if partials is not None else []
        notes = notes if notes is not None else []
        t = (java_type or '').strip()
        if not t or t == 'void':
            return None
        if depth > self.MAX_DEPTH:
            partials.append(f'递归深度超过 {self.MAX_DEPTH}，{t} 未继续展开')
            return {}
        m = re.match(LIST_TYPE_RE, t)
        if m:
            elem = self.expand_example(m.group(1).strip(), visited, depth + 1, partials, notes)
            return [elem] if elem is not None else []
        if re.match(MAP_TYPE_RE, t) \
                or t in ('Map', 'HashMap', 'JSONObject', 'PGJsonObject', 'Object'):
            return {}
        base = t.split('<')[0].split('.')[-1].strip()
        if base in SCALAR_EXAMPLES:
            v = SCALAR_EXAMPLES[base]
            return list(v) if isinstance(v, list) else (dict(v) if isinstance(v, dict) else v)
        if base in visited:
            notes.append(f'{base} 循环引用，未展开')
            return {}
        src = self._lookup(base)
        if not src:
            partials.append(f'DTO 定义位于当前项目之外，且本地依赖缓存中未找到对应版本的 sources jar: {base}')
            return None
        if re.search(rf'\benum\s+{re.escape(base)}\b', src[1]):
            consts = extract_enum_constants(src[1])
            return consts[0] if consts else ''
        visited = visited | {base}
        fields = self.collect_fields_with_parents(base, notes)
        example = {}
        for f in fields:
            sub = self.expand_example(f['type'], visited, depth + 1, partials, notes)
            example[f['name']] = {} if sub is None else sub
        return example

    def analyze_body(self, java_type: str) -> BodyDef:
        t = (java_type or '').strip()
        base = t.split('<')[0].split('.')[-1].strip()
        partials: List[str] = []
        notes: List[str] = []
        if re.match(LIST_TYPE_RE, t) or re.match(MAP_TYPE_RE, t) or t in ('Map', 'HashMap'):
            example = self.expand_example(t, set(), 0, partials, notes)
            return BodyDef(type_name=t, example=example, fields=[],
                           unresolved_reason=partials[0] if partials else None)
        example = self.expand_example(t, set(), 0, partials, notes)
        fields_docs = []
        if example is not None:
            for f in self.collect_fields_with_parents(base, notes):
                required, constraints = parse_constraints(f.get('annotations', []))
                fbase = f['type'].split('<')[0].split('.')[-1].strip()
                enum_values = self.enum_values(fbase) if self.is_enum(fbase) else []
                fields_docs.append(FieldDoc(
                    name=f['name'], java_type=f['type'],
                    required=required or f.get('required', False),
                    desc=f.get('javadoc', ''), constraints=constraints,
                    enum_values=enum_values))
        return BodyDef(type_name=base, example=example, fields=fields_docs,
                       unresolved_reason=partials[0] if partials else None)

    def analyze_response(self, raw_type: str) -> Optional[ResponseDef]:
        t = (raw_type or '').strip()
        if not t or t == 'void':
            return None
        display = unwrap_response_type(t)
        base = display.split('<')[0].split('.')[-1].strip()
        unresolved = None
        if base not in SCALAR_TYPES \
                and not re.match(r'^(?:List|Set|Collection|Map)$', base) \
                and self._lookup(base) is None:
            unresolved = f'响应类型 {base} 定义位于当前项目之外，且本地依赖缓存中未找到对应版本的 sources jar'
        return ResponseDef(raw_type=t, display_type=display, unresolved_reason=unresolved)


# ─────────────────────────────────────────────
# context-path 解析（找不到不猜）
# ─────────────────────────────────────────────

def _yaml_context_path(text: str) -> Optional[str]:
    stack: List[Tuple[int, str]] = []
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        m = re.match(r'^([\w.-]+):\s*(.*)$', s)
        if not m:
            continue
        indent = len(line) - len(line.lstrip())
        key, val = m.group(1), m.group(2).strip().strip('"\'')
        while stack and stack[-1][0] >= indent:
            stack.pop()
        stack.append((indent, key))
        if key == 'context-path' and val:
            keys = [k for _, k in stack]
            if keys[-3:] == ['server', 'servlet', 'context-path'] \
                    or keys[-2:] == ['server', 'context-path']:
                return val
    return None


def _props_context_path(text: str) -> Optional[str]:
    m = re.search(r'^\s*server\.(?:servlet\.)?context-path\s*=\s*(\S+)', text, re.M)
    return m.group(1).strip() if m else None


def parse_context_path(root: Path) -> Tuple[Optional[str], Optional[str], List[str]]:
    """扫描 application*.yml/yaml/properties（含 env 目录），返回 (值, 来源, notes)。
    找不到或存在多个不同值时返回 None（不猜）。"""
    candidates: List[Path] = []
    patterns = ('src/main/resources/application*.yml', 'src/main/resources/application*.yaml',
                'src/main/resources/application*.properties',
                'env/*/application*.yml', 'env/*/application*.yaml',
                'env/*/application*.properties')
    seen_files = set()
    for p in patterns:
        for f in sorted(root.glob(p)) + sorted(root.glob(f'*/{p}')):
            if f.is_file() and f not in seen_files:
                seen_files.add(f)
                candidates.append(f)
    values: Dict[str, List[str]] = {}
    for f in candidates:
        text = f.read_text(encoding='utf-8', errors='ignore')
        v = _props_context_path(text) if f.suffix == '.properties' else _yaml_context_path(text)
        if v:
            values.setdefault(v, []).append(str(f.relative_to(root)))
    distinct = list(values)
    if len(distinct) == 1:
        v = distinct[0]
        if not v.startswith('/'):
            v = '/' + v
        return v, ', '.join(values[distinct[0]]), []
    if len(distinct) > 1:
        return None, None, [f'存在多个不同的 context-path 配置 {distinct}，无法确定，路径未拼接（不猜）']
    return None, None, ['未找到 server.servlet.context-path 配置，路径未拼接 context-path（不猜）']


# ─────────────────────────────────────────────
# Controller 收集与 API 组装
# ─────────────────────────────────────────────

def strip_comments(text: str) -> str:
    """去掉块注释与行注释（仅用于注解存在性检测，避免注释中提及的注解被误识别）。"""
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return re.sub(r'//[^\n]*', '', text)


def extract_class_javadoc(text: str, class_name: str) -> str:
    """提取类声明紧邻的 Javadoc 描述；仅含 @author/@since 等标签时返回空（不编造描述）。"""
    m = re.search(r'\b(?:class|interface|enum)\s+' + re.escape(class_name) + r'\b', text)
    if not m:
        return ''
    head = text[:m.start()]
    end = head.rfind('*/')
    if end == -1:
        return ''
    start = head.rfind('/**', 0, end)
    if start == -1:
        return ''
    between = head[end + 2:m.start()]
    if re.search(r'\b(?:class|interface|enum)\s+\w+', between):
        return ''  # 注释与声明之间隔了另一个类型，非本类 Javadoc
    for ln in head[start + 3:end].splitlines():
        ln = ln.strip().lstrip('*').strip()
        if not ln or ln.startswith('@'):
            continue
        if ln.lower() in ('description', 'desc', 'todo'):
            continue  # IDE 生成的占位词，不是业务描述
        return ln
    return ''


def collect_controllers(java_files: List[Path]) -> List[dict]:
    controllers = []
    for f in sorted(java_files):
        text = f.read_text(encoding='utf-8', errors='ignore')
        code_text = strip_comments(text)
        is_spring = bool(re.search(r'@(?:Rest)?Controller\b', code_text))
        group, route = parse_thrift_service(code_text)
        if not is_spring and not route:
            continue
        class_m = re.search(r'\bclass\s+(\w+)', text)
        class_name = class_m.group(1) if class_m else f.stem
        iface = get_implemented_interface(text)
        folder = iface or re.sub(r'Impl$', '', class_name)
        controllers.append({
            'file': f, 'text': text, 'class_name': class_name,
            'interface': iface, 'folder': folder,
            'kind': 'spring' if is_spring else 'thrift',
            'route': route or '', 'group': group,
            'class_prefix': parse_class_request_mapping(text),
        })
    return controllers


def _join_path(*segments: str) -> str:
    joined = ''.join(s if not s or s.startswith('/') else '/' + s for s in segments)
    joined = re.sub(r'/{2,}', '/', joined)
    return joined or '/'


def discover(root, use_external_jars: bool = True) -> DiscoveryResult:
    """API Discovery 主入口：Java Code → DiscoveryResult(ApiDefinition[])。

    use_external_jars=True（默认）时，会按工程声明的依赖版本从本地缓存中定位
    *-sources.jar，使外部 DTO 也能展开为 body 骨架；本地未命中时相关接口仍落 partial。
    """
    root = Path(root)
    if not root.is_dir():
        raise DiscoveryError(f'工程目录不存在: {root}')
    source_roots = find_source_roots(root)
    if not source_roots:
        raise DiscoveryError(f'未在 {root} 下找到任何 src/main/java 目录')
    java_files = find_all_java_files(source_roots)
    context_path, ctx_source, notes = parse_context_path(root)
    external_jars: List[Path] = []
    if use_external_jars:
        external_jars, missing_gavs, dep_notes = find_external_source_jars(root)
        notes.extend(dep_notes)
        if external_jars:
            notes.append(
                f'已按工程声明版本加载 {len(external_jars)} 个依赖的 sources jar，用于外部 DTO 展开')
        if missing_gavs:
            preview = '、'.join(missing_gavs[:8]) + ('…' if len(missing_gavs) > 8 else '')
            notes.append(
                f'以下声明依赖未在本地缓存中找到对应版本的 sources jar（共 {len(missing_gavs)} 项，'
                f'相关 DTO 仍为 partial，建议先执行依赖拉取）：{preview}')
    analyzer = DtoAnalyzer(java_files, external_source_jars=external_jars)
    ctx_prefix = context_path or ''

    controllers = collect_controllers(java_files)
    for c in controllers:
        folder_desc = extract_class_javadoc(c['text'], c['class_name'])
        if not folder_desc and c['interface']:
            iface_src = analyzer.find_type_source(c['interface'])
            if iface_src:
                folder_desc = extract_class_javadoc(iface_src[1], c['interface'])
        c['folder_desc'] = folder_desc
    apis: List[ApiDefinition] = []
    seen_ops = set()

    for c in controllers:
        text = c['text']
        base_prefix = c['class_prefix'] or (f"/{c['route']}" if c['route'] else '')
        for method_name in list_public_methods(text):
            http, seg_path, has_mapping = parse_method_mapping(text, method_name)
            api_notes: List[str] = []
            http_inferred = False
            if not has_mapping:
                if c['kind'] != 'thrift':
                    continue  # Spring Controller 无映射注解的方法不是端点
                http = infer_http_method(method_name)
                http_inferred = True
                seg = f'/{method_name}'
                api_notes.append('无映射注解，路径取方法名，HTTP 方法按方法名前缀推断')
            else:
                seg = seg_path or ''
                if not seg and c['kind'] == 'thrift':
                    seg = f'/{method_name}'
                if not http:
                    http = infer_http_method(method_name)
                    http_inferred = True
                    api_notes.append('映射注解未指定 HTTP 方法，按方法名前缀推断')
            if seg and not seg.startswith('/'):
                seg = '/' + seg
            full_path = _join_path(ctx_prefix, base_prefix, seg)

            sig = parse_signature(text, method_name)
            if not sig:
                continue
            raw_response, params_str = sig

            value, op_notes = extract_api_operation(text, method_name)
            javadoc = extract_method_javadoc(text, method_name)
            summary = first_sentence(value or javadoc) or method_name
            description = op_notes or value or javadoc or ''
            if (not description or description == summary) and c['interface']:
                iface_src = analyzer.find_type_source(c['interface'])
                if iface_src:
                    iface_javadoc = extract_method_javadoc(iface_src[1], method_name)
                    if iface_javadoc:
                        if not summary or summary == method_name:
                            summary = first_sentence(iface_javadoc) or method_name
                        description = iface_javadoc

            params: List[ParamDef] = []
            body_def: Optional[BodyDef] = None
            partial_reasons: List[str] = []
            raw_params = split_top_level(params_str) if params_str else []
            for raw in raw_params:
                info = analyze_param(raw, analyzer)
                if not info:
                    continue
                if info['location'] == 'body':
                    if body_def is None:
                        body_def = analyzer.analyze_body(info['type'])
                        if body_def.unresolved_reason:
                            partial_reasons.append(body_def.unresolved_reason)
                    else:
                        api_notes.append(f"多个 body 参数，仅展开第一个，忽略 {info['name']}")
                    continue
                params.append(ParamDef(
                    name=info['name'], location=info['location'],
                    java_type=info['type'], required=info['required'],
                    description=info['desc']))

            # Thrift HTTP 网关：有 @RequestBody 时强制 POST（网关忽略映射注解的 HTTP 方法，
            # 仅在 POST + application/json 时解析 JSON body，GET 只从 query 取参）
            if c['kind'] == 'thrift' and body_def is not None and http != 'POST':
                if http_inferred:
                    api_notes.append('入参含对象：Thrift HTTP 仅 POST 解析 JSON body，HTTP 方法定为 POST')
                else:
                    api_notes.append('@RequestBody 参数强制 POST（Thrift HTTP 网关忽略映射注解的 HTTP 方法）')
                http = 'POST'

            # path 变量与 {xxx} 段核对
            for seg_var in re.findall(r'\{(\w+)\}', full_path):
                matched = [p for p in params if p.location == 'path' and p.name == seg_var]
                if not matched:
                    partial_reasons.append(
                        f'路径变量 {{{seg_var}}} 未找到对应的 @PathVariable 参数')

            response_def = analyzer.analyze_response(raw_response)
            if response_def and response_def.unresolved_reason:
                api_notes.append(response_def.unresolved_reason)

            if (http, full_path) in seen_ops:
                notes.append(f'路径重复已跳过: {http} {full_path}')
                continue
            seen_ops.add((http, full_path))

            apis.append(ApiDefinition(
                http_method=http, path=full_path,
                controller_class=c['class_name'], folder=c['folder'],
                folder_desc=c['folder_desc'],
                route=c['route'] or base_prefix, method_name=method_name,
                summary=summary, description=description,
                params=params, body=body_def, response=response_def,
                partial_reasons=partial_reasons, notes=api_notes))

    if analyzer.external_hits:
        notes.append(
            f'已从依赖 sources jar 加载 {len(analyzer.external_hits)} 个外部类型用于 DTO 展开')
    return DiscoveryResult(apis=apis, controllers_scanned=len(controllers),
                           context_path=context_path, context_path_source=ctx_source,
                           notes=notes)


if __name__ == '__main__':
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('.')
    result = discover(target)
    print(f'controllers={result.controllers_scanned} apis={len(result.apis)} '
          f'context_path={result.context_path}')
    for a in result.apis[:20]:
        print(f'{a.http_method:6} {a.path}  [{a.folder}] partial={a.partial_reasons}')
