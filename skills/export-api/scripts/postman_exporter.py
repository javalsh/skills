#!/usr/bin/env python3
"""
postman_exporter.py — ApiDefinition → Postman Collection v2.1（Exporter 层）。

设计约束：
    - 单一标准输出格式（Collection v2.1），Postman 与 ApiPost 均可直接导入
    - 不生成脚本（event/exec），规避 ApiPost 导入丢失脚本的已知问题
    - 不猜业务数据：body 示例为类型占位值，path/query 参数值留空；外部 DTO
      展开不出示例时写空骨架 {}（description 保留 ⚠️ Body 未解析提示）
    - 不含 Cookie header 与 cookie 变量：认证信息由用户自行配置
"""

import json
import re
from typing import List, Union

from api_discovery import ApiDefinition, DiscoveryResult

V21_SCHEMA = 'https://schema.getpostman.com/json/collection/v2.1.0/collection.json'


def display_path(path: str) -> str:
    """{taskId} → :taskId（Postman Collection v2.1 路径变量标准形式）。"""
    return re.sub(r'\{(\w+)\}', r':\1', path)


def request_name(api: ApiDefinition) -> str:
    """请求名：METHOD /path（业务含义）；无含义时只用 METHOD /path，不编造。"""
    base = f'{api.http_method} {display_path(api.path)}'
    if api.summary and api.summary != api.method_name:
        return f'{base}（{api.summary}）'
    return base


def build_description(api: ApiDefinition) -> str:
    lines = []
    if api.summary and api.summary != api.method_name:
        lines.append(api.summary)
    if api.description and api.description != api.summary:
        lines.append(api.description)
    path_params = [p for p in api.params if p.location == 'path']
    query_params = [p for p in api.params if p.location == 'query']
    if path_params or query_params:
        lines.append('')
        lines.append('参数:')
        for p in path_params + query_params:
            meta = [p.java_type]
            if p.required is True:
                meta.append('必填')
            elif p.required is False:
                meta.append('非必填')
            line = f'- [{p.location}] {p.name} ({", ".join(meta)})'
            if p.description:
                line += f': {p.description}'
            lines.append(line)
    if api.body and api.body.fields:
        lines.append('')
        lines.append('Body 字段:')
        for f in api.body.fields:
            meta = [f.java_type]
            if f.required:
                meta.append('必填')
            meta.extend(f.constraints)
            if f.enum_values:
                meta.append('枚举: ' + '/'.join(f.enum_values))
            line = f'- {f.name} ({", ".join(meta)})'
            if f.desc:
                line += f': {f.desc}'
            lines.append(line)
    if api.body and api.body.unresolved_reason:
        lines.append('')
        lines.append(f'⚠️ Body 未解析: {api.body.unresolved_reason}')
    if api.response:
        lines.append('')
        lines.append(f'响应类型: {api.response.display_type}')
    for n in api.notes:
        lines.append(f'注: {n}')
    for r in api.partial_reasons:
        lines.append(f'⚠️ 部分解析: {r}')
    return '\n'.join(lines)


def build_request(api: ApiDefinition) -> dict:
    disp = display_path(api.path)
    url = {
        'raw': '{{domain}}{{requestPath}}' + disp,
        'host': ['{{domain}}{{requestPath}}'],
        'path': [s for s in disp.split('/') if s],
    }
    query = [p for p in api.params if p.location == 'query']
    if query:
        url['query'] = []
        for p in query:
            desc_parts = [p.java_type]
            if p.required is True:
                desc_parts.append('必填')
            elif p.required is False:
                desc_parts.append('非必填')
            desc = ', '.join(desc_parts)
            if p.description:
                desc += f': {p.description}'
            url['query'].append({'key': p.name, 'value': '', 'description': desc})
    path_params = [p for p in api.params if p.location == 'path']
    if path_params:
        url['variable'] = [{'key': p.name, 'value': '',
                            'description': f'(路径参数) {p.java_type}'}
                           for p in path_params]

    header = []
    # body 类型已识别就写 body：外部 DTO 展开不出 example 时写空骨架 {}，
    # 保证导入后能看到 Content-Type 与 raw body 供用户手填字段
    has_body = api.body is not None
    if has_body:
        header.append({'key': 'Content-Type', 'value': 'application/json'})
    # 不带逐请求 Cookie header：cookie 由用户自行在导入工具中解决

    request = {
        'method': api.http_method,
        'header': header,
        'description': build_description(api),
        'url': url,
    }
    if has_body:
        example = api.body.example if api.body.example is not None else {}
        request['body'] = {
            'mode': 'raw',
            'raw': json.dumps(example, ensure_ascii=False, indent=2),
            'options': {'raw': {'language': 'json'}},
        }
    return {'name': request_name(api), 'request': request}


def build_collection(result: Union[DiscoveryResult, List[ApiDefinition]],
                     title: str, domain_value: str, request_path_value: str = '',
                     notes: List[str] = None, root_folder: str = None) -> dict:
    """ApiDefinition[] → Postman Collection v2.1 dict（按 Controller 分组）。

    root_folder：顶层包裹 folder 名（默认同 title）。ApiPost 导入不渲染 info.name，
    需显式顶层 folder 才能在导入树中出现工程名节点。
    """
    if isinstance(result, DiscoveryResult):
        apis = result.apis
        notes = notes if notes is not None else result.notes
    else:
        apis = result
        notes = notes or []
    folders = {}
    for api in apis:
        folders.setdefault(api.folder, []).append(api)
    service_items = []
    for folder, group in folders.items():
        service_items.append({'name': folder,
                              'item': [build_request(a) for a in group]})
    wrapper = root_folder if root_folder is not None else title
    items = [{'name': wrapper, 'item': service_items}] if wrapper else service_items
    info_desc = ('由 export-api skill 从源码自动生成（Postman Collection v2.1），'
                 '可导入 Postman / ApiPost。业务参数值均留空，请按实际情况填写。')
    if notes:
        info_desc += '\n\n注意:\n' + '\n'.join(f'- {n}' for n in notes)
    return {
        'info': {'name': title, 'schema': V21_SCHEMA, 'description': info_desc},
        'item': items,
        'variable': [
            {'key': 'domain', 'value': domain_value or '', 'type': 'string'},
            {'key': 'requestPath', 'value': request_path_value or '', 'type': 'string'},
        ],
    }


def build_environment(name: str, domain_value: str, request_path_value: str) -> dict:
    """Postman Environment dict：domain/requestPath，导入后填充 ApiPost 环境/Postman 环境。

    不含 cookie：个人凭证由用户自行在导入工具中解决，避免随共享环境文件分发。
    """
    return {
        'name': name,
        'values': [
            {'key': 'domain', 'value': domain_value or '', 'type': 'default', 'enabled': True},
            {'key': 'requestPath', 'value': request_path_value or '', 'type': 'default', 'enabled': True},
        ],
        '_postman_variable_scope': 'environment',
    }
