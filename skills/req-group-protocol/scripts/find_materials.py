"""Resolve pinned material links; unavailable/incomplete data is never absence."""
import argparse
import json
import re
import subprocess

URL_RE = re.compile(r"https?://[^\s<>\"')\]]+")
DOC_HOST_RE = re.compile(r"(alidocs\.dingtalk\.com|docs\.dingtalk\.com|teambition\.com|wiki\.|confluence)", re.I)
FACT_RE = re.compile(r"^\s*(?:\[.+?的AI·.+?\]\s*)?事实源(?:目录)?[:：]")


def call(args, profile):
    cmd = ['dws', *args, '-f', 'json']
    if profile:
        cmd += ['--profile', profile]
    # DWS pagination can return integer cursors. subprocess argv must contain
    # strings; preserve large integers exactly and reject malformed containers.
    if any(type(arg) not in (str, int) for arg in cmd):
        raise ValueError('material lookup arguments must be strings or integers')
    cmd = [str(arg) for arg in cmd]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    data = json.loads(result.stdout)
    if (result.returncode or not isinstance(data, dict) or data.get('error')
            or data.get('success') is False or data.get('ok') is False
            or data.get('partial') or data.get('failures') or data.get('failedCount')):
        raise ValueError('material lookup failed or returned partial data')
    return data


def discover(cid, profile, query=call):
    pins, seen, cursors, cursor = [], set(), set(), None
    for _ in range(100):
        args = ['chat', '+messages-list-pin', '--open-conversation-id', cid, '--size', '100']
        if cursor:
            args += ['--cursor', cursor]
        page = query(args, profile)
        if not isinstance(page.get('pins'), list):
            raise ValueError('pin response missing pins array')
        for pin in page['pins']:
            if not isinstance(pin, dict) or not pin.get('messageId') or not pin.get('pinTime'):
                raise ValueError('invalid pin record')
            if pin['messageId'] not in seen:
                pins.append(pin); seen.add(pin['messageId'])
        cursor = page.get('nextCursor')
        if cursor is not None and type(cursor) not in (str, int):
            raise ValueError('invalid pin cursor')
        if page.get('hasMore') is False and page.get('complete') is not False:
            break
        if not cursor:
            if page.get('hasMore') or page.get('complete') is False:
                raise ValueError('pin pagination incomplete')
            break
        cursor = str(cursor)
        if cursor in cursors:
            raise ValueError('pin cursor repeated; completeness unproven')
        cursors.add(cursor)
    else:
        raise ValueError('pin pagination limit reached')
    fact, materials, unclassified = None, [], []
    for pin in pins:
        mid, ptime = pin['messageId'], pin['pinTime']
        msg = None
        for direction in ('newer', 'older'):
            page = query(['chat', '+chat-messages', '--group', cid, '--time', str(ptime),
                          '--direction', direction, '--page-all', '--page-limit', '100'], profile)
            if (not isinstance(page.get('messages'), list) or page.get('complete') is not True
                    or page.get('paginationKnown') is not True or page.get('hasMore') is not False):
                raise ValueError('pinned message search incomplete')
            for row in page['messages']:
                if not isinstance(row, dict) or not row.get('messageId'):
                    raise ValueError('invalid message record')
                if row['messageId'] == mid:
                    msg = row; break
            if msg is not None:
                break
        if msg is None:
            raise ValueError('pinned body unresolved: ' + mid)
        text = msg.get('text') or ''
        urls = URL_RE.findall(text)
        item = dict(message_id=mid, pin_time=ptime, sender=msg.get('sender'), sender_id=msg.get('senderId'), text=text, urls=urls)
        if FACT_RE.search(text) and urls:
            if fact is None or str(ptime) > str(fact['pin_time']):
                fact = dict(item, url=urls[0], kind='directory' if '事实源目录' in text else 'document')
        elif urls and any(DOC_HOST_RE.search(u) for u in urls):
            materials.append(item)
        else:
            unclassified.append(item)
    return dict(complete=True, conversation_id=cid, pins_total=len(pins), fact_source=fact, materials=materials, unclassified=unclassified)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('conversation_id'); parser.add_argument('--profile', default='')
    args = parser.parse_args()
    try:
        print(json.dumps(discover(args.conversation_id, args.profile), ensure_ascii=False, indent=2))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'complete': False, 'error': str(exc)}, ensure_ascii=False))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
