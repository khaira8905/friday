"""Apply config\\policy_pending.yaml to config\\policy.yaml with your PIN (Round 10).

    .venv\\Scripts\\python scripts\\apply_policy_pending.py            shows the change, asks for your PIN, applies it
    .venv\\Scripts\\python scripts\\apply_policy_pending.py --dry-run  shows the change only

It only ADDS lines: new tool names to the auto / confirm tiers and to gemini.blocked_tools, each with its reason as a
comment. It refuses if a pending tool already sits in another tier (that would be a change, not an addition) and checks
that every existing rule is still there afterwards. The file is written by Friday's PIN-protected one-shot helper (the
same one the Permissions screen uses); this script never writes policy.yaml itself.
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _tiers(doc: dict) -> dict[str, set]:
    return {t: set((doc.get("tiers") or {}).get(t) or []) for t in ("auto", "confirm", "never")}


def merge(policy_text: str, pending: dict) -> tuple[str, list[str]]:
    doc = yaml.safe_load(policy_text)
    tiers = _tiers(doc)
    add = pending.get("add") or {}
    lines = policy_text.splitlines(keepends=True)
    nl = "\r\n" if "\r\n" in policy_text else "\n"
    changes: list[str] = []

    def insert_before(header: str, new: list[str]) -> None:
        idx = next(i for i, ln in enumerate(lines) if ln.rstrip() == header)
        while idx > 0 and not lines[idx - 1].strip():
            idx -= 1
        lines[idx:idx] = new

    for tier, nxt in (("auto", "  confirm:"), ("confirm", "  never:")):
        new = []
        for name, why in (add.get(tier) or {}).items():
            other = [t for t, s in tiers.items() if name in s and t != tier]
            if other:
                raise ValueError(f"{name} is already in the {other[0]} tier; refusing to move it")
            if name not in tiers[tier]:
                new.append(f"    - {name:<24} # Round 10: {why}{nl}")
                changes.append(f"{tier}: + {name}")
        if new:
            insert_before(nxt, new)
    blocked = set(((doc.get("gemini") or {}).get("blocked_tools")) or [])
    new = [f"    - {n:<24} # Round 10: {why}{nl}" for n, why in (add.get("gemini_blocked") or {}).items() if n not in blocked]
    if new:
        insert_before("  confirm_tools:", new)
        changes += [f"gemini.blocked_tools: + {n}" for n in (add.get("gemini_blocked") or {}) if n not in blocked]
    out = "".join(lines)
    after = yaml.safe_load(out)
    for t, names in tiers.items():                       # nothing loosened, nothing lost
        if not names <= _tiers(after)[t]:
            raise ValueError(f"the {t} tier would lose entries; refusing")
    if not blocked <= set((after.get("gemini") or {}).get("blocked_tools") or []):
        raise ValueError("gemini.blocked_tools would lose entries; refusing")
    for k in doc:
        if k not in ("tiers", "gemini") and after.get(k) != doc[k]:
            raise ValueError(f"section {k} would change; refusing")
    return out, changes


def main(argv: list[str]) -> int:
    policy = ROOT / "config" / "policy.yaml"
    pending = ROOT / "config" / "policy_pending.yaml"
    if not pending.exists():
        print("Nothing pending (config\\policy_pending.yaml doesn't exist).")
        return 0
    text = policy.read_bytes().decode("utf-8")
    new, changes = merge(text, yaml.safe_load(pending.read_text(encoding="utf-8")) or {})
    from friday.paths import Paths
    from friday.policy_rules import validate
    why = validate(new, Paths().folders)
    if why:
        print(f"Refused: the merged policy doesn't pass Friday's own checks: {why}")
        return 1
    if not changes:
        print("Everything in policy_pending.yaml is already in policy.yaml.")
        return 0
    print("These lines will be ADDED to config\\policy.yaml:\n  " + "\n  ".join(changes))
    if "--dry-run" in argv:
        return 0
    pin = getpass.getpass("Your 4-digit Friday PIN (not shown): ")
    from friday.panel import write_policy
    r = write_policy(pin, new)
    print("Applied. policy.yaml.bak keeps the old version." if r.get("ok") else f"Not applied: {r.get('error')}")
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
