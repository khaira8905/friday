"""Browser tools. Every page is untrusted data; risky clicks and typing are confirm-tier;
passwords, OTPs and card details are never typed by Friday (handoff to the user instead)."""
from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlparse

from friday.browser import Browser
from friday.policy import PolicyDenied
from friday.tools.base import B, I, S, Assessment, HandoffNeeded, ToolError, image_content, tool, untrusted
from friday.vault import KEY_RX, mask

if TYPE_CHECKING:
    from friday.core import Friday

PERSONAL_LABEL = re.compile(r"\b(name|e-?mail|phone|mobile|contact|address|city|pin ?code|zip|postal|dob|date of birth|"
                            r"birth|gender|aadh?aa?r|pan|passport|roll|enrol+ment|student|father|mother|guardian|"
                            r"account|ifsc|upi|signature|tel)\b", re.I)
PERSONAL_VALUE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|(?:\+?91[\s-]?)?[6-9]\d{9}\b|\b\d{6,}\b")
SECRET_FIELD = re.compile(r"pass(word|code)?|pwd|otp|one.?time|verification.?code|auth.?code|security.?code|"
                          r"\bpin\b|cvv|cvc|card.?(number|no)|expiry|upi.?pin|current-password|new-password", re.I)
SUBMIT_WORDS = re.compile(r"\b(submit|send|post|save|confirm|register|sign ?up|apply|order|book|delete|remove|"
                          r"finish|publish|upload|transfer|unsubscribe|accept)\b", re.I)
PAY_WORDS = re.compile(r"\b(pay|buy now|place order|checkout|proceed to pay|make payment|add card)\b", re.I)


def wanted_kind(core: "Friday") -> str:
    """'brave' or 'chrome': the current task's "in Brave"/"in Chrome", else the browser.default setting."""
    flag = core.current.flags.get("browser") if core.current else None
    kind = str(flag or core.settings.get("browser.default", "chrome")).lower()
    return kind if kind in ("chrome", "brave") else "chrome"


def browser(core: "Friday") -> Browser:
    """The one browser service. If the task wants the other browser, the open one is closed first."""
    from friday.browser import BrowserMissing, find_brave
    kind = wanted_kind(core)
    if kind == "brave":
        try:
            find_brave(core)
        except BrowserMissing as e:
            raise ToolError(str(e)) from None
    b = core.services.get("browser")
    if b is None:
        b = core.services["browser"] = Browser(core, kind)
    elif b.kind != kind:
        b.close()
        b.kind = kind
    return b


def _describe(core: "Friday", ref) -> dict:
    b = browser(core)
    d = b.run(lambda: b.js("describe", int(ref)))
    if not d:
        raise ToolError(f"there is no element [{ref}] on the page now; call browser_read again (if it never appears, "
                        "vision_look on the browser window can find it by sight; the user approves it)")
    return d


def _site(core: "Friday") -> str:
    b = browser(core)
    return b.run(b.host)


def _label(f: dict) -> str:
    return f.get("label") or f.get("placeholder") or f.get("name") or f.get("id") or f.get("text") or f.get("tag", "")


def _is_secret(f: dict) -> bool:
    blob = " ".join(str(f.get(k, "")) for k in ("name", "id", "label", "placeholder", "autocomplete"))
    return f.get("type") == "password" or bool(SECRET_FIELD.search(blob))


def _form_payload(d: dict) -> dict:
    return {f"Field: {_label(f)}"[:60]: str(f.get("value", "")) for f in (d.get("formFields") or [])[:25]}


def _after_action(b: Browser) -> str:
    b.settle()
    p = b.page()
    ho = b.handoff_reason()
    if ho:
        raise HandoffNeeded(*ho)
    return f"Now on: {p.title()} ({p.url})"


def _line(e: dict) -> str:
    kind = e["tag"] + (f"[{e['type']}]" if e.get("type") else "")
    parts = [kind, repr(_label(e))[:90]]
    if e.get("text") and e.get("text") != _label(e):
        parts.append(f"text={e['text'][:60]!r}")
    if "value" in e and e["value"]:
        parts.append(f"value={e['value'][:60]!r}")
    if "checked" in e:
        parts.append("checked" if e["checked"] else "unchecked")
    if e.get("options"):
        parts.append("options=" + " | ".join(e["options"][:12]))
    if e.get("href"):
        parts.append("→ " + e["href"][:80])
    if e.get("isSubmit"):
        parts.append("(submits form)")
    return " ".join(parts)


# ---- open / read ----------------------------------------------------------------------------
def _assess_open(args: dict, core: "Friday") -> Assessment:
    if urlparse(args["url"]).scheme not in ("http", "https"):
        raise PolicyDenied("only http and https pages can be opened")
    from friday.tools.system import _assess_new_site
    return _assess_new_site(args["url"], core)


@tool("browser_open", "Open a web page in Friday's own Chrome window (separate profile). "
      "Then call browser_read to see the page.", {"url": S}, ["url"], assess=_assess_open)
def browser_open(args: dict, core: "Friday"):
    from friday.tools.system import remember_site
    remember_site(args["url"], core)
    b = browser(core)

    def go():
        b.page().goto(args["url"], wait_until="domcontentloaded", timeout=45000)
        return _after_action(b)
    return b.run(go)


@tool("browser_read", "Read the current page: title, URL, visible text and numbered interactive elements "
      "([ref] numbers are used by browser_click / browser_type).", {"max_chars": I}, [])
def browser_read(args: dict, core: "Friday"):
    b = browser(core)
    limit = min(int(args.get("max_chars") or 8000), 30000)

    def go():
        b.settle()
        p = b.page()
        return p.title(), p.url, b.js("text") or "", b.js("snapshot") or [], b.vault_site(b.host())
    title, url, text, els, vault = b.run(go)
    from friday.trust import trust
    if trust(core).is_search_page(url):   # result links on a search page may be opened without asking
        trust(core).note_search_links(e.get("href", "") for e in els)
    text = mask(re.sub(r"\n{3,}", "\n\n", text))
    for e in els:   # keys shown in input boxes are hidden too
        for k in ("value", "text", "label"):
            if e.get(k):
                e[k] = mask(e[k])
    body = (f"Title: {title}\nURL: {url}\n\nText:\n{text[:limit]}"
            + ("\n…[text truncated]" if len(text) > limit else "")
            + "\n\nInteractive elements:\n" + "\n".join(f"[{e['ref']}] {_line(e)}" for e in els))
    note = "\n(This site is allowed for vault passwords: use browser_fill_secret on the password field.)" if vault else ""
    return untrusted(body, f"web page {url}") + note


# ---- click / type / forms ---------------------------------------------------------------------
def _assess_click(args: dict, core: "Friday") -> Assessment:
    d = _describe(core, args["ref"])
    site = _site(core)
    blob = " ".join(str(d.get(k, "")) for k in ("text", "label", "name", "id"))
    if PAY_WORDS.search(blob):
        raise HandoffNeeded("payment", f"press '{d.get('text') or 'pay'}' on {site} yourself if you want to pay")
    if d.get("isSubmit") or SUBMIT_WORDS.search(blob) or (d.get("inForm") and d["tag"] == "button"):
        return Assessment(tier="confirm", title=f"Click “{_label(d)}” on {site} (submits/sends)",
                          payload={"Site": site, "Button": _label(d), **_form_payload(d)},
                          trust_key=site, submit=True)
    return Assessment()


@tool("browser_click", "Click an element by its [ref] number from browser_read. Clicking submit/send-style "
      "buttons asks the user first.", {"ref": I}, ["ref"], assess=_assess_click)
def browser_click(args: dict, core: "Friday"):
    b = browser(core)

    def go():
        loc = b.page().locator(f'[data-friday-ref="{int(args["ref"])}"]').first
        if not loc.count():
            raise ToolError("that element is gone; call browser_read again")
        loc.click(timeout=15000)
        return _after_action(b)
    return b.run(go)


def _assess_type(args: dict, core: "Friday") -> Assessment:
    d = _describe(core, args["ref"])
    if _is_secret(d):
        raise PolicyDenied("Friday never types passwords, OTPs or card details. Call request_handoff so the user types it.")
    site = _site(core)
    blob = " ".join(str(d.get(k, "")) for k in ("name", "id", "label", "placeholder", "autocomplete"))
    personal = PERSONAL_LABEL.search(blob) or PERSONAL_VALUE.search(args["text"])
    if personal or args.get("submit"):
        return Assessment(tier="confirm", title=f"Type into “{_label(d)}” on {site}"
                          + (" and press Enter" if args.get("submit") else ""),
                          payload={"Site": site, "Field": _label(d), "Text": args["text"]},
                          trust_key=site, submit=bool(args.get("submit")))
    return Assessment()


@tool("browser_type", "Type text into a field by [ref]. submit=true presses Enter afterwards. Personal data "
      "(name, email, phone, IDs...) needs the user's approval; passwords/OTPs are never typed.",
      {"ref": I, "text": S, "submit": B}, ["ref", "text"], assess=_assess_type)
def browser_type(args: dict, core: "Friday"):
    b = browser(core)

    def go():
        loc = b.page().locator(f'[data-friday-ref="{int(args["ref"])}"]').first
        loc.fill(args["text"], timeout=15000)
        if args.get("submit"):
            loc.press("Enter")
            return _after_action(b)
        return "Typed."
    return b.run(go)


def _assess_fill(args: dict, core: "Friday") -> Assessment:
    fields = args.get("fields") or {}
    if not isinstance(fields, dict) or not fields:
        raise ToolError("fields must be an object like {\"12\": \"value\"}")
    site = _site(core)
    payload = {"Site": site}
    for ref, value in fields.items():
        d = _describe(core, ref)
        if _is_secret(d):
            raise PolicyDenied("Friday never types passwords, OTPs or card details. Call request_handoff instead.")
        payload[f"[{ref}] {_label(d)}"[:70]] = str(value)
    return Assessment(tier="confirm", title=f"Fill {len(fields)} field(s) on {site}", payload=payload)


@tool("browser_fill_form", "Fill several fields at once: fields = {ref: value}. Selects take the option text, "
      "checkboxes take true/false. Does not submit. Always asks the user first.",
      {"fields": {"type": "object", "additionalProperties": {"type": "string"}}}, ["fields"], assess=_assess_fill)
def browser_fill_form(args: dict, core: "Friday"):
    b = browser(core)

    def go():
        page = b.page()
        for ref, value in args["fields"].items():
            d = b.js("describe", int(ref)) or {}
            loc = page.locator(f'[data-friday-ref="{int(ref)}"]').first
            if d.get("tag") == "select":
                try:
                    loc.select_option(label=str(value), timeout=10000)
                except Exception:  # noqa: BLE001
                    loc.select_option(value=str(value), timeout=10000)
            elif d.get("type") in ("checkbox", "radio"):
                (loc.check if str(value).lower() in ("true", "yes", "1", "on") else loc.uncheck)(timeout=10000)
            else:
                loc.fill(str(value), timeout=10000)
        return f"Filled {len(args['fields'])} field(s). Not submitted."
    return b.run(go)


def _assess_submit(args: dict, core: "Friday") -> Assessment:
    d = _describe(core, args["ref"])
    site = _site(core)
    if PAY_WORDS.search(f"{d.get('text', '')} {d.get('label', '')}"):
        raise HandoffNeeded("payment", f"submit the payment on {site} yourself if you want to")
    return Assessment(tier="confirm", title=f"Submit the form on {site}",
                      payload={"Site": site, **_form_payload(d)}, trust_key=site, submit=True)


@tool("browser_submit", "Submit the form that contains element [ref] (a field or its submit button). "
      "Always asks the user first.", {"ref": I}, ["ref"], assess=_assess_submit)
def browser_submit(args: dict, core: "Friday"):
    b = browser(core)

    def go():
        d = b.js("describe", int(args["ref"])) or {}
        if d.get("isSubmit"):
            b.page().locator(f'[data-friday-ref="{int(args["ref"])}"]').first.click(timeout=15000)
        elif not b.js("requestSubmit", int(args["ref"])):
            raise ToolError("that element is not inside a form")
        return _after_action(b)
    return b.run(go)


# ---- download / screenshot / handoff -----------------------------------------------------------
def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", unquote(name)).strip(" .") or "download"
    return name[:150]


@tool("browser_download", "Download a file into Downloads\\Friday, by clicking element [ref] or from a url.",
      {"ref": I, "url": S}, [])
def browser_download(args: dict, core: "Friday"):
    b = browser(core)
    folder = core.paths.friday_downloads

    def target(name: str):
        p = folder / _safe_name(name)
        n = 1
        while p.exists():
            p = folder / f"{p.stem} ({n}){p.suffix}"
            n += 1
        core.policy.check_write(p)
        return p

    def go():
        page = b.page()
        if args.get("url"):
            resp = b.ctx.request.get(args["url"], timeout=120000)
            if not resp.ok:
                raise ToolError(f"download failed: HTTP {resp.status}")
            if int(resp.headers.get("content-length") or 0) > 300 * 2**20:
                raise ToolError("file is larger than 300 MB")
            p = target(urlparse(args["url"]).path.rsplit("/", 1)[-1] or "download")
            p.write_bytes(resp.body())
        elif args.get("ref") is not None:
            with page.expect_download(timeout=90000) as dl:
                page.locator(f'[data-friday-ref="{int(args["ref"])}"]').first.click(timeout=15000)
            p = target(dl.value.suggested_filename)
            dl.value.save_as(str(p))
        else:
            raise ToolError("give a ref or a url")
        return f"Saved {p.name} to {p.parent} ({p.stat().st_size // 1024} KB)"
    return b.run(go, timeout=300)


@tool("browser_screenshot", "Take a screenshot of the current page for the user to review "
      "(saved in Downloads\\Friday\\screenshots).", {"full_page": B}, [])
def browser_screenshot(args: dict, core: "Friday"):
    b = browser(core)
    folder = core.paths.friday_downloads / "screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"page-{time.strftime('%Y%m%d-%H%M%S')}.png"
    if KEY_RX.search(b.run(lambda: b.js("text")) or ""):
        raise PolicyDenied("the page shows an API key or token; no screenshot (save it with vault_store_from_page)")
    png = b.run(lambda: b.page().screenshot(path=str(path), full_page=bool(args.get("full_page"))))
    return image_content(png, f"Screenshot saved to {path}")


@tool("request_handoff", "Pause and hand control to the user for a login, password, OTP, CAPTCHA or payment "
      "step. Give a short instruction. Returns when the user presses Continue.", {"instruction": S}, ["instruction"])
def request_handoff(args: dict, core: "Friday"):
    raise HandoffNeeded("brain asked", args["instruction"].strip().rstrip("."))
