#!/usr/bin/env python3
"""
fetch_sources.py — 从 Java Thrift 接口源码提取方法的入参/出参 DTO，输出 api_data.json 骨架。

用法（在 Java 工程根目录下执行）：
    python3 fetch_sources.py <METHOD_NAME>                # 单方法：输出 api_data.json
    python3 fetch_sources.py <M1> <M2> <M3> ...           # 批量：每个方法输出 api_data_<M>.json
    python3 fetch_sources.py --service ResumeDirectionService  # 提取该接口全部方法（批量）

文件查找逻辑（impl 优先，注释不全回退父级接口）：
    1. 收集 api/src/main/java 以及 api/src/main/java/com/zhaopin/ 下子包名对应的模块目录的全部 Java 文件
    2. 优先在 *Impl.java 实现类中定位方法（如 ResumeDirectionServiceImpl.java）：
       - route 取自实现类的 @ThriftService(service=...) 注解，找不到时回退 @RequestMapping(path=.../value=.../裸字符串路径）
       - title/description 取自方法的 @ApiOperation(value=..., notes=...) 或 Javadoc
    3. 实现类注释信息不全（无 @ApiOperation、无 Javadoc、notes 缺失）时，
       寻找它 implements 的父级接口（如 ResumeDirectionService.java），从接口方法 Javadoc 补充
    4. 实现类中找不到方法时，回退到 @ThriftInterface 接口文件查找

输出内容（确定性生成，AI 补充语义字段）：
- index/name/type/required/嵌套结构由脚本保证
- desc 取自字段 Javadoc，无 Javadoc 时为空字符串
- title/description 取自方法注释（@ApiOperation 或 Javadoc），无则留空由 AI 补充
- route 取自 @ThriftService(service=...)（优先实现类，其次接口），找不到时回退 @RequestMapping(path=.../value=.../裸字符串路径）再找不到则留空并提示向用户确认
- http_method 按方法名前缀自动推断（get/list/query/find/search 前缀 → GET，其余 POST）
- request_example/response_example 按字段类型+名称语义自动生成；三者仅在为空时填充，不覆盖人工值
- 嵌套类型递归展开：DTO/Request 后缀查源码，公共类型白名单（Page/PageInfo/MiniBean）取固定结构
- 循环结束输出 "AI 补充提示" 清单：title/description 缺失与 desc 为空字段，供 Step 2 审查
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

# Windows 控制台/重定向输出统一用 UTF-8，避免中文乱码或 UnicodeEncodeError
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

JAVA_ROOTS: List[Path] = []  # 在 find_all_java_files 首次调用时自动初始化
OUTPUT_FILE = "api_data.json"

# 通用字段名 → 语义描述：代码中无 javadoc 也无 @ApiModelProperty 时的最后回退（仅补空，不影响注释优先）
COMMON_FIELD_DESC = {
    "fileName": "文件名称",
    "fileUrl": "文件URL",
    "fileUid": "文件UID",
}

# 公共嵌套类型白名单：外部依赖或非 DTO/Request 后缀、但结构固定的类型，直接取固定 children
COMMON_NESTED_TYPES = {
    "Page": [
        {"name": "pageIndex", "type": "Integer", "desc": "页码，从 1 开始"},
        {"name": "pageSize", "type": "Integer", "desc": "每页条数"},
    ],
    "PageInfo": [
        {"name": "pageIndex", "type": "Integer", "desc": "页码，从 1 开始"},
        {"name": "pageSize", "type": "Integer", "desc": "每页条数"},
        {"name": "pageTotal", "type": "int", "desc": "信息总条数"},
        {"name": "pageFound", "type": "int", "desc": "信息总条数"},
        {"name": "totalPage", "type": "int", "desc": "总页数"},
    ],
    "MiniBean": [
        {"name": "code", "type": "Integer", "desc": "枚举编码"},
        {"name": "description", "type": "String", "desc": "枚举描述"},
    ],
}


# ─────────────────────────────────────────────
# 文件搜索工具
# ─────────────────────────────────────────────

def find_java_root() -> Path:
    if not JAVA_ROOTS[0].exists():
        print(f"Error: 找不到 Java 源码目录 {JAVA_ROOTS[0]}，请在 Java 工程根目录下运行本脚本", file=sys.stderr)
        sys.exit(1)
    return JAVA_ROOTS[0]


def find_all_java_files() -> List[Path]:
    """动态发现所有模块的 Java 源文件。

    发现策略：
    1. 始终包含 api/src/main/java（接口/DTO 定义所在）
    2. 递归扫描 api/src/main/java/com/zhaopin/ 下的各级子包目录名（如 a/jobhunt）
    3. 对每个子包名，检查同级目录下是否有 {模块名}/src/main/java，存在则加入搜索路径
    4. 结果缓存在 JAVA_ROOTS 中，避免重复扫描
    """
    global JAVA_ROOTS
    if not JAVA_ROOTS:
        roots = [Path("api/src/main/java")]
        api_pkg = Path("api/src/main/java/com/zhaopin")
        stack = [api_pkg] if api_pkg.exists() else []
        while stack:
            pkg_dir = stack.pop()
            for sub in sorted(pkg_dir.iterdir()):
                if sub.is_dir():
                    module_path = Path(f"{sub.name}/src/main/java")
                    if module_path.exists() and module_path not in roots:
                        roots.append(module_path)
                    stack.append(sub)
        JAVA_ROOTS = roots
    files = []
    for root in JAVA_ROOTS:
        if root.exists():
            files.extend(root.rglob("*.java"))
    return files


def find_thrift_interface_files(java_files: List[Path]) -> List[Path]:
    result = []
    for f in java_files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        if "@ThriftInterface" in text:
            result.append(f)
    return result


def find_impl_files(java_files: List[Path]) -> List[Path]:
    """收集实现类文件：文件名以 Impl 结尾且类声明含 implements。"""
    result = []
    for f in java_files:
        if not f.name.endswith("Impl.java"):
            continue
        text = f.read_text(encoding="utf-8", errors="ignore")
        if re.search(r'\bclass\s+\w+Impl\b[\s\S]*?\bimplements\b', text):
            result.append(f)
    return result


_CLASS_INDEX: Optional[dict] = None


def _build_class_index(java_files: List[Path]) -> dict:
    """扫描所有 Java 文件，建立 '类名' → 文件路径 映射（取首个定义处）。"""
    index = {}
    for f in java_files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'\b(?:class|interface|enum)\s+(\w+)', text):
            name = m.group(1)
            if name not in index:
                index[name] = f
    return index


def find_class_file(class_name: str, java_files: List[Path]) -> Optional[Path]:
    """按类名查找 Java 文件（匹配 'class ClassName' 或 'interface ClassName'）。
    内部构建类名索引，避免每个类名重复全库扫描。"""
    global _CLASS_INDEX
    if _CLASS_INDEX is None:
        _CLASS_INDEX = _build_class_index(java_files)
    return _CLASS_INDEX.get(class_name)


# ─────────────────────────────────────────────
# 方法签名解析
# ─────────────────────────────────────────────

def find_matching_paren(text: str, open_idx: int) -> int:
    """从 text[open_idx] == '(' 开始配平括号，返回匹配的 ')' 索引；未配平返回 -1。"""
    depth = 0
    for i in range(open_idx, len(text)):
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return i
    return -1


def _match_type_prefix(text: str, pos: int) -> Optional[Tuple[str, int]]:
    """从 text[pos] 开始匹配一个 Java 类型（支持嵌套泛型如 PageResult<List<Results>>），
    返回 (类型字符串, 结束位置)；匹配失败返回 None。"""
    m = re.match(r'\w+', text[pos:])
    if not m:
        return None
    end = pos + m.end()
    if end < len(text) and text[end] == '<':
        depth = 0
        i = end
        while i < len(text):
            ch = text[i]
            if ch == '<':
                depth += 1
            elif ch == '>':
                depth -= 1
                if depth == 0:
                    return text[pos:i + 1], i + 1
            i += 1
        return None  # 泛型尖括号未配平
    return text[pos:end], end


def _parse_last_param_type(params_clean: str) -> Optional[str]:
    """从清理注解后的参数串中解析最后一个参数的类型（支持嵌套泛型 List<Results>），
    失败返回 None。"""
    pm = re.search(r'(\w+)\s*$', params_clean)
    if not pm:
        return None
    tail = params_clean[:pm.start()].rstrip()
    if not tail:
        return None
    if tail.endswith('>'):
        # 泛型结尾：向前配平尖括号找到类型起始
        depth = 0
        i = len(tail) - 1
        while i >= 0:
            if tail[i] == '>':
                depth += 1
            elif tail[i] == '<':
                depth -= 1
                if depth == 0:
                    break
            i -= 1
        if i < 0:
            return None
        start = i
    else:
        mw = re.search(r'\w+$', tail)
        if not mw:
            return None
        start = mw.start()
    type_str = tail[start:].strip()
    return type_str if type_str else None


def parse_method_signature(text: str, method_name: str) -> Optional[Tuple[str, str]]:
    """
    从接口文件文本中解析方法签名，返回 (request_type, response_type)。
    匹配形如：ResponseType methodName(@... RequestType request) throws XxxException;
    支持嵌套泛型返回类型（如 PageResult<List<Results>>）；无参方法 request_type 返回 None。
    """
    for m in re.finditer(rf'\b{re.escape(method_name)}\s*\(', text):
        close_idx = find_matching_paren(text, m.end() - 1)
        if close_idx == -1:
            continue
        params_str = text[m.end():close_idx].strip()
        # 接口声明结尾仅允许 ; 或 throws ... ;（排除方法调用等误匹配）
        tail_end = text.find('\n', close_idx)
        tail = text[close_idx + 1: tail_end if tail_end != -1 else len(text)]
        if not re.match(r'^\s*(?:throws\s+[\w\s,]+)?\s*;', tail):
            continue
        # 从行首到方法名之间解析返回类型（跳过修饰符）
        line_start = text.rfind('\n', 0, m.start()) + 1
        head = text[line_start:m.start()]
        head_clean = re.sub(
            r'^\s*(?:public|private|protected|static|final|default|abstract)\s+', '', head).lstrip()
        parsed = _match_type_prefix(head_clean, 0)
        if not parsed:
            continue
        response_type, type_end = parsed
        if head_clean[type_end:].strip():
            continue  # 类型与方法名之间只能有空白
        if not params_str:
            return None, response_type
        params_clean = re.sub(r'@\w+(?:\([^)]*\))?', '', params_str).strip()
        if not params_clean:
            return None, response_type
        request_type = _parse_last_param_type(params_clean)
        if not request_type:
            continue
        return request_type, response_type
    return None


def parse_impl_method_signature(text: str, method_name: str) -> Optional[Tuple[str, str]]:
    """
    从实现类文件文本中解析方法签名，返回 (request_type, response_type)。
    支持：public 修饰、跨行参数、参数注解（@RequestBody @ApiParam(...)）、throws 子句、方法体 {。
    支持嵌套泛型返回类型（如 PageResult<List<Results>>）。
    无参方法 request_type 返回 None；void 方法 response_type 为 "void"。
    """
    for m in re.finditer(rf'\b{re.escape(method_name)}\s*\(', text):
        close_idx = find_matching_paren(text, m.end() - 1)
        if close_idx == -1:
            continue
        params_str = text[m.end():close_idx].strip()
        # 实现类方法声明后跟 {（或 throws ... {），方法调用结尾为 ;
        tail_end = text.find('\n', close_idx)
        tail = text[close_idx + 1: tail_end if tail_end != -1 else len(text)]
        if not re.match(r'^\s*(?:throws\s+[\w\s,]+)?\s*\{', tail):
            continue
        # 行首到方法名之间须有访问修饰符，且类型与方法名之间只有空白
        line_start = text.rfind('\n', 0, m.start()) + 1
        head = text[line_start:m.start()]
        mod_m = re.match(r'^\s*(?:public|private|protected)\s+', head)
        if not mod_m:
            continue
        parsed = _match_type_prefix(head, mod_m.end())
        if not parsed:
            continue
        response_type, type_end = parsed
        if head[type_end:].strip():
            continue
        if not params_str:
            return None, response_type
        # 去掉参数注解（@Xxx 或 @Xxx(...)）
        params_clean = re.sub(r'@\w+(?:\([^)]*\))?', '', params_str).strip()
        if not params_clean:
            return None, response_type
        request_type = _parse_last_param_type(params_clean)
        if not request_type:
            continue
        return request_type, response_type
    return None


def _find_method_decl(text: str, method_name: str) -> Optional[re.Match]:
    """定位方法声明：优先匹配行首带访问修饰符的声明，
    找不到再退回首现位置（兼容接口中省略修饰符的方法）。"""
    m = re.search(
        rf'^\s*(?:public|private|protected)\s+[^{{;]*?\b{re.escape(method_name)}\s*\(',
        text, re.MULTILINE)
    if not m:
        m = re.search(rf'\b{re.escape(method_name)}\s*\(', text)
    return m


def _crosses_previous_method(between: str) -> bool:
    """判断候选注解/注释到方法声明之间的文本中是否存在上一方法体的
    结束标志（独立成行的 } 或行尾分号），存在则说明候选不属于当前方法。"""
    for ln in between.splitlines():
        s = ln.strip()
        if s and ('}' in s or s.endswith(';')):
            return True
    return False


def extract_method_javadoc(text: str, method_name: str) -> str:
    """提取方法声明前最近的 Javadoc 块，返回去掉符号后的纯文本。
    保留 @param/@return 行的描述部分，作为描述补充信息。"""
    m = _find_method_decl(text, method_name)
    if not m:
        return ""
    head = text[:m.start()]
    end = head.rfind('*/')
    if end == -1:
        return ""
    start = head.rfind('/**', 0, end)
    if start == -1:
        return ""
    # Javadoc 与声明之间隔了上一方法体/字段结束 → 该 Javadoc 不属于当前方法
    if _crosses_previous_method(head[end + 2:m.start()]):
        return ""
    block = head[start:end]
    lines = []
    for ln in block.splitlines():
        ln = ln.strip()
        if not ln or ln == '*/':
            continue
        ln = re.sub(r'^/\*+\s*', '', ln)
        ln = re.sub(r'^\*\s*', '', ln)
        ln = re.sub(r'\s*\*/$', '', ln)
        if not ln:
            continue
        if ln.startswith('@param') or ln.startswith('@return'):
            # 去掉 {@link Xxx } 链接语法后再取描述部分
            ln_clean = re.sub(r'\{@link\s+([^}\s]+)\s*\}', r'\1', ln)
            parts = ln_clean.split(maxsplit=2)
            if ln_clean.startswith('@param'):
                # @param 参数名 [描述]：无描述时跳过
                desc = parts[2] if len(parts) > 2 else ''
            else:
                # @return [描述]：仅类型名时视为无描述跳过
                desc = parts[1] if len(parts) > 1 else ''
                if desc and re.fullmatch(r'[A-Za-z_][\w.]*', desc):
                    desc = ''
            desc = desc.strip()
            if desc:
                lines.append(desc)
        elif not ln.startswith('@'):
            lines.append(ln)
    return ' '.join(lines).strip()


def first_sentence(s: str) -> str:
    """取文本第一句（按中文句号或问号/感叹号切分），无标点时返回整段。
    先按 <p>/<br>/换行截断，避免 Javadoc 段落标签混入标题。"""
    s = s.strip()
    if not s:
        return ""
    for sep in ('<p>', '<br', '\n'):
        idx = s.find(sep)
        if idx != -1:
            s = s[:idx].strip()
            break
    if not s:
        return ""
    for sep in ('。', '？', '！'):
        idx = s.find(sep)
        if idx != -1:
            return s[:idx + 1].strip()
    return s


def extract_api_operation(text: str, method_name: str) -> Tuple[Optional[str], Optional[str]]:
    """提取方法声明前最近的 @ApiOperation(value=..., notes=...)，返回 (value, notes)。"""
    m = _find_method_decl(text, method_name)
    if not m:
        return None, None
    head = text[:m.start()]
    idx = head.rfind('@ApiOperation')
    if idx == -1:
        return None, None
    # 注解与声明之间隔了上一方法体/字段结束 → 该注解不属于当前方法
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
    """提取 implements 后的第一个接口名。"""
    m = re.search(r'\bimplements\s+([\w\s,]+?)\s*\{', text)
    if not m:
        return None
    candidates = [c.strip() for c in m.group(1).split(',') if c.strip()]
    return candidates[0] if candidates else None


# ─────────────────────────────────────────────
# route 提取
# ─────────────────────────────────────────────

def find_thrift_service_route(text: str) -> Optional[str]:
    """从 @ThriftService(group=..., service=...) 注解提取 service 属性值。"""
    m = re.search(r'@ThriftService\s*\(([^)]*)\)', text, re.DOTALL)
    if not m:
        return None
    sm = re.search(r'\bservice\s*=\s*"([^"]+)"', m.group(1))
    return sm.group(1) if sm else None


def find_impl_route(service_name: str, java_files: List[Path]) -> Optional[str]:
    """在实现类（XxxServiceImpl）中查找 @ThriftService 注解的 service 属性。
    实现类可能在 jobhunt 等非 api 模块，java_files 已包含 jobhunt 模块文件。"""
    candidates = (f"{service_name}Impl", service_name)
    for candidate in candidates:
        f = find_class_file(candidate, java_files)
        if not f:
            continue
        route = find_thrift_service_route(f.read_text(encoding="utf-8", errors="ignore"))
        if route:
            return route
    return None


def find_request_mapping_route(text: str) -> Optional[str]:
    """从 @RequestMapping 注解提取路径。
    支持三种写法：
    - @RequestMapping("/cli")
    - @RequestMapping(path = "/cli")
    - @RequestMapping(value = "/cli") """
    m = re.search(r'@RequestMapping\s*\(([^)]*)\)', text, re.DOTALL)
    if not m:
        return None
    inner = m.group(1).strip()
    # path = "..." 或 value = "..."
    pm = re.search(r'(?:path|value)\s*=\s*"([^"]+)"', inner)
    if pm:
        return pm.group(1)
    # 裸字符串：@RequestMapping("/cli")
    bm = re.search(r'"([^"]+)"', inner)
    if bm:
        return bm.group(1)
    # method 属性单独出现（如 @RequestMapping(method = RequestMethod.POST)），无路径
    return None


def find_impl_mapping_route(service_name: str, java_files: List[Path]) -> Optional[str]:
    """在实现类中查找 @RequestMapping 注解的路径。
    作为 @ThriftService 未找到时的 fallback。"""
    candidates = (f"{service_name}Impl", service_name)
    for candidate in candidates:
        f = find_class_file(candidate, java_files)
        if not f:
            continue
        route = find_request_mapping_route(f.read_text(encoding="utf-8", errors="ignore"))
        if route:
            return route
    return None


# ─────────────────────────────────────────────
# 字段声明提取
# ─────────────────────────────────────────────

def _collect_field_desc(lines: List[str], anchor: int) -> Tuple[Optional[str], Optional[str]]:
    """从锚点行（@ThriftField 或字段声明）向上收集字段描述。
    返回 (javadoc 文本, @ApiModelProperty value)，javadoc 优先；两者皆无返回 (None, None)。"""
    # 向前收集 Javadoc 注释（/** ... */）
    javadoc_lines = []
    j = anchor - 1
    # 跳过纯注解行（同行写字段声明的行不跳，避免误继承上一字段的注释）
    while j >= 0 and re.match(r'@\w+', lines[j].strip()) \
            and not re.search(r'(?:private|protected|public)\s+', lines[j].strip()):
        j -= 1
    # 收集 /** ... */ 块
    if j >= 0 and lines[j].strip().endswith('*/'):
        end_j = j
        while j >= 0 and '/**' not in lines[j]:
            j -= 1
        if j >= 0 and '/**' in lines[j]:
            comment_block = lines[j:end_j + 1]
            # 提取注释文字，去掉 /** */ * 等符号
            texts = []
            for cl in comment_block:
                cl = cl.strip()
                if not cl or cl == '*/':
                    continue
                # 去掉开头的注释标记：/**、/*、*
                cl = re.sub(r'^/\*+\s*', '', cl)
                cl = re.sub(r'^\*\s*', '', cl)
                # 去掉结尾的注释标记：*/
                cl = re.sub(r'\s*\*/$', '', cl)
                if cl and not cl.startswith('@'):
                    texts.append(cl)
            if texts:
                javadoc_lines = texts
    # 收集 @ApiModelProperty(value=...) 作为 desc 回退（javadoc 缺失时使用）
    # 只扫描锚点行上方的纯注解行，取最近的 @ApiModelProperty，避免误取其他字段
    # 注意：直接匹配 value="..."，不做括号配对，兼容 value 中含英文括号的注释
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


def extract_swagger_fields(text: str) -> list[dict]:
    """纯 Swagger DTO（类中无 @ThriftField）：按声明顺序提取所有字段。
    desc 优先 javadoc，缺失回退 @ApiModelProperty value；index 按声明顺序 1..N。
    跳过 static 字段（常量/serialVersionUID）与方法签名。"""
    lines = text.splitlines()
    fields = []
    index = 0
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        # 仅识别访问修饰符开头的字段声明：排除内部类/接口声明、含 '(' 的方法、static 常量
        if re.match(r'(?:private|protected|public)\s+', line) \
                and not re.match(r'(?:private|protected|public)\s+(?:class|interface|enum)\b', line) \
                and '(' not in line and 'static' not in line:
            m = re.match(
                r'(?:private|protected|public)\s+(?:final\s+|transient\s+|volatile\s+)*([\w<>.\[\],]+?)\s+(\w+)\s*(?:=|;)',
                line)
            if m:
                field_type = m.group(1).strip()
                field_name = m.group(2).strip()
                javadoc_text, api_value = _collect_field_desc(lines, i)
                index += 1
                fields.append({
                    'index': index,
                    'name': field_name,
                    'type': field_type,
                    'required': False,
                    'javadoc': javadoc_text or api_value or '',
                })
        i += 1
    return fields


def extract_fields(text: str) -> list[dict]:
    """
    提取字段声明。类中有 @ThriftField 时只提取 Thrift 字段（index 取注解序号）；
    类中无 @ThriftField（纯 Swagger DTO）时回退提取所有字段（index 按声明顺序）。
    返回列表，每项：{index, name, type, required, javadoc}
    """
    if '@ThriftField' not in text:
        return extract_swagger_fields(text)
    lines = text.splitlines()
    fields = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        # 识别 @ThriftField 行
        if re.match(r'@ThriftField', line):
            thrift_line = line

            javadoc_text, api_value = _collect_field_desc(lines, i)
            javadoc_lines = [javadoc_text] if javadoc_text else []

            # 向后找字段声明行（兼容同行：@ThriftField(1) private Long id; 与分行两种写法）
            k = i
            if not re.search(r'(?:private|protected|public)\s+', lines[k].strip()):
                k += 1
                # 顺带检查 @ThriftField 下方到字段声明之间的注解行（@ThriftField 在 @ApiModelProperty 之上的写法）
                while k < len(lines) and not re.match(r'(?:private|protected|public)\s+', lines[k].strip()):
                    if api_value is None and lines[k].strip().startswith('@ApiModelProperty'):
                        vm = re.search(r'value\s*=\s*"([^"]*)"', lines[k], re.S)
                        if vm:
                            api_value = vm.group(1).strip()
                    k += 1
            if not javadoc_lines and api_value:
                javadoc_lines = [api_value]
            if k < len(lines):
                decl_line = lines[k].strip().rstrip(';').strip()
                # 同行时截取访问修饰符之后的部分，去掉 @ThriftField 前缀
                dm = re.search(r'(?:private|protected|public)\s+', decl_line)
                declaration = decl_line[dm.start():] if dm else decl_line
                # 提取 required
                required = bool(re.search(r'requiredness\s*=\s*Requiredness\.REQUIRED', thrift_line))
                # 提取 ThriftField index
                idx_m = re.search(r'@ThriftField\((\d+)', thrift_line)
                index = int(idx_m.group(1)) if idx_m else 0
                # 提取字段名和类型
                decl_m = re.match(
                    r'(?:private|protected|public)\s+([\w<>\[\], ]+?)\s+(\w+)$',
                    declaration
                )
                if decl_m:
                    field_type = decl_m.group(1).strip()
                    field_name = decl_m.group(2).strip()
                    fields.append({
                        'index': index,
                        'name': field_name,
                        'type': field_type,
                        'required': required,
                        'javadoc': ' '.join(javadoc_lines),
                    })
                i = k + 1
                continue
        i += 1
    return fields


def get_parent_class(text: str) -> Optional[str]:
    """提取父类名（extends XxxClass）。"""
    m = re.search(r'\bextends\s+(\w+)', text)
    return m.group(1) if m else None


def resolve_nested_type(field_type: str, java_files: Optional[List[Path]] = None) -> Optional[str]:
    """
    从字段类型中提取嵌套类名（DTO/Request 后缀、公共类型白名单、工程内自定义类）。
    List<XxxDTO> → XxxDTO；XxxRequest → XxxRequest；Page/PageInfo/MiniBean → 自身；
    Long/String/Integer 等基础类型 → None
    """
    m = re.search(r'<(\w+)>', field_type)
    if m:
        inner = m.group(1)
        if inner.endswith('DTO') or inner.endswith('Request') or inner in COMMON_NESTED_TYPES:
            return inner
        if java_files and find_class_file(inner, java_files):
            return inner  # 工程内自定义类（如 plat.Results）也展开
    if (field_type.endswith('DTO') or field_type.endswith('Request')
            or field_type in COMMON_NESTED_TYPES):
        return field_type
    if java_files and find_class_file(field_type, java_files):
        return field_type
    return None


# ─────────────────────────────────────────────
# DTO 字段收集（JSON 骨架）
# ─────────────────────────────────────────────

def collect_request_dto(class_name: str, java_files: List[Path]) -> List[Tuple[str, List[dict]]]:
    """
    递归收集 Request DTO 字段（父类字段在前，子类字段在后）。
    返回：[(class_name, fields), ...]，父类在前
    """
    chain = []  # [(class_name, text)]

    current = class_name
    while current:
        f = find_class_file(current, java_files)
        if not f:
            print(f"WARN: 找不到 {current}.java，父类字段可能缺失", file=sys.stderr)
            break
        text = f.read_text(encoding="utf-8", errors="ignore")
        parent = get_parent_class(text)
        chain.append((current, text))
        current = parent
        if current in [c[0] for c in chain]:
            break  # 防止循环

    # 反转：从最顶层父类往下
    chain.reverse()
    return [(cname, extract_fields(text)) for cname, text in chain]


def build_field_params(fields: List[dict], java_files: List[Path],
                       visited: Optional[frozenset] = None, with_index: bool = False) -> list:
    """把 extract_fields 结果转为 JSON 参数列表；嵌套类型递归展开 children（不限制层数）。
    with_index=True 输出 request 结构（含 index/required），否则输出 response 结构。
    visited 按路径传递（frozenset），只防路径上循环引用，兄弟节点可重复展开。"""
    visited = visited if visited is not None else frozenset()
    params = []
    for f in fields:
        nested = resolve_nested_type(f['type'], java_files)
        children = build_children(nested, java_files, visited) if nested else []
        if with_index:
            params.append({
                "index": f['index'],
                "name": f['name'],
                "type": f['type'],
                "required": f['required'],
                "desc": f['javadoc'] or COMMON_FIELD_DESC.get(f['name'], ''),
                "children": children,
            })
        else:
            params.append({
                "name": f['name'],
                "type": f['type'],
                "desc": f['javadoc'] or COMMON_FIELD_DESC.get(f['name'], ''),
                "children": children,
            })
    return params


def build_children(class_name: str, java_files: List[Path], visited: frozenset) -> list:
    """构建嵌套类的 children 参数列表，不限制嵌套层数，支持 extends 继承（父类字段在前、子类在后）。
    白名单类型直接取固定结构；其余查源码递归展开，visited 集合防路径循环引用。"""
    if class_name in COMMON_NESTED_TYPES:
        return [{"name": c["name"], "type": c["type"], "desc": c["desc"], "children": []}
                for c in COMMON_NESTED_TYPES[class_name]]
    if class_name in visited:
        return []
    visited = visited | {class_name}
    # 沿 extends 链收集源码（父类字段在前、子类字段在后），与 Request 侧 collect_request_dto 对齐
    chain = []  # [(class_name, text)]
    current = class_name
    while current:
        f = find_class_file(current, java_files)
        if not f:
            print(f"WARN: 找不到 {current}.java，父类字段可能缺失", file=sys.stderr)
            break
        text = f.read_text(encoding="utf-8", errors="ignore")
        parent = get_parent_class(text)
        chain.append((current, text))
        current = parent
        if current in [c[0] for c in chain]:
            break  # 防止循环继承
    chain.reverse()
    fields = []
    for _cname, text in chain:
        fields.extend(extract_fields(text))
    return build_field_params(fields, java_files, visited)


def build_request_params(request_groups: List[Tuple[str, List[dict]]], java_files: List[Path]) -> list:
    """父类字段在前、子类字段在后，扁平合并为 JSON 参数列表；嵌套 DTO/Request 递归展开。"""
    params = []
    visited = frozenset()
    for _cname, fields in request_groups:
        params.extend(build_field_params(fields, java_files, visited, with_index=True))
    return params


def parse_generic_outer(type_str: str) -> Tuple[str, List[str]]:
    """解析类型的外层名与泛型参数列表：
    PageResult<List<Results>> → ('PageResult', ['List<Results>'])；无泛型 → (类型, [])。"""
    type_str = type_str.strip()
    m = re.match(r'(\w+)(?:<(.*)>)?$', type_str, re.DOTALL)
    if not m:
        return type_str, []
    outer = m.group(1)
    inner = m.group(2) or ''
    args = []
    if inner:
        depth = 0
        cur = ''
        for ch in inner:
            if ch == '<':
                depth += 1
            elif ch == '>':
                depth -= 1
            if depth == 0 and ch == ',':
                args.append(cur.strip())
                cur = ''
            else:
                cur += ch
        if cur.strip():
            args.append(cur.strip())
    return outer, args


def build_response_tree(class_name: str, java_files: List[Path],
                        visited: Optional[frozenset] = None) -> list:
    """
    递归构建 Response 参数树：嵌套 DTO 展开为 children，不限制层数。
    支持嵌套泛型返回类型（如 PageResult<List<Results>>）：外层类展开字段，
    泛型占位符字段（T/E）替换为实际泛型参数后再递归展开。
    返回 param dict 列表：{name, type, desc, children}
    """
    if visited is None:
        visited = frozenset()
    outer, type_args = parse_generic_outer(class_name)
    params = build_children(outer, java_files, visited)
    if type_args:
        for p in params:
            if re.fullmatch(r'[A-Z]', p['type']) and type_args:
                p['type'] = type_args[0]
                nested = resolve_nested_type(p['type'], java_files)
                p['children'] = build_children(nested, java_files, visited) if nested else []
    return params


# ─────────────────────────────────────────────
# 示例值与 AI 补充提示（自动生成，仅补空不覆盖人工值）
# ─────────────────────────────────────────────

def extract_http_mapping(text: str, method_name: str) -> Optional[str]:
    """提取方法声明前最近的 @PostMapping/@GetMapping/@PutMapping/@DeleteMapping 注解（实现类写法）。
    返回 'POST'/'GET'/'PUT'/'DELETE'；@RequestMapping 仅当带 method 属性时解析，否则返回 None 回退推断。"""
    m = _find_method_decl(text, method_name)
    if not m:
        return None
    head = text[:m.start()]
    for ann, http in (('@PostMapping', 'POST'), ('@PutMapping', 'PUT'),
                      ('@DeleteMapping', 'DELETE'), ('@GetMapping', 'GET')):
        idx = head.rfind(ann)
        if idx == -1:
            continue
        # 注解与声明之间隔了上一方法体 → 该注解不属于当前方法
        if _crosses_previous_method(head[idx + len(ann):m.start()]):
            continue
        return http
    # @RequestMapping(method = RequestMethod.POST) 写法
    idx = head.rfind('@RequestMapping')
    if idx != -1 and not _crosses_previous_method(head[idx + len('@RequestMapping'):m.start()]):
        rm = re.search(r'method\s*=\s*RequestMethod\.(\w+)', head[idx:m.start()])
        if rm:
            return rm.group(1).upper()
    return None


def infer_http_method(method_name: str) -> str:
    """按方法名前缀推断 HTTP 方法：get/list/query/find/search 前缀 → GET，其余 POST。"""
    if re.match(r'^(get|list|query|find|search)', method_name):
        return 'GET'
    return 'POST'


def scalar_example_value(typ: str, name: str) -> object:
    """按字段类型 + 名称语义生成示例值（先类型后语义）。"""
    typ_base = typ.split('.')[-1]
    lower = name.lower()
    if 'boolean' in typ_base.lower():
        return True
    if typ_base in ('Long', 'Integer', 'Short', 'int', 'long', 'short', 'Byte'):
        if typ_base in ('Long', 'long') and ('time' in lower or 'date' in lower):
            return 1753948800000  # 2026-08-01 00:00:00 毫秒时间戳
        if any(k in lower for k in ('amount', 'price', 'cost', 'salary')):
            return 10000
        if 'scale' in lower:
            return 100
        if any(k in lower for k in ('status', 'type', 'flag', 'count')):
            return 1
        if 'page' in lower and 'size' in lower:
            return 20
        return 1
    if typ_base == 'BigDecimal':
        return '10000.00'
    if typ_base in ('Double', 'Float'):
        return 1.5
    if 'date' in lower and 'time' not in lower:
        return '2026-08-01'
    if 'time' in lower:
        return '2026-08-01 10:00:00'
    if 'quarter' in lower:
        return '2026-Q2'
    if 'url' in lower:
        return 'https://example.com/file.png'
    if 'code' in lower:
        return 'CODE001'
    if 'name' in lower:
        return '示例名称'
    if any(k in lower for k in ('reason', 'remark', 'desc', 'content', 'solution',
                                'demand', 'difficulty', 'config', 'material',
                                'message', 'prompt', 'suggestion')):
        return '示例说明'
    if 'mobile' in lower or 'phone' in lower:
        return '13800000000'
    if 'id' in lower:
        return '1'
    return '示例'


def build_example(params: list) -> dict:
    """按参数结构递归生成 JSON 示例：List<标量>→单元素数组，嵌套 DTO→子对象。"""
    scalar_types = ('String', 'Long', 'Integer', 'Short', 'BigDecimal', 'Double', 'Float',
                    'Boolean', 'boolean', 'int', 'long', 'short', 'Byte')
    out = {}
    for p in params:
        name = p['name']
        typ = p['type']
        children = p.get('children') or []
        m = re.match(r'List<(.+)>', typ)
        if m:
            inner = m.group(1)
            if inner in scalar_types:
                out[name] = [scalar_example_value(inner, name)]
            elif children:
                out[name] = [build_example(children)]
            else:
                out[name] = [{}]
        elif children:
            out[name] = build_example(children)
        else:
            out[name] = scalar_example_value(typ, name)
    return out


def collect_ai_todo(data: dict) -> list:
    """收集需要 AI 在 Step 2 审查补充的项（title/description 缺失、desc 为空字段）。"""
    todos = []
    if not data.get('title'):
        todos.append('title 缺失')
    if not data.get('description'):
        todos.append('description 缺失')

    def walk(params, prefix):
        for p in params:
            full = f"{prefix}.{p['name']}" if prefix else p['name']
            if not (p.get('desc') or '').strip():
                todos.append(f"字段 {full} desc 为空")
            walk(p.get('children') or [], full)

    walk(data.get('request_params') or [], 'req')
    walk(data.get('response_params') or [], 'resp')
    return todos


# ─────────────────────────────────────────────
# 方法解析（impl 优先，注释不全回退父级接口）
# ─────────────────────────────────────────────

def list_service_methods(service_name: str, java_files: List[Path]) -> List[str]:
    """列出 Thrift 接口的所有方法名。service_name 可传接口名（ResumeDirectionService）或实现类名（ResumeDirectionServiceImpl）。"""
    base = service_name[:-4] if service_name.endswith("Impl") else service_name
    f = find_class_file(base, java_files)
    if not f:
        print(f"Error: 找不到接口 {base} 或其实现类 {service_name}", file=sys.stderr)
        sys.exit(1)
    text = f.read_text(encoding="utf-8", errors="ignore")
    methods = []
    for m in re.finditer(r'(\w+)\s*\(', text):
        name = m.group(1)
        if name in methods:
            continue
        if parse_method_signature(text, name) or parse_impl_method_signature(text, name):
            methods.append(name)
    if not methods:
        print(f"Error: 接口 {base} 中未解析出任何方法", file=sys.stderr)
        sys.exit(1)
    return methods


def resolve_method(method_name: str, impl_files: List[Path],
                   interface_files: List[Path], java_files: List[Path]) -> Optional[dict]:
    """
    解析一个方法：优先在实现类中查找，注释不全时回退到 implements 的父级接口。
    返回 dict：{service_name, request_type, response_type, title, description, route}
    找不到返回 None。
    """
    # ── 1. impl 优先 ──
    for f in impl_files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        result = parse_impl_method_signature(text, method_name)
        if not result:
            continue
        request_type, response_type = result
        impl_name = f.stem

        # service 名：优先 implements 接口名，其次 impl 类名去 Impl 后缀
        iface_name = get_implemented_interface(text)
        service_name = iface_name or (impl_name[:-4] if impl_name.endswith("Impl") else impl_name)

        # route：优先实现类的 @ThriftService，找不到时回退 @RequestMapping
        route = find_thrift_service_route(text) or find_request_mapping_route(text)

        # 注释：@ApiOperation 优先，Javadoc 兜底
        value, notes = extract_api_operation(text, method_name)
        impl_javadoc = extract_method_javadoc(text, method_name)
        title = first_sentence(value or impl_javadoc)
        description = notes or value or impl_javadoc

        # 注释不全 → 找 implements 的父级接口，用接口方法 Javadoc 补充
        iface_javadoc = ""
        if iface_name:
            iface_file = find_class_file(iface_name, java_files)
            if iface_file:
                iface_javadoc = extract_method_javadoc(
                    iface_file.read_text(encoding="utf-8", errors="ignore"), method_name)
        if not title and iface_javadoc:
            title = first_sentence(iface_javadoc)
        if (not description or description == title) and iface_javadoc:
            description = iface_javadoc

        return {
            "service_name": service_name,
            "request_type": request_type,
            "response_type": response_type,
            "title": title,
            "description": description,
            "route": route,
            "http_mapping": extract_http_mapping(text, method_name),
        }

    # ── 2. 接口回退（实现类中未找到方法）──
    for f in interface_files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        result = parse_method_signature(text, method_name)
        if not result:
            continue
        request_type, response_type = result
        class_m = re.search(r'\binterface\s+(\w+)', text)
        service_name = class_m.group(1) if class_m else f.stem

        route = find_thrift_service_route(text) or find_impl_route(service_name, java_files) or find_impl_mapping_route(service_name, java_files)
        javadoc = extract_method_javadoc(text, method_name)

        return {
            "service_name": service_name,
            "request_type": request_type,
            "response_type": response_type,
            "title": first_sentence(javadoc),
            "description": javadoc,
            "route": route,
            "http_mapping": extract_http_mapping(text, method_name),
        }

    return None


# ─────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="从 Java Thrift 接口源码提取方法 DTO，生成 api_data.json 骨架（impl 优先查找）")
    parser.add_argument("methods", nargs="*", help="方法名；支持多个（批量）。"
                        "单方法输出 api_data.json，批量输出 api_data_<method>.json")
    parser.add_argument("--service", help="Thrift 接口名（如 ResumeDirectionService），自动提取该接口全部方法")
    args = parser.parse_args()

    java_files = find_all_java_files()

    # 确定方法列表
    methods = list(args.methods)
    if args.service:
        methods = list_service_methods(args.service, java_files)
        print(f"--service {args.service}: 共 {len(methods)} 个方法 {methods}")
    if not methods:
        parser.print_usage(file=sys.stderr)
        sys.exit(1)

    interface_files = find_thrift_interface_files(java_files)
    impl_files = find_impl_files(java_files)
    if not interface_files:
        print(f"Error: 在以下目录均未找到任何 @ThriftInterface 接口文件：{JAVA_ROOTS}", file=sys.stderr)
        sys.exit(1)

    batch = len(methods) > 1 or bool(args.service)
    failed = []
    ai_todos = {}

    for method_name in methods:
        resolved = resolve_method(method_name, impl_files, interface_files, java_files)
        if not resolved:
            failed.append(method_name)
            print(f"[FAIL] {method_name}: 未找到方法，请检查方法名或确认当前目录为 Java 工程根目录", file=sys.stderr)
            continue

        service_name = resolved["service_name"]
        request_type = resolved["request_type"]
        response_type = resolved["response_type"]
        title = resolved["title"]
        description = resolved["description"]
        route = resolved["route"]

        # 提取 Request DTO 字段（递归父类）与 Response 参数树（递归嵌套）
        request_groups = collect_request_dto(request_type, java_files) if request_type else []
        request_params = build_request_params(request_groups, java_files) if request_groups else []
        response_params = (build_response_tree(response_type, java_files)
                           if response_type and response_type != "void" else [])

        if not route:
            print(
                "Error: 未找到 @ThriftService(service=...) 注解，route 已留空。\n"
                "请向用户确认实际路由后填入 api_data.json 的 route 字段。",
                file=sys.stderr,
            )

        data = {
            "title": title,
            "service_name": service_name,
            "method_name": method_name,
            "route": f"/{route}" if route else "",
            "http_method": "",
            "description": description,
            "request_params": request_params,
            "response_params": response_params,
            "request_example": "",
            "response_example": "",
        }

        out_file = Path(OUTPUT_FILE) if not batch else Path(f"api_data_{method_name}.json")

        # 仅补空：http_method 与示例值只在为空时填充，绝不覆盖已有人工值。
        # 骨架字段每次重新生成；这三个字段若已有文件中有值则优先保留。
        prev = {}
        if out_file.exists():
            try:
                prev = json.loads(out_file.read_text(encoding="utf-8"))
            except Exception:
                prev = {}
        # http_method：已有文件保留 → 实现类 HTTP 注解 → 前缀推断
        data["http_method"] = (prev.get("http_method") or resolved.get("http_mapping")
                               or infer_http_method(method_name))
        data["request_example"] = prev.get("request_example") or json.dumps(
            build_example(data["request_params"]), ensure_ascii=False, indent=2)
        data["response_example"] = prev.get("response_example") or json.dumps(
            build_example(data["response_params"]), ensure_ascii=False, indent=2)
        ai_todos[method_name] = collect_ai_todo(data)

        with open(out_file, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

        # 输出摘要
        print(f"已生成 {out_file}")
        print(f"SERVICE: {service_name}.{method_name}")
        print(f"request: {request_type}（{len(data['request_params'])} 个字段）")
        print(f"response: {response_type}（{len(data['response_params'])} 个顶层字段）")
        if route:
            print(f"route: /{route}（来自 @ThriftService）")
        else:
            print("route: 未找到 @ThriftService，需要向用户确认后填写")

    if failed:
        print(f"\n共 {len(failed)} 个方法未找到: {failed}", file=sys.stderr)
        sys.exit(1)

    print("\n===== AI 补充提示（Step 2 审查，可选择性处理） =====")
    for method_name, todos in ai_todos.items():
        if todos:
            print(f"- {method_name}: {'；'.join(todos)}")
        else:
            print(f"- {method_name}: 无需补充")


if __name__ == "__main__":
    main()
