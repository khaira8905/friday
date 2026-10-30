"""Gemini brain: Google Gemini API free tier (Flash-class model) with function calling.

The key is the vault secret `gemini_key`; it is read right before each request and sent only in the
`x-goog-api-key` header (never in the URL, a prompt or a log line). The tools offered are the same
definitions the MCP server gives Claude, minus `gemini.blocked_tools`, and every call still goes
through the gate with origin "brain:gemini", which refuses blocked tools and raises confirm_tools.

Privacy (Google may use free-tier content): the prompt carries no memories, and file/memory tools are
not offered or allowed, so only the task and the web page text it needs reach Gemini.

Standard library only (urllib), so it adds nothing to idle RAM.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from typing import TYPE_CHECKING

from friday.brain.base import REFUSAL_RX, SYSTEM_PROMPT, BrainResult, build_prompt

if TYPE_CHECKING:
    from friday.core import Friday, Task

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
KEY_NAME = "gemini_key"
MAX_ROUNDS = 20
TIMEOUT = 120
REFUSED_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION", "IMAGE_SAFETY"}
GEMINI_NOTE = """

You are running as Friday's Gemini brain. Tools are named without any prefix. File, folder and memory tools are
switched off while Gemini is active (privacy rule); if a task needs them, tell the user to switch back to Claude.
There is no WebSearch tool: for public information, use browser_open with a search URL and browser_read."""


class GeminiHTTPError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _schema(s: dict) -> dict:
    """JSON Schema -> the OpenAPI subset of Gemini's legacy `parameters` field. Open maps
    (additionalProperties) become a string holding a JSON object; `_args` decodes it back."""
    if s.get("type") == "object" and "additionalProperties" in s and not s.get("properties"):
        return {"type": "STRING", "description": (s.get("description", "") + " A JSON object as a string.").strip()}
    out = {"type": str(s.get("type", "string")).upper()}
    for k in ("description", "enum", "nullable"):
        if k in s:
            out[k] = s[k]
    if "items" in s:
        out["items"] = _schema(s["items"])
    if s.get("properties"):
        out["properties"] = {k: _schema(v) for k, v in s["properties"].items()}
        if s.get("required"):
            out["required"] = list(s["required"])
    return out


class GeminiBrain:
    name = "gemini"

    def __init__(self, core: "Friday"):
        self.core = core
        self.histories: dict[str, tuple[list[dict], float]] = {}
        self.legacy_schema = False      # set if the API rejects parametersJsonSchema

    def ready(self) -> bool:
        vault = self.core.services.get("vault")
        try:
            return bool(vault and vault.has(KEY_NAME))
        except Exception:  # noqa: BLE001 — a broken keyring just means "not ready"
            return False

    # ---- tools ---------------------------------------------------------------------------------
    def tools(self) -> list[dict]:
        from friday.server import tool_list
        return tool_list(self.core, brain="gemini")

    def declarations(self) -> list[dict]:
        out = []
        for t in self.tools():
            d = {"name": t["name"], "description": t["description"]}
            if t["inputSchema"].get("properties"):
                if self.legacy_schema:
                    d["parameters"] = _schema(t["inputSchema"])
                else:
                    d["parametersJsonSchema"] = t["inputSchema"]
            out.append(d)
        return out

    def _args(self, name: str, args: dict) -> dict:
        if not self.legacy_schema:
            return args
        from friday.tools.base import REGISTRY
        tool = REGISTRY.get(name)
        for k, spec in (tool.params if tool else {}).items():
            if spec.get("type") == "object" and isinstance(args.get(k), str):
                try:
                    args[k] = json.loads(args[k])
                except json.JSONDecodeError:
                    pass
        return args

    # ---- HTTP ---------------------------------------------------------------------------------
    def _post(self, model: str, body: dict, key: str) -> dict:
        req = urllib.request.Request(API.format(model=model), data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key},
                                     method="POST")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8", "replace"))["error"]["message"]
            except Exception:  # noqa: BLE001
                msg = str(e.reason)
            raise GeminiHTTPError(e.code, msg) from None

    def _request(self, model: str, body: dict, key: str) -> dict:
        """Runs the request on a helper thread so the kill switch never waits for Google."""
        out: dict = {}

        def go():
            try:
                out["r"] = self._post(model, body, key)
            except Exception as e:  # noqa: BLE001
                out["e"] = e

        t = threading.Thread(target=go, daemon=True, name="friday-gemini")
        t.start()
        while t.is_alive():
            t.join(0.2)
            if self.core.cancel_event.is_set():
                raise InterruptedError
        if "e" in out:
            raise out["e"]
        return out["r"]

    def _call(self, model: str, contents: list[dict], key: str) -> dict:
        body = {"systemInstruction": {"parts": [{"text": SYSTEM_PROMPT + GEMINI_NOTE}]},
                "contents": contents,
                "tools": [{"functionDeclarations": self.declarations()}],
                "toolConfig": {"functionCallingConfig": {"mode": "AUTO"}}}
        self.core.count_usage("gemini")
        try:
            return self._request(model, body, key)
        except GeminiHTTPError as e:
            if e.status == 400 and not self.legacy_schema and "parameters" in str(e).lower():
                self.legacy_schema = True
                body["tools"] = [{"functionDeclarations": self.declarations()}]
                return self._request(model, body, key)
            raise

    # ---- conversation -------------------------------------------------------------------------
    def _history(self, channel: str) -> list[dict]:
        hist, last = self.histories.get(channel, ([], 0.0))
        idle = float(self.core.settings.get("brain.session_idle_minutes", 30)) * 60
        return list(hist) if hist and time.time() - last < idle else []

    def _keep(self, channel: str, contents: list[dict]) -> None:
        """Keep the last few exchanges, starting at a user request, with long tool results shortened."""
        starts = [i for i, c in enumerate(contents) if c["role"] == "user" and any("text" in p for p in c["parts"])]
        if len(starts) > 6:
            contents = contents[starts[-6]:]
        for c in contents:
            for p in c["parts"]:
                fr = p.get("functionResponse")
                if fr:
                    for k in ("result", "error"):
                        v = fr["response"].get(k)
                        if isinstance(v, str) and len(v) > 1500:
                            fr["response"][k] = v[:1500] + " …[shortened]"
            c["parts"] = [p for p in c["parts"] if "inlineData" not in p] or [{"text": "[image removed]"}]
        self.histories[channel] = (contents, time.time())

    def _tool_turn(self, calls: list[dict], task: "Task") -> dict:
        parts, images = [], []
        for fc in calls:
            name = fc.get("name", "")
            args = self._args(name, dict(fc.get("args") or {}))
            task.tried.append(f"gemini -> {name}")
            r = self.core.gate.call(name, args, origin="brain:gemini", channel=task.channel)
            text = "\n".join(c.get("text", "") for c in r["content"] if c.get("type") == "text") or "Done."
            images += [{"inlineData": {"mimeType": c.get("mimeType", "image/png"), "data": c["data"]}}
                       for c in r["content"] if c.get("type") == "image"]
            resp = {"name": name, "response": {"result" if r["ok"] else "error": text}}
            if fc.get("id"):
                resp["id"] = fc["id"]
            parts.append({"functionResponse": resp})
        return {"role": "user", "parts": parts + images}

    def run(self, task: "Task") -> BrainResult:
        core = self.core
        model = str(core.settings.get("brain.gemini_model", "gemini-flash-latest"))
        try:
            key = core.services["vault"].get(KEY_NAME)
        except Exception:  # noqa: BLE001
            key = None
        if not key:
            return BrainResult(True, text="The Gemini brain has no gemini_key in the vault. Say 'switch to Claude', "
                                          "or store the key first.", model=model)
        contents = self._history(task.channel)
        contents.append({"role": "user", "parts": [{"text": build_prompt(core, task, "gemini")}]})
        task.tried.append(f"gemini {model}")
        try:
            for _ in range(MAX_ROUNDS):
                data = self._call(model, contents, key)
                block = (data.get("promptFeedback") or {}).get("blockReason")
                cands = data.get("candidates") or []
                if block or not cands:
                    self.histories.pop(task.channel, None)
                    return BrainResult(True, text="Gemini declined this request.", refused=True, model=model)
                cand = cands[0]
                parts = (cand.get("content") or {}).get("parts") or []
                reason = cand.get("finishReason", "")
                if reason in REFUSED_REASONS and not parts:
                    self.histories.pop(task.channel, None)
                    return BrainResult(True, text="Gemini declined this request.", refused=True, model=model)
                if reason == "MALFORMED_FUNCTION_CALL":
                    return BrainResult(False, error="Gemini produced a malformed tool call", model=model)
                contents.append({"role": "model", "parts": parts})
                calls = [p["functionCall"] for p in parts if "functionCall" in p]
                if not calls:
                    text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
                    self._keep(task.channel, contents)
                    return BrainResult(True, text=text, model=model,
                                       refused=reason in REFUSED_REASONS or bool(REFUSAL_RX.search(text[:200])))
                contents.append(self._tool_turn(calls, task))
                if core.cancel_event.is_set():
                    return BrainResult(False, error="cancelled", model=model)
            return BrainResult(False, error=f"Gemini used more than {MAX_ROUNDS} tool rounds", model=model)
        except InterruptedError:
            return BrainResult(False, error="cancelled", model=model)
        except GeminiHTTPError as e:
            self.histories.pop(task.channel, None)
            msg = f"Gemini API error {e.status}: {e}"[:600]
            if e.status in (401, 403) or "api key" in str(e).lower():
                msg += " (the gemini_key in the vault may be wrong)"
            return BrainResult(False, error=msg, limit_hit=e.status == 429, model=model)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            return BrainResult(False, error=f"Gemini not reachable: {e}", model=model)

    def cancel(self) -> None:
        pass  # run() watches core.cancel_event and abandons the request
