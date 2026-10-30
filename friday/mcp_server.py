"""Friday's MCP server (stdio). `claude -p` starts it; it forwards every tool call to the running
Friday daemon over 127.0.0.1, where the permission gate decides. Standard library only, so it starts fast.

Protocol: newline-delimited JSON-RPC 2.0 on stdin/stdout (MCP stdio transport).
"""
from __future__ import annotations

import json
import os
import sys
import threading
import urllib.request

PORT = os.environ.get("FRIDAY_PORT", "")
TOKEN = os.environ.get("FRIDAY_MCP_TOKEN", "")
_out_lock = threading.Lock()


def _api(path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{PORT}{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"X-Friday-MCP": TOKEN, "Content-Type": "application/json"},
        method="GET" if body is None else "POST")
    with urllib.request.urlopen(req, timeout=None) as r:
        return json.loads(r.read().decode("utf-8"))


def _send(msg: dict) -> None:
    line = json.dumps(msg, ensure_ascii=False) + "\n"
    with _out_lock:
        sys.stdout.buffer.write(line.encode("utf-8"))
        sys.stdout.buffer.flush()


def _handle_call(mid, params: dict) -> None:
    try:
        r = _api("/mcp/call", {"name": params.get("name"), "arguments": params.get("arguments") or {}})
        _send({"jsonrpc": "2.0", "id": mid, "result": {"content": r["content"], "isError": not r["ok"]}})
    except Exception as e:  # noqa: BLE001
        _send({"jsonrpc": "2.0", "id": mid,
               "result": {"content": [{"type": "text", "text": f"Friday is not reachable: {e}"}], "isError": True}})


def handle(msg: dict) -> None:
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:
        return  # notification
    if method == "initialize":
        _send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": params.get("protocolVersion", "2025-06-18"),
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "friday", "version": "1.0"}}})
    elif method == "tools/list":
        try:
            tools = _api("/mcp/tools")["tools"]
        except Exception:  # noqa: BLE001
            tools = []
        _send({"jsonrpc": "2.0", "id": mid, "result": {"tools": tools}})
    elif method == "tools/call":
        threading.Thread(target=_handle_call, args=(mid, params), daemon=True).start()
    elif method == "ping":
        _send({"jsonrpc": "2.0", "id": mid, "result": {}})
    else:
        _send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"unknown method {method}"}})


def main() -> None:
    for raw in sys.stdin.buffer:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            continue
        for m in msg if isinstance(msg, list) else [msg]:
            handle(m)


if __name__ == "__main__":
    main()
