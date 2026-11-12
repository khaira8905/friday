"""Minimal Telegram Bot API client (urllib only). Long polling, no webhooks, so no port is ever opened.

The token is only ever part of the request URL to api.telegram.org; it is never logged. Error messages
are scrubbed of it. `base` can point at a fake server for tests.
"""
from __future__ import annotations

import json
import secrets
import urllib.error
import urllib.request
from typing import Any

BASE = "https://api.telegram.org"
MAX_UPLOAD = 49 * 1024 * 1024     # Telegram's bot upload limit is 50 MB


class TelegramError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


class TelegramAPI:
    def __init__(self, token: str, base: str = BASE):
        self._token = token
        self.base = base.rstrip("/")

    def _url(self, method: str) -> str:
        return f"{self.base}/bot{self._token}/{method}"

    def _scrub(self, text: str) -> str:
        return text.replace(self._token, "<token>") if self._token else text

    def _do(self, req: urllib.request.Request, timeout: float) -> Any:
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                desc = json.loads(e.read().decode("utf-8", "replace")).get("description", "")
            except Exception:  # noqa: BLE001
                desc = str(e.reason)
            raise TelegramError(self._scrub(f"Telegram HTTP {e.code}: {desc}"), e.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise TelegramError(self._scrub(f"Telegram not reachable: {e}")) from None
        if not data.get("ok"):
            raise TelegramError(self._scrub(f"Telegram error: {data.get('description', '')}"),
                                int(data.get("error_code") or 0))
        return data.get("result")

    def call(self, method: str, http_timeout: float = 30, **params: Any) -> Any:
        body = json.dumps({k: v for k, v in params.items() if v is not None}).encode("utf-8")
        req = urllib.request.Request(self._url(method), data=body, method="POST",
                                     headers={"Content-Type": "application/json"})
        return self._do(req, http_timeout)

    def upload(self, method: str, field: str, filename: str, data: bytes, http_timeout: float = 120,
               **params: Any) -> Any:
        if len(data) > MAX_UPLOAD:
            raise TelegramError("file is larger than Telegram's 50 MB bot limit")
        boundary = "friday" + secrets.token_hex(12)
        parts = []
        for k, v in params.items():
            if v is None:
                continue
            v = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        safe = filename.replace('"', "").replace("\r", "").replace("\n", "")
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{safe}"\r\n'
                     f"Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        req = urllib.request.Request(self._url(method), data=b"".join(parts), method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        return self._do(req, http_timeout)

    # ---- the few methods Friday uses ------------------------------------------------------------
    def get_me(self) -> dict:
        return self.call("getMe")

    def get_updates(self, offset: int | None, timeout: int = 25) -> list[dict]:
        return self.call("getUpdates", http_timeout=timeout + 10, offset=offset, timeout=timeout,
                         allowed_updates=["message", "callback_query"]) or []

    def send(self, chat_id: int, text: str, buttons: list[list[dict]] | None = None) -> dict:
        markup = {"inline_keyboard": buttons} if buttons else None
        return self.call("sendMessage", chat_id=chat_id, text=text[:4000], reply_markup=markup,
                         disable_web_page_preview=True)

    def edit(self, chat_id: int, message_id: int, text: str) -> None:
        try:
            self.call("editMessageText", chat_id=chat_id, message_id=message_id, text=text[:4000])
        except TelegramError:
            pass   # the message may be too old to edit; not important

    def answer_callback(self, callback_id: str, text: str = "") -> None:
        try:
            self.call("answerCallbackQuery", callback_query_id=callback_id, text=text[:180])
        except TelegramError:
            pass

    def delete(self, chat_id: int, message_id: int) -> None:
        try:
            self.call("deleteMessage", chat_id=chat_id, message_id=message_id)
        except TelegramError:
            pass

    def send_photo(self, chat_id: int, png: bytes, caption: str = "") -> dict:
        return self.upload("sendPhoto", "photo", "screen.png", png, chat_id=chat_id, caption=caption[:1000])

    def send_voice(self, chat_id: int, ogg: bytes, caption: str = "") -> dict:
        """A voice message (OGG Opus): shows up as a playable voice note, not a file."""
        return self.upload("sendVoice", "voice", "voice.ogg", ogg, chat_id=chat_id, caption=caption[:1000] or None)

    def send_document(self, chat_id: int, filename: str, data: bytes, caption: str = "") -> dict:
        return self.upload("sendDocument", "document", filename, data, chat_id=chat_id, caption=caption[:1000])
