#!/usr/bin/env python3
"""Flatten an XMind test-case tree into an executable Markdown case list.

Usage:
  python3 xmind-to-cases.py <case.xmind> [--out cases.md] [--table]

Supports XMind Zen / 2020+ (content.json) and XMind 8 (content.xml).
Case node convention: a leaf topic, or a topic whose children are section
topics such as 前置条件 / 操作步骤 / 预期结果 / 优先级 / 备注.

Exit codes: 0 on success, 2 on unreadable / unsupported file.
"""
import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

SECTION_ALIASES = {
    'precondition': ('前置条件', '前置', '条件', '测试条件', '测试前提'),
    'steps': ('操作步骤', '执行步骤', '测试步骤', '复现步骤', '步骤'),
    'expected': ('预期结果', '期望结果', '预期', '期望', '结果'),
    'priority': ('优先级', '优先级别', 'priority'),
    'note': ('备注', '说明', '注释', 'note'),
    'data': ('测试数据', '数据'),
    'env': ('环境', '测试环境'),
}


def norm(text):
    return re.sub(r'[\s:：\-_]', '', str(text or '')).lower()


def section_of(title):
    key = norm(title)
    if not key:
        return None
    for name, aliases in SECTION_ALIASES.items():
        for alias in aliases:
            head = norm(alias)
            if key == head:
                return name
            tail = key[len(head):] if key.startswith(head) else None
            if tail is not None and (tail.isdigit() or (tail[:1] in '（(' and tail[-1:] in '）)')):
                return name
    return None


def clean(text):
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def topic_from_json(topic):
    notes = ''
    raw_notes = (topic.get('notes') or {}).get('plain') or {}
    if isinstance(raw_notes, dict):
        notes = raw_notes.get('content') or ''
    labels = [clean(x) for x in topic.get('labels') or [] if clean(x)]
    markers = [str(m.get('markerId', '')) for m in topic.get('markers') or [] if m.get('markerId')]
    attached = (topic.get('children') or {}).get('attached') or []
    return {
        'title': clean(topic.get('title')),
        'notes': clean(notes),
        'labels': labels,
        'markers': markers,
        'children': [topic_from_json(c) for c in attached],
    }


def local_name(tag):
    return str(tag).split('}')[-1]


def text_of(element):
    parts = []
    for node in element.iter():
        if local_name(node.tag) == 'plain' and node.text:
            parts.append(node.text)
    return clean(' '.join(parts))


def topic_from_xml(element):
    title = ''
    children = []
    notes = ''
    labels = []
    markers = []
    for child in list(element):
        tag = local_name(child.tag)
        if tag == 'title':
            title = clean(child.text)
        elif tag == 'notes':
            notes = text_of(child)
        elif tag == 'labels':
            labels = [clean(x.text) for x in child if clean(x.text)]
        elif tag == 'marker-refs':
            markers = [x.get('marker-id', '') for x in child if x.get('marker-id')]
        elif tag == 'marker-ref':
            if child.get('marker-id'):
                markers.append(child.get('marker-id'))
        elif tag == 'children':
            for topics in child:
                if local_name(topics.tag) == 'topics' and topics.get('type', 'attached') == 'attached':
                    children.extend(topic_from_xml(t) for t in topics if local_name(t.tag) == 'topic')
    return {'title': title, 'notes': notes, 'labels': labels, 'markers': markers, 'children': children}


def load_sheets(path):
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        if 'content.json' in names:
            data = json.loads(archive.read('content.json').decode('utf-8'))
            sheets = data if isinstance(data, list) else [data]
            return [(s.get('title') or 'Sheet', topic_from_json(s.get('rootTopic') or {})) for s in sheets]
        if 'content.xml' in names:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(archive.read('content.xml'))
            result = []
            for sheet in root.iter():
                if local_name(sheet.tag) != 'sheet':
                    continue
                title = ''
                topic = None
                for child in list(sheet):
                    tag = local_name(child.tag)
                    if tag == 'title':
                        title = clean(child.text)
                    elif tag == 'topic':
                        topic = topic_from_xml(child)
                if topic:
                    result.append((title or 'Sheet', topic))
            return result
    raise ValueError('no content.json or content.xml inside .xmind')


def joined(nodes):
    lines = []
    for node in nodes:
        title = clean(node.get('title'))
        if not title:
            continue
        lines.append(title)
        if node.get('notes'):
            lines.append(node['notes'])
    return '；'.join(lines)


def marker_priority(node):
    for marker in node.get('markers') or []:
        match = re.match(r'priority-(\d+)', marker)
        if match:
            return 'P' + match.group(1)
    for label in node.get('labels') or []:
        match = re.match(r'[Pp](\d+)', label)
        if match:
            return 'P' + match.group(1)
    return ''


def make_case(path, node, sections):
    priority = ''
    precondition = ''
    steps = ''
    expected = ''
    note = ''
    for key, section in sections.items():
        value = joined(section.get('children') or []) or clean(section.get('notes')) or clean(section.get('title'))
        if key == 'priority':
            match = re.search(r'[Pp]?(\d+)', value)
            priority = 'P' + match.group(1) if match else value
        elif key == 'precondition':
            precondition = value
        elif key == 'steps':
            steps = value
        elif key == 'expected':
            expected = value
        elif key == 'note':
            note = value
    priority = priority or marker_priority(node)
    note_parts = [x for x in (note, node.get('notes')) if x]
    return {
        'path': ' / '.join(path),
        'name': path[-1],
        'priority': priority,
        'precondition': precondition,
        'steps': steps,
        'expected': expected,
        'note': '；'.join(note_parts),
        'missing': not (steps and expected),
    }


def collect(node, path, cases):
    title = node.get('title') or '(未命名)'
    sections = {}
    rest = []
    for child in node.get('children') or []:
        key = section_of(child.get('title'))
        if key and key not in sections:
            sections[key] = child
        else:
            rest.append(child)
    if sections:
        cases.append(make_case(path + [title], node, sections))
    elif rest:
        for child in rest:
            collect(child, path + [title], cases)
    else:
        cases.append(make_case(path + [title], node, {}))


def render_outline(cases, source):
    total = len(cases)
    missing = sum(1 for c in cases if c['missing'])
    lines = [f'# {source.stem} 用例清单', '',
             f'> 来源：{source.name}；共 {total} 条，缺步骤或预期 {missing} 条。', '']
    for index, case in enumerate(cases, 1):
        lines.append(f'## {index}. {case["path"]}')
        if case['priority']:
            lines.append(f'- 优先级：{case["priority"]}')
        if case['precondition']:
            lines.append(f'- 前置：{case["precondition"]}')
        if case['steps']:
            lines.append(f'- 步骤：{case["steps"]}')
        if case['expected']:
            lines.append(f'- 预期：{case["expected"]}')
        if case['note']:
            lines.append(f'- 备注：{case["note"]}')
        if case['missing']:
            lines.append('- [待补] 缺操作步骤或预期结果，需用例负责人补全后再执行')
        lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def cell(text):
    return clean(text).replace('|', '\\|') or ' '


def render_table(cases, source):
    lines = ['| # | 路径 | 用例 | 优先级 | 前置 | 步骤 | 预期 | 备注 | 状态 |',
             '|---|---|---|---|---|---|---|---|---|']
    for index, case in enumerate(cases, 1):
        lines.append('| {} | {} | {} | {} | {} | {} | {} | {} | {} |'.format(
            index, cell(case['path']), cell(case['name']), cell(case['priority']),
            cell(case['precondition']), cell(case['steps']), cell(case['expected']),
            cell(case['note']), '待补' if case['missing'] else '待执行'))
    return '\n'.join(lines) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('xmind', help='path to .xmind file')
    parser.add_argument('--out', help='output Markdown path (default: <name>.cases.md)')
    parser.add_argument('--table', action='store_true', help='render a one-row-per-case table')
    args = parser.parse_args()

    source = Path(args.xmind)
    if not source.is_file():
        print(f'error: file not found: {source}', file=sys.stderr)
        return 2
    try:
        sheets = load_sheets(source)
    except (zipfile.BadZipFile, ValueError, json.JSONDecodeError) as exc:
        print(f'error: cannot parse {source}: {exc}', file=sys.stderr)
        return 2

    cases = []
    for _, root in sheets:
        collect(root, [], cases)
    if not cases:
        print('error: no cases found in xmind', file=sys.stderr)
        return 2

    out = Path(args.out) if args.out else source.with_name(source.stem + '.cases.md')
    out.write_text(render_table(cases, source) if args.table else render_outline(cases, source), encoding='utf-8')
    missing = sum(1 for c in cases if c['missing'])
    print(f'cases={len(cases)} missing={missing} out={out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
