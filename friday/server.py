"""Friday's local HTTP server, bound to 127.0.0.1 on a random port.

/mcp/*  used by friday.mcp_server (header X-Friday-MCP = core.mcp_token)
/api/*  used by the orb / chat panel (header X-Friday-Token = core.ui_token)
/ui     the panel itself (?k=<one-time ticket> or the reload cookie: friday/session.py; the token is never in a URL)
Every request must also pass the Host check (DNS rebinding) and the Origin / Sec-Fetch-Site check (other sites).
Two separate tokens: the brain's side can never reach the user-only endpoints (switch brain, approve...).
"""
from __future__ import annotations

import hmac
import json
import mimetypes
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING, Callable
from urllib.parse import parse_qs, urlparse

from friday.tools.base import REGISTRY

if TYPE_CHECKING:
    from friday.core import Friday

UI_DIR = Path(__file__).parent / "ui"


def tool_list(core: "Friday", brain: str | None = None) -> list[dict]:
    """Tool definitions for a brain: the MCP server's list for Claude, the same list for Gemini's
    function calling minus gemini.blocked_tools (the gate refuses those anyway)."""
    brain = brain or core.brain_name
    blocked = set(core.policy.section("gemini", {}).get("blocked_tools") or ()) if brain == "gemini" else set()
    out = []
    for t in sorted(REGISTRY.values(), key=lambda t: t.name):
        if core.policy.tool_tier(t.name) == "never" or not (t.gemini if brain == "gemini" else t.claude):
            continue
        if t.name in blocked:
            continue
        out.append({"name": t.name, "description": t.description, "inputSchema": t.input_schema()})
    return out


_gz_cache: dict[int, bytes] = {}


def _gzip(body: bytes) -> bytes:
    """gzip with a tiny cache (the same asset bytes are served again and again)."""
    import gzip
    key = hash(body)
    hit = _gz_cache.get(key)
    if hit is None:
        hit = gzip.compress(body, compresslevel=5)
        if len(_gz_cache) > 32:
            _gz_cache.clear()
        _gz_cache[key] = hit
    return hit


class Handler(BaseHTTPRequestHandler):
    core: "Friday"
    extra_get: dict[str, Callable] = {}
    extra_post: dict[str, Callable] = {}
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:  # keep quiet
        pass

    # ---- helpers ------------------------------------------------------------------------
    def _send(self, code: int, body: bytes, ctype: str = "application/json", extra: dict | None = None) -> None:
        # Round 7: on this laptop something on the loopback path (most likely the antivirus's HTTP scanning) stalls
        # or resets large uncompressed responses (87 KB: 21 of 120 fetches, up to minutes) while compressed ones
        # (~20 KB on the wire) never failed in 120 tries. So anything over 4 KB goes gzip-compressed when the client
        # accepts it (WebView2 does).
        gz = len(body) > 4096 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:
            body = _gzip(body)
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")                         # Phase 38: never inside another page
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")     # nor loaded as its script/image
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                             "media-src 'self' blob:; script-src 'self'; connect-src 'self'; "
                             "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return {}
        try:
            return json.loads(self.rfile.read(min(n, 5_000_000)).decode("utf-8")) or {}
        except json.JSONDecodeError:
            return {}

    def _host_ok(self) -> bool:
        return self.headers.get("Host", "") in (f"127.0.0.1:{self.core.port}", f"localhost:{self.core.port}")

    def _origin_ok(self) -> bool:
        """Phase 38: a request that names where it comes from must come from Friday's own page. Browsers always
        send Origin on cross-site POSTs and Sec-Fetch-Site on everything; Friday's own Python clients send neither."""
        from friday import session
        origin = self.headers.get("Origin")
        if origin is not None and origin not in session.origins(self.core):
            return False
        return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")

    def _auth(self, header: str, token: str) -> bool:
        got = self.headers.get(header, "")
        return bool(got) and hmac.compare_digest(got, token)

    # ---- routing --------------------------------------------------------------------------
    def do_OPTIONS(self) -> None:       # CORS preflight from another site: always no (and no CORS headers, ever)
        return self._json({"error": "forbidden"}, 403)

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS

    def do_GET(self) -> None:
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        if not self._origin_ok():
            return self._json({"error": "bad origin"}, 403)
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        core = self.core
        if url.path == "/mcp/tools":
            if not self._auth("X-Friday-MCP", core.mcp_token):
                return self._json({"error": "forbidden"}, 403)
            return self._json({"tools": tool_list(core)})
        if url.path == "/ui":             # Phase 38: a one-time ticket or this browser's reload cookie, never the token
            from friday import session, ui_assets
            if not (session.redeem(core, q.get("k", "")) or session.cookie_ok(core, self.headers.get("Cookie", ""))):
                return self._json({"error": "forbidden"}, 403)
            meta = f'<head><meta name="friday-token" content="{core.ui_token}">'.encode()
            return self._send(200, ui_assets.index_html().replace(b"<head>", meta, 1), "text/html; charset=utf-8",
                              {"Set-Cookie": session.set_cookie(core)})
        if url.path.startswith("/ui/"):
            return self._static(url.path[4:])
        if not url.path.startswith("/api/"):
            return self._json({"error": "not found"}, 404)
        if not self._auth("X-Friday-Token", core.ui_token):
            return self._json({"error": "forbidden"}, 403)
        if url.path == "/api/state":
            core.ui_seen = time.monotonic()      # console.BrowserPanel: a panel tab is open and polling
            return self._json(api_state(core))
        if url.path == "/api/messages":
            since = int(q.get("since") or 0)
            return self._json({"messages": [m for m in core.messages if m["id"] > since]})
        if url.path == "/api/memories":
            return self._json({"memories": core.services["memory"].list(q.get("q", ""), private=True)})
        fn = self.extra_get.get(url.path)
        if fn:
            return self._json(fn(core, q))
        return self._json({"error": "not found"}, 404)

    def do_POST(self) -> None:
        if not self._host_ok():
            return self._json({"error": "bad host"}, 403)
        if not self._origin_ok():
            return self._json({"error": "bad origin"}, 403)
        path = urlparse(self.path).path
        core = self.core
        body = self._body()
        if path == "/mcp/call":
            if not self._auth("X-Friday-MCP", core.mcp_token):
                return self._json({"error": "forbidden"}, 403)
            origin = f"brain:{core.brain_name}"
            return self._json(core.gate.call(str(body.get("name")), body.get("arguments") or {}, origin=origin))
        if not path.startswith("/api/") or not self._auth("X-Friday-Token", core.ui_token):
            return self._json({"error": "forbidden"}, 403)
        if path == "/api/chat":
            text = str(body.get("text") or "").strip()
            if text:
                core.submit(text, "desktop", attachments=list(body.get("attachments") or []))
            return self._json({"ok": True})
        if path == "/api/confirm":
            ok = core.broker.resolve(str(body.get("id")), str(body.get("decision")), body.get("args"))
            return self._json({"ok": ok})
        if path == "/api/memory/delete":
            # The user deleting a memory from the panel: direct, but still audited.
            mid = int(body.get("id") or 0)
            ok = core.services["memory"].delete(mid)
            core.audit.log("forget", {"id": mid}, "-", "user", "deleted" if ok else "not found", origin="user")
            return self._json({"ok": ok})
        if path == "/api/voice":
            voice = core.services.get("voice")
            if not voice:
                return self._json({"ok": False, "error": "voice is not available"})
            voice.toggle()
            return self._json({"ok": True, "recording": voice.recording})
        if path == "/api/open_url":
            return self._json(core.gate.call("open_url", {"url": str(body.get("url") or "")}, origin="user"))
        if path == "/api/control":
            cmd = str(body.get("cmd"))
            if cmd not in ("kill", "pause", "resume", "continue", "brain", "mode"):
                return self._json({"error": "unknown command"}, 400)
            return self._json({"ok": True, "reply": core.control(cmd, str(body.get("arg") or ""))})
        fn = self.extra_post.get(path)
        if fn:
            return self._json(fn(core, body))
        return self._json({"error": "not found"}, 404)

    def _static(self, name: str) -> None:
        from friday import ui_assets
        data = ui_assets.asset(name)                 # served from memory; bundle.js = every page script in order
        if data is None:
            return self._json({"error": "not found"}, 404)
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        self._send(200, data, ctype)


def api_state(core: "Friday") -> dict:
    from friday import design, themes  # noqa: F401
    from friday import modes, panel_launcher
    return {
        "brain": core.brain_name,
        "mode": core.mode,
        "mode_label": modes.mode_label(core),
        "brains": list(core.brains),
        "paused": core.paused,
        "busy": core.current is not None,
        "steps": core.steps if core.current is not None else [],
        "partial": core.partial["text"] if core.partial else "",
        "files": list(core.pending_files),
        "prefs": dict(core.state.get("prefs") or {}),
        "theme": design.palette_for(core.settings.get),   # Phase 33: light/dark themes, auto, saved themes
        "design": design.settings(core.settings.get),
        "task": core.current.text[:120] if core.current else "",
        "pending": core.broker.list(),
        "handoff": core.handoff_info,
        "usage": core.usage.today(),
        "usage_warn": core.settings.get("brain.usage_warn", {}),
        "last_id": core.messages[-1]["id"] if core.messages else 0,
        "features": [k for k in core.services if k != "http"],
        "recording": bool(getattr(core.services.get("voice"), "recording", False)),
        "speaking": bool(getattr(core.services.get("voice"), "speaking", False)),
        "screens": list(core.pending_screens),
        "sending": [info for info, _ in core.sending.values()],
        "open_request": panel_launcher.ui_request(core),   # 2026-11-06: switch tab / focus, no second panel
        "notice": next((n for n in reversed(core.state.get("notifications") or []) if not n.get("held")), None),     # Phase 26: auto messages in their Undo window
    }


def start(core: "Friday") -> ThreadingHTTPServer:
    from friday import webapi
    webapi.load_all()
    handler = type("FridayHandler", (Handler,), {"core": core, "extra_get": dict(webapi.GET),
                                                 "extra_post": dict(webapi.POST)})
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    core.port = httpd.server_address[1]
    core.services["http"] = httpd
    threading.Thread(target=httpd.serve_forever, daemon=True, name="friday-http").start()
    return httpd
