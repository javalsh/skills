#!/usr/bin/env python3
"""
project-knowledge 候选工程列表查询脚本
用法: python query.py "需求描述"
"""

import http.client
import json
import os
import sys
import urllib.error
import urllib.request
import uuid

API_URL = "http://b-knowledge-knowledge.zpidc.com/api/v1/ask/stream"
KNOWLEDGE_BASE = "project-knowledge"
REQUEST_TIMEOUT_SEC = 180
STREAM_READ_RETRIES = 3

DEBUG_ENV = "QUERY_PROJECT_LIST_DEBUG"
SSE_LINE_DEBUG_MAX = 2048

QUESTION_PROMPT_PREFIX = (
    "根据问题描述，解释原因并给出方案和参考文献（文件名不含路径）。"
    "不要输出分析过程、待确认项、开场白。"
    "如果需要返回工程信息，记得携带工程的 git 地址。"
    "\n\n问题描述：\n"
)


def build_question(user_text: str) -> str:
    return QUESTION_PROMPT_PREFIX + user_text.strip()


def debug_enabled_from_env() -> bool:
    v = os.environ.get(DEBUG_ENV, "").strip().lower()
    return v in ("1", "true", "yes", "on")


def _dprint(msg: str, *, debug: bool) -> None:
    if debug:
        print(msg, file=sys.stderr, flush=True)


def _debug_log_request(req: urllib.request.Request, body: bytes, *, debug: bool) -> None:
    if not debug:
        return
    _dprint(f"[debug] >>> {req.get_method()} {req.full_url}", debug=True)
    for k, v in req.header_items():
        _dprint(f"[debug] >>> req header: {k}: {v}", debug=True)
    preview = body[:500].decode("utf-8", errors="replace")
    suffix = "..." if len(body) > 500 else ""
    _dprint(f"[debug] >>> req body ({len(body)} bytes): {preview}{suffix}", debug=True)


def _debug_log_response_headers(resp: http.client.HTTPResponse, *, debug: bool) -> None:
    if not debug:
        return
    _dprint(f"[debug] <<< status: {resp.status} {resp.reason}", debug=True)
    for k, v in resp.headers.items():
        _dprint(f"[debug] <<< header: {k}: {v}", debug=True)


def _debug_log_sse_line(line: str, *, debug: bool) -> None:
    if not debug or not line:
        return
    shown = line if len(line) <= SSE_LINE_DEBUG_MAX else line[:SSE_LINE_DEBUG_MAX] + "..."
    _dprint(f"[debug] <<< sse: {shown}", debug=True)


def _iter_sse_lines(resp):
    """
    按行读取 chunked 流式响应。避免 TextIOWrapper 在连接提前关闭时触发 IncompleteRead
    且无法利用 partial；并对 IncompleteRead.partial 做拼接。

    IncompleteRead / EOF 时必须先把 buf 里已完整的行按 \\n 拆出再结束；否则会把多行
    ``data: {...}\\n`` 合成一条 yield，导致 JSON 解析失败、输出被整段丢弃（表现
    为只出一半或误报「暂无相关内容」）。
    """
    buf = b""

    def drain_complete_lines():
        nonlocal buf
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            yield line.decode("utf-8", errors="replace").rstrip("\r")

    while True:
        try:
            chunk = resp.read(8192)
        except http.client.IncompleteRead as e:
            if e.partial:
                buf += e.partial
            yield from drain_complete_lines()
            break
        if not chunk:
            yield from drain_complete_lines()
            break
        buf += chunk
        yield from drain_complete_lines()
    if buf:
        yield buf.decode("utf-8", errors="replace").rstrip("\r")


def query_stream(question: str, *, debug: bool = False) -> bool:
    has_content = False
    for attempt in range(STREAM_READ_RETRIES):
        payload = json.dumps(
            {
                "question": question,
                "knowledge_base": KNOWLEDGE_BASE,
                "request_id": str(uuid.uuid4()),
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            API_URL,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Accept": "text/event-stream",
            },
            method="POST",
        )
        _debug_log_request(req, payload, debug=debug)
        if debug and STREAM_READ_RETRIES > 1:
            _dprint(f"[debug] attempt {attempt + 1}/{STREAM_READ_RETRIES}", debug=True)

        attempt_has_content = False
        sse_event = None
        try:
            with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_SEC) as resp:
                _debug_log_response_headers(resp, debug=debug)
                for line in _iter_sse_lines(resp):
                    _debug_log_sse_line(line, debug=debug)
                    if not line:
                        sse_event = None
                        continue
                    if line.startswith("event:"):
                        sse_event = line[6:].lstrip()
                        continue
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].lstrip()
                    try:
                        obj = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue
                    is_chunk = obj.get("event") == "chunk" or (
                        sse_event == "chunk" and "content" in obj
                    )
                    if not is_chunk:
                        continue
                    piece = obj.get("content")
                    if piece:
                        print(piece, end="", flush=True)
                        attempt_has_content = True
                        has_content = True
        except http.client.IncompleteRead:
            if attempt_has_content:
                break
            if attempt + 1 < STREAM_READ_RETRIES:
                continue
            print(
                "\n[错误] 流式响应被中断（IncompleteRead）。"
                "请检查 VPN/内网是否稳定，或稍后重试。",
                file=sys.stderr,
            )
            sys.exit(1)
        except urllib.error.HTTPError as e:
            if debug:
                _dprint(f"[debug] <<< HTTPError status: {e.code}", debug=True)
                for k, v in e.headers.items():
                    _dprint(f"[debug] <<< header: {k}: {v}", debug=True)
                err_body = e.read().decode("utf-8", errors="replace")
                if err_body:
                    prev = err_body[:2000] + ("..." if len(err_body) > 2000 else "")
                    _dprint(f"[debug] <<< error body: {prev}", debug=True)
            print(
                f"\n[错误] HTTP {e.code}：请检查是否连接了公司内网或 VPN",
                file=sys.stderr,
            )
            sys.exit(1)
        except urllib.error.URLError as e:
            print(f"\n[错误] 无法连接知识库：{e.reason}，请检查网络", file=sys.stderr)
            sys.exit(1)
        else:
            break

    if has_content:
        print()
    return has_content


if __name__ == "__main__":
    try:
        argv = list(sys.argv)
        debug = debug_enabled_from_env()
        if len(argv) >= 2 and argv[1] == "--debug":
            debug = True
            argv = [argv[0]] + argv[2:]
        if len(argv) < 2:
            print(
                '用法: python query.py [--debug] "需求描述"\n'
                f"      或设置环境变量 {DEBUG_ENV}=1",
                file=sys.stderr,
            )
            sys.exit(1)

        user_text = " ".join(argv[1:])
        question = build_question(user_text)
        if not query_stream(question, debug=debug):
            print("[知识库暂无相关内容]", file=sys.stderr)
            sys.exit(1)
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)
