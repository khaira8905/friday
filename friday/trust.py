"""Trusted domains for opening pages (browser_open, open_url). Policy section `web`, approved by the user 2026-11-01.

A page may open without asking when its domain is
- in trusted_domains.yaml (Friday's folder; you can edit it: delete a line to forget a domain), or
- a subdomain of one listed there, or
- the domain of a link that came from a search result in this session (research_search results, or links on a
  search-engine results page listed in `web.search_hosts` that Friday read).
Anything else needs your approval once; the approved domain is then added to trusted_domains.yaml.
Search-result domains are allowed for the session but not written to the list (only what you approved is).
"""
from __future__ import annotations

import threading
from datetime import date
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

import yaml

if TYPE_CHECKING:
    from friday.core import Friday

DEFAULTS = {"google.com": "default", "bing.com": "default", "duckduckgo.com": "default", "arxiv.org": "default",
            "semanticscholar.org": "default", "web.whatsapp.com": "default", "aistudio.google.com": "default"}
_lock = threading.Lock()


def host_of(url: str) -> str:
    h = (urlparse(url).hostname or "").lower().rstrip(".")
    return h[4:] if h.startswith("www.") else h


def _covers(entry: str, host: str) -> bool:
    entry = entry.lower().strip().lstrip(".")
    entry = entry[4:] if entry.startswith("www.") else entry
    return bool(entry) and (host == entry or host.endswith("." + entry))


class DomainTrust:
    def __init__(self, core: "Friday"):
        self.core = core
        self.path = core.paths.root / "trusted_domains.yaml"
        self._search_hosts: set[str] = set()

    # ---- the editable list ------------------------------------------------------------------------
    def load(self) -> dict[str, str]:
        with _lock:
            if not self.path.exists():
                self._write(dict(DEFAULTS))
            try:
                raw = yaml.safe_load(self.path.read_text(encoding="utf-8")) or {}
            except yaml.YAMLError:
                return {}   # a broken file trusts nothing (everything asks) rather than everything
        doms = raw.get("domains") or {}
        if isinstance(doms, list):          # allow a plain list when edited by hand
            doms = {str(d): "" for d in doms}
        return {str(k).lower(): str(v or "") for k, v in doms.items()}

    def _write(self, doms: dict[str, str]) -> None:
        head = ("# Domains Friday may open without asking (subdomains included). You can edit this file:\n"
                "# delete a line to make Friday ask again. New domains are added only after you approve them.\n")
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(head + yaml.safe_dump({"domains": doms}, sort_keys=True, allow_unicode=True), encoding="utf-8")
        tmp.replace(self.path)

    def add(self, host: str, why: str) -> None:
        doms = self.load()
        if any(_covers(d, host) for d in doms):
            return
        doms[host] = why
        with _lock:
            self._write(doms)

    # ---- search results ---------------------------------------------------------------------------
    def note_search_links(self, urls) -> None:
        hosts = set()
        for u in urls:
            if not u:
                continue
            p = urlparse(u)
            if p.path == "/url" and "q" in parse_qs(p.query):        # Google's redirect links
                u = parse_qs(p.query)["q"][0]
            h = host_of(u)
            if h:
                hosts.add(h)
        with _lock:
            self._search_hosts |= hosts

    def is_search_page(self, url: str) -> bool:
        h = host_of(url)
        return any(_covers(s, h) for s in self.core.policy.section("web", {}).get("search_hosts") or ())

    # ---- decisions --------------------------------------------------------------------------------
    def needs_approval(self, url: str) -> bool:
        if not self.core.policy.section("web", {}).get("approve_new_domains"):
            return False
        h = host_of(url)
        if not h:
            return True
        if any(_covers(d, h) for d in self.load()):
            return False
        with _lock:
            return h not in self._search_hosts

    def approved(self, url: str) -> None:
        h = host_of(url)
        if h:
            self.add(h, f"approved {date.today().isoformat()}")


def trust(core: "Friday") -> DomainTrust:
    if "trust" not in core.services:
        core.services["trust"] = DomainTrust(core)
    return core.services["trust"]
