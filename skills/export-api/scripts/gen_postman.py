#!/usr/bin/env python3
"""
gen_postman.py — CLI 入口：Java Code → API Discovery → Postman Collection v2.1。

用法（在 Java 工程根目录下执行，或用 --root 指定工程目录）：
    python3 gen_postman.py --all                          # 扫描全部 Controller/@ThriftService
    python3 gen_postman.py --service TaskController       # 指定 Controller（类名/接口名/route）
    python3 gen_postman.py --service X --methods m1 m2    # 指定 Controller 的部分方法
    python3 gen_postman.py --methods createTask           # 全局按方法名过滤

    --root         工程根目录，默认当前目录
    -o, --output   输出文件，默认 <root>/.postman/<工程名>-api.postman_collection.json
    --title        Collection 名称，默认取工程根目录名
    --domain       服务域名（带协议，如 http://x.com），覆盖统一配置 export_api.projects；
                   不带协议时补 --scheme（--host 为旧别名）
    --request-path 网关路径前缀（如 /jobhunthero），覆盖统一配置 export_api.projects
    --scheme       协议，http 或 https，默认 http
    --no-external-jars  禁用从本地 Maven/Gradle 缓存加载 sources jar 展开外部 DTO（默认开启）

产物为 Postman Collection v2.1，可导入 Postman 与 ApiPost。
domain/requestPath 为 Collection 变量，导入后按环境自行配置；参数值以源码事实为准。
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path.home() / ".zhaopin"))

from api_discovery import ApiDefinition, DiscoveryError, discover  # noqa: E402
from postman_exporter import build_collection, build_environment, display_path  # noqa: E402
from team_config import cfg  # noqa: E402


def load_project_mapping(project_name: str):
    """按工程根目录名从统一配置 export_api.projects 查 (domain, requestPath)；domain 带协议。"""
    mapping = cfg("export_api.projects")
    entry = mapping.get(project_name) or {}
    return entry.get('domain'), entry.get('requestPath')


def normalize_domain(domain: str, scheme: str) -> str:
    """域名归一化为 domain 变量值：已带协议原样保留，否则补 scheme；去尾部斜杠。"""
    d = (domain or '').strip().rstrip('/')
    if not d:
        return ''
    if re.match(r'^https?://', d):
        return d
    return f'{scheme}://{d}'


def match_api(api: ApiDefinition, keyword: str) -> bool:
    kw = keyword.strip()
    base = kw[:-4] if kw.endswith('Impl') else kw
    for c in (api.folder, api.controller_class, api.route):
        if not c:
            continue
        if c == kw:
            return True
        c_base = c[:-4] if c.endswith('Impl') else c
        if c_base == base:
            return True
    return False


def filter_apis(apis, services, methods):
    if services:
        apis = [a for a in apis if any(match_api(a, kw) for kw in services)]
        missing = [kw for kw in services if not any(match_api(a, kw) for a in apis)]
        for kw in missing:
            print(f'WARN: 未找到匹配的 Controller: {kw}', file=sys.stderr)
    if methods:
        apis = [a for a in apis if a.method_name in methods]
    return apis


def render_report(result, apis, out_path: Path, env_path: Path,
                  domain_value: str, request_path_value: str, scheme_note: str) -> str:
    partial = [a for a in apis if a.partial_reasons]
    success = len(apis) - len(partial)
    lines = [
        'API Collection Generation Result',
        '',
        f'Controller scanned: {result.controllers_scanned}',
        f'API discovered: {len(apis)}',
        f'Successfully generated: {success}',
        f'Partially generated: {len(partial)}',
        '',
        'Generated:',
        str(out_path.resolve()),
        '',
        'Environment file (import together for 环境/Variables):',
        str(env_path.resolve()),
        '',
        'Importable to:',
        '- Postman',
        '- ApiPost (Postman Collection v2.1)',
        '',
        'Need manual configuration:',
        f'- domain（当前值: {domain_value or "空"}，来源: {scheme_note}）',
        f'- requestPath（当前值: {request_path_value or "空"}，网关前缀，URL 中显式可见）',
        '- 业务参数（路径变量与 query 参数值均留空，请按实际情况填写）',
    ]
    if partial:
        lines.append('')
        lines.append('Partially parsed APIs:')
        for a in partial:
            lines.append(f'- {a.http_method} {display_path(a.path)}')
            for r in a.partial_reasons:
                lines.append(f'    原因: {r}')
            if a.body is not None and a.body.example is None:
                lines.append('    产物: body 已写空骨架 {}（含 Content-Type），字段需手填')
    return '\n'.join(lines)


def main():
    parser = argparse.ArgumentParser(
        description='从 Java 工程源码生成 Postman Collection v2.1（可导入 Postman/ApiPost）')
    parser.add_argument('--all', action='store_true', help='扫描全部 Controller/@ThriftService')
    parser.add_argument('--service', action='append', default=[],
                        help='指定 Controller，可多次传入（类名/接口名/route）')
    parser.add_argument('--methods', nargs='*', default=[], help='方法名过滤（可跨 Controller）')
    parser.add_argument('--root', default='.', help='工程根目录，默认当前目录')
    parser.add_argument('-o', '--output', default=None,
                        help='输出文件，默认 <root>/.postman/<工程名>-api.postman_collection.json')
    parser.add_argument('--title', default=None, help='Collection 名称，默认取工程根目录名')
    parser.add_argument('--domain', '--host', dest='domain', default=None,
                        help='服务域名（带协议，如 http://x.com），覆盖统一配置 export_api.projects；'
                             '不带协议时补 --scheme；--host 为旧别名')
    parser.add_argument('--request-path', default=None,
                        help='网关路径前缀（如 /jobhunthero），覆盖统一配置 export_api.projects')
    parser.add_argument('--scheme', default='http', choices=['http', 'https'],
                        help='协议，默认 http')
    parser.add_argument('--no-external-jars', action='store_true',
                        help='禁用从本地 Maven/Gradle 缓存加载 sources jar 展开外部 DTO（默认开启）')
    args = parser.parse_args()

    if not args.all and not args.service and not args.methods:
        parser.print_usage(sys.stderr)
        print('Error: 至少指定 --all、--service 或 --methods 之一', file=sys.stderr)
        sys.exit(1)

    root = Path(args.root).resolve()
    try:
        result = discover(root, use_external_jars=not args.no_external_jars)
    except DiscoveryError as e:
        print(f'Error: {e}', file=sys.stderr)
        sys.exit(1)

    all_apis = result.apis
    if args.service or args.methods:
        all_apis = filter_apis(result.apis, args.service, args.methods or None)
    if not all_apis:
        print('Error: 未发现任何 API，请检查 Controller/方法名是否正确', file=sys.stderr)
        sys.exit(1)

    project_name = root.name
    cfg_domain, cfg_path = load_project_mapping(project_name)
    domain = (args.domain or '').strip() or (cfg_domain or '').strip()
    if domain:
        domain_source = '命令行 --domain' if args.domain else f'统一配置 export_api.projects 收录的 {project_name}'
    else:
        domain_source = f'{project_name} 未收录在统一配置 export_api.projects，domain 留空待手动配置'
    request_path = (args.request_path or '').strip() or (cfg_path or '')
    if request_path and not request_path.startswith('/'):
        request_path = '/' + request_path
    domain_value = normalize_domain(domain, args.scheme)
    title = args.title or project_name

    collection = build_collection(all_apis, title=title, domain_value=domain_value,
                                  request_path_value=request_path,
                                  notes=result.notes,
                                  root_folder=project_name)

    out = Path(args.output) if args.output \
        else root / '.postman' / f'{project_name}-api.postman_collection.json'
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(collection, ensure_ascii=False, indent=2), encoding='utf-8')

    env_path = out.with_name(f'{project_name}.postman_environment.json')
    env_path.write_text(json.dumps(
        build_environment(project_name, domain_value, request_path),
        ensure_ascii=False, indent=2), encoding='utf-8')

    print(render_report(result, all_apis, out, env_path,
                        domain_value, request_path, domain_source))


if __name__ == '__main__':
    main()
