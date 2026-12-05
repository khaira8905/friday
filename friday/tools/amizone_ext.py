"""Amizone through the extension (Phase 50). New tools; each needs its line in config/policy.yaml, so until the user
applies config/policy_pending.yaml (PIN) the gate denies them like any unlisted tool.

amizone_login_fill     user only: opens Amizone's login page in the user's Chrome and, if amizone is on the per-site
                       password list, fills the username and password from the vault. Never the CAPTCHA, never "Log in".
amizone_feedback_fill  asks first: fills each faculty's feedback form with the ratings and comments the user chose,
                       and stops before Submit (the user presses it). Never sent to Gemini.
amizone_draft          user only: a draft .docx for an assignment the user marked "ungraded" themselves.
There is no tool that uploads or submits anything on Amizone (tests/test_phase50.py proves it).
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from friday.tools.base import Assessment, S, ToolError, tool

if TYPE_CHECKING:
    from friday.core import Friday

AMIZONE_HOST = "s.amizone.net"


def _bridge(core: "Friday"):
    from friday.amizone import bridge
    b = bridge.get(core)
    if not b.connected():
        raise ToolError(bridge.NOT_CONNECTED)
    return b


def _vault_login(core: "Friday") -> tuple[str, str] | None:
    """The saved Amizone login, only if policy's per-site password list allows filling it on Amizone."""
    vp = core.policy.section("vault_passwords", {}) or {}
    if not vp.get("enabled"):
        return None
    site = next((s for s in vp.get("sites") or [] if isinstance(s, Mapping) and s.get("host") == AMIZONE_HOST), None)
    if not site:
        return None
    vault = core.services["vault"]
    user = vault.get(site.get("username_secret", "amizone_username"))
    pw = vault.get(site.get("secret", "amizone_password"))
    return (user, pw) if user and pw else None


@tool("amizone_login_fill", "Open Amizone's login page in your Chrome and fill your saved username and password "
      "(never the CAPTCHA, never presses Log in).", claude=False, gemini=False)
def amizone_login_fill(args: dict, core: "Friday"):
    b = _bridge(core)
    creds = _vault_login(core)
    if creds is None:
        r = b.send("open", {"path": "/", "active": True}, origin="user")
        if not r.get("ok"):
            raise ToolError(r.get("error") or "couldn't open Amizone")
        return "Amizone's login page is open in Chrome. Log in there (Friday has no saved login it may fill)."
    r = b.send("fill_login", {"username": creds[0], "password": creds[1]}, origin="user")
    if r.get("handoff"):
        return "Amizone is showing a human check in Chrome. Finish it there; Friday never tries to get past it."
    if r.get("already"):
        return "You're already logged in to Amizone."
    if not r.get("ok"):
        raise ToolError(r.get("error") or "couldn't fill the login")
    return ("Filled your username and password on Amizone's login page in Chrome. Type the CAPTCHA and press Log in "
            "yourself." if r.get("captcha") else "Filled your username and password in Chrome. Press Log in yourself.")


def _forms(args: dict, core: "Friday") -> list[dict]:
    if args.get("same_as_last"):
        from friday.amizone.sync import get
        forms = get(core).store.meta("feedback_last") or []
        if not forms:
            raise ToolError("there is no earlier feedback to repeat; choose the ratings first")
        return forms
    out = []
    for f in (args.get("forms") or [])[:40]:
        if not isinstance(f, dict) or not str(f.get("faculty", "")).strip():
            raise ToolError("each form needs a faculty name, a rating 1-5 and an optional comment")
        rating = int(f.get("rating", 0))
        if not 1 <= rating <= 5:
            raise ToolError(f"the rating for {f['faculty']} must be 1 to 5")
        out.append({"faculty": str(f["faculty"]).strip()[:80], "rating": rating,
                    "comment": str(f.get("comment") or "").strip()[:1000]})
    if not out:
        raise ToolError("no feedback forms given")
    return out


def _assess_feedback(args: dict, core: "Friday") -> Assessment:
    forms = _forms(args, core)
    return Assessment(tier="confirm", title="Fill Amizone faculty feedback (Friday stops before Submit)",
                      payload={f["faculty"]: f"rating {f['rating']}/5" + (f"; comment: {f['comment']}" if f["comment"]
                                                                         else "") for f in forms})


@tool("amizone_feedback_fill", "Fill Amizone faculty feedback forms with the ratings (1-5) and comments the user chose, "
      "then stop before Submit (the user presses it). forms: [{faculty, rating, comment}] or same_as_last=true.",
      {"forms": {"type": "array", "items": {"type": "object"}}, "same_as_last": {"type": "boolean"}},
      assess=_assess_feedback, gemini=False)
def amizone_feedback_fill(args: dict, core: "Friday"):
    forms = _forms(args, core)
    r = _bridge(core).send("fill_feedback", {"forms": forms}, timeout=120, origin="user")
    if r.get("handoff"):
        return "Amizone is showing a human check in Chrome. Finish it there, then ask again."
    if r.get("logged_out"):
        return "Amizone wants you to log in first (say 'log in to Amizone'), then ask again."
    if not r.get("ok"):
        raise ToolError(r.get("error") or "couldn't fill the feedback forms")
    from friday.amizone.sync import get
    get(core).store.set_meta("feedback_last", forms)
    done = [x for x in r.get("results") or [] if x.get("found")]
    missed = [x["faculty"] for x in r.get("results") or [] if not x.get("found")]
    return (f"Filled {len(done)} of {len(forms)} feedback forms in Chrome and stopped before Submit (it is "
            "highlighted). Check them and press Submit yourself." + (f" Not found: {', '.join(missed)}." if missed else ""))


@tool("amizone_draft", "Write a draft .docx for an Amizone assignment the user marked ungraded. User only.",
      {"id": S}, ["id"], claude=False, gemini=False)
def amizone_draft(args: dict, core: "Friday"):
    from friday.amizone import bridge, drafts
    from friday.amizone.sync import get
    aid = str(args.get("id") or "")
    brief = ""
    b = bridge.get(core)
    a = next((x for x in get(core).store.assignments(include_gone=True) if x["id"] == aid), None)
    if a and b.connected() and str(a.get("link") or "").startswith("/"):
        r = b.send("brief", {"path": a["link"]}, timeout=60, origin="user")
        brief = str(r.get("text") or "") if r.get("ok") else ""
    r = drafts.draft(core, aid, brief)
    if not r["ok"]:
        raise ToolError(r["error"])
    return f"Draft saved: {r['path']} (marked 'Draft for review'). Nothing was uploaded or submitted."
