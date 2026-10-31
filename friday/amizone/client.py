"""Amizone page fetching (Phase 27). Filled in once the real logged-in pages have been mapped with the user's login
(the login page has a Cloudflare check, so the guardian can't explore it alone). Until then a sync reports that it
needs the user instead of guessing at the site.
"""
from __future__ import annotations

from typing import TYPE_CHECKING

from friday.amizone.sync import NeedsUser

if TYPE_CHECKING:
    from friday.core import Friday


def fetch_all(core: "Friday") -> dict:
    raise NeedsUser("Friday hasn't mapped the Amizone pages yet: log in once so the guardian can learn them")
