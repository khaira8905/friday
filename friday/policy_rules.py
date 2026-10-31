"""Read-only checks for a policy.yaml text (Phase 25): the guarantees Friday is built on.

Shared by the policy helper (before it writes), the startup check and the doctor. It never writes anything, so
importing it gives no way to change the policy (only the PIN-gated helper writes config/policy.yaml).
"""
from __future__ import annotations

import tempfile
from pathlib import Path

import yaml

MUST_NEVER = {"edit_policy", "delete_permanent", "payment", "type_password", "type_otp"}
MUST_DENY = {"{FridayRoot}", "{LocalAppData}\\Friday"}


def validate(text: str, folders: dict) -> str:
    """'' if the policy text is acceptable, else the reason."""
    from friday.policy import Policy
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as e:
        return f"not valid YAML: {e}"
    if not isinstance(raw, dict) or not isinstance(raw.get("zones"), dict) or not isinstance(raw.get("tiers"), dict):
        return "the policy needs 'zones' and 'tiers' sections"
    never = set((raw["tiers"].get("never") or []))
    if not MUST_NEVER <= never:
        return "these must stay in tiers.never: " + ", ".join(sorted(MUST_NEVER - never))
    deny = set(raw["zones"].get("deny") or [])
    if not MUST_DENY <= deny:
        return "Friday's own folders must stay in zones.deny: " + ", ".join(sorted(MUST_DENY - deny))
    from friday.permissions import validate as permissions_problem
    why = permissions_problem(raw)
    if why:
        return why
    for tier in ("auto", "confirm"):
        overlap = MUST_NEVER & set(raw["tiers"].get(tier) or [])
        if overlap:
            return f"{', '.join(sorted(overlap))} can't be moved out of never"
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "policy.yaml"
        p.write_text(text, encoding="utf-8")
        try:
            Policy(p, folders)
        except Exception as e:  # noqa: BLE001 — anything that won't load is refused
            return f"the policy doesn't load: {e}"
    return ""
