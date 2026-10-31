"""Config validation on startup (Phase 25): friendly messages instead of crashes.

policy.yaml must load (and keep its guarantees) or Friday refuses to start — running without a valid policy would be
unsafe — and says exactly what's wrong. friday.yaml problems are warnings: Friday starts with defaults for bad values.
"""
from __future__ import annotations

from pathlib import Path

import yaml

KNOWN_SECTIONS = {"messages", "amizone", "focus_modes", "notifications", "brain", "browser", "voice", "hotkeys",
                  "screens", "apps", "local", "orb", "ui", "weather",
                  "focus", "briefing", "tools", "whatsapp"}


def check_settings(path: Path) -> list[str]:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return []
    except yaml.YAMLError as e:
        mark = getattr(e, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        return [f"friday.yaml isn't valid YAML{where}; Friday uses its defaults until you fix it"]
    if not isinstance(raw, dict):
        return ["friday.yaml should be a list of settings (key: value)"]
    problems = [f"unknown section '{k}' in friday.yaml (ignored)" for k in raw if k not in KNOWN_SECTIONS]
    hk = raw.get("hotkeys") or {}
    if hk and not isinstance(hk, dict):
        problems.append("hotkeys should be a list like  kill: \"ctrl+shift+f12\"")
    budget = (raw.get("local") or {}).get("ram_budget_gb") if isinstance(raw.get("local"), dict) else None
    if budget is not None and not (isinstance(budget, (int, float)) and 1 <= budget <= 8):
        problems.append("local.ram_budget_gb should be a number from 1 to 8")
    return problems


def check_policy(path: Path, folders: dict) -> str:
    """'' if policy.yaml is usable, else a plain explanation."""
    from friday.policy_rules import validate
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as e:
        return f"config/policy.yaml can't be read: {e}"
    why = validate(text, folders)
    return f"config/policy.yaml has a problem: {why}" if why else ""
