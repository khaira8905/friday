"""Vault tools. Secrets are handled by name; their values never come back to the brain."""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.policy import PolicyDenied
from friday.tools.base import I, S, Assessment, ToolError, tool
from friday.tools.browser import _describe, _label, _site, browser
from friday.vault import KEY_RX, check_name

if TYPE_CHECKING:
    from friday.core import Friday


def _masked(value: str) -> str:
    return value[:4] + "…" + value[-2:] if len(value) > 8 else "••••"


def _value_on_page(core: "Friday", ref) -> str:
    b = browser(core)
    if ref is not None:
        d = _describe(core, ref)
        value = (b.run(lambda: b.page().locator(f'[data-friday-ref="{int(ref)}"]').first.evaluate(
            "e => e.value || e.innerText || ''")) or "").strip()
        if not value:
            raise ToolError(f"element [{ref}] ({_label(d)}) is empty")
        return value
    text = b.run(lambda: b.js("text")) or ""
    values = b.run(lambda: b.page().evaluate(
        "() => [...document.querySelectorAll('input, textarea')].map(e => e.value).join('\\n')")) or ""
    m = KEY_RX.search(text + "\n" + values)
    if not m:
        raise ToolError("no API key or token is visible on the page; give the ref of the element that holds it")
    return m.group(0)


@tool("vault_list", "List the names of secrets in Friday's vault (never the values).")
def vault_list(args: dict, core: "Friday"):
    names = core.services["vault"].names()
    return "Vault secrets: " + (", ".join(names) if names else "none")


def _assess_store(args: dict, core: "Friday") -> Assessment:
    name = check_name(args["name"])
    value = _value_on_page(core, args.get("ref"))
    existing = name in core.services["vault"].names()
    return Assessment(tier="confirm", title=f"Save a secret from {_site(core)} into the vault",
                      payload={"Site": _site(core), "Save as": name, "Value": _masked(value),
                               "Where": "Windows Credential Manager" + (" (replaces the old value)" if existing else "")})


@tool("vault_store_from_page", "Save an API key/token shown on the current page into the vault under a name "
      "(e.g. gemini_key, telegram_token). Without ref, the first key-shaped value on the page is used. "
      "The value is never shown to you.", {"name": S, "ref": I}, ["name"], assess=_assess_store)
def vault_store_from_page(args: dict, core: "Friday"):
    name = check_name(args["name"])
    core.services["vault"].set(name, _value_on_page(core, args.get("ref")))
    return f"Stored in the vault as '{name}'."


def _assess_fill(args: dict, core: "Friday") -> Assessment:
    b = browser(core)
    host = _site(core)
    site = b.vault_site(host)
    if not site:
        raise PolicyDenied(f"vault passwords are not enabled for {host} (policy.yaml: vault_passwords)")
    allowed = {site.get("secret"), site.get("username_secret")} - {None}
    if args["secret"] not in allowed:
        raise PolicyDenied(f"secret '{args['secret']}' is not allowed on {host}")
    d = _describe(core, args["ref"])
    if d.get("tag") != "input" or d.get("type") not in ("", "text", "email", "password"):
        raise PolicyDenied("vault values can only be filled into a username or password box")
    if not core.services["vault"].has(args["secret"]):
        raise ToolError(f"the vault has no '{args['secret']}'")
    return Assessment()


@tool("browser_fill_secret", "Fill a login field from the vault on a site the user allowed in policy.yaml. "
      "Pass the secret's name, never a value.", {"ref": I, "secret": S}, ["ref", "secret"], assess=_assess_fill)
def browser_fill_secret(args: dict, core: "Friday"):
    b = browser(core)
    value = core.services["vault"].get(args["secret"])
    b.run(lambda: b.page().locator(f'[data-friday-ref="{int(args["ref"])}"]').first.fill(value, timeout=15000))
    return f"Filled from the vault secret '{args['secret']}'."
