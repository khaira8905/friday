"""Policy helper (Phase 19): the ONLY code path that writes config/policy.yaml, and only for the user.

    one JSON line on stdin:  {"pin": "1234", "text": "<the whole new policy.yaml>"}
    one JSON line on stdout: {"ok": true} or {"ok": false, "error": "..."}

Started for a single edit by the chat panel's own process (friday.panel), never by the daemon, and it opens no
port: there is no endpoint that Friday's tools or the brain could reach. It needs the user's 4-digit PIN (the
same salted hash the phone remote uses). After 5 wrong PINs it refuses for 15 minutes.

The new policy must parse, load, and keep the guarantees Friday is built on (hard rules in CLAUDE.md): Friday's
own folder and runtime folder stay deny zones, and edit_policy / delete_permanent / payment / type_password /
type_otp stay in `never`. The previous file is kept as config/policy.yaml.bak. Every attempt is audited.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from friday.policy_rules import MUST_DENY, MUST_NEVER, validate  # noqa: F401  (re-exported)

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60


def apply(request: dict, paths=None) -> dict:
    from friday.audit import Audit
    from friday.paths import Paths
    from friday.state import State
    from friday.telegram.pin import PIN_RX, SECRET, check_hash
    from friday.vault import Vault
    paths = paths or Paths()
    state = State(paths.data / "state.json")
    audit = Audit(paths.logs)
    locked_until = float(state.get("policy_pin_locked_until") or 0)
    if time.time() < locked_until:
        audit.log("policy_edit", {}, "-", "denied", "locked after wrong PINs", origin="policy_helper")
        return {"ok": False, "error": f"locked after {MAX_FAILURES} wrong PINs; try again in "
                                      f"{int((locked_until - time.time()) // 60) + 1} min"}
    stored = Vault(state).get(SECRET)
    if not stored:
        return {"ok": False, "error": "no PIN is set yet: run  .venv\\Scripts\\python -m friday.telegram.pin set"}
    pin = str(request.get("pin") or "")
    if not (PIN_RX.match(pin) and check_hash(pin, stored)):
        n = int(state.get("policy_pin_failures") or 0) + 1
        state.set("policy_pin_failures", n)
        if n >= MAX_FAILURES:
            state.set("policy_pin_locked_until", time.time() + LOCK_SECONDS)
            state.set("policy_pin_failures", 0)
        audit.log("policy_edit", {"attempt": n}, "-", "denied", "wrong PIN", origin="policy_helper")
        return {"ok": False, "error": "wrong PIN" + (f" ({MAX_FAILURES - n} tries left)" if n < MAX_FAILURES
                                                    else "; locked for 15 minutes")}
    state.set("policy_pin_failures", 0)
    text = str(request.get("text") or "")
    why = validate(text, paths.folders)
    if why:
        audit.log("policy_edit", {}, "-", "rejected", why, origin="policy_helper")
        return {"ok": False, "error": why}
    target = paths.policy_file
    backup = target.with_suffix(".yaml.bak")
    backup.write_text(target.read_text(encoding="utf-8"), encoding="utf-8")
    tmp = target.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(target)
    audit.log("policy_edit", {"bytes": len(text)}, "-", "user", "policy.yaml updated with the PIN (backup kept)",
              origin="policy_helper")
    return {"ok": True}


def main() -> int:
    try:
        request = json.loads(sys.stdin.readline() or "{}")
    except json.JSONDecodeError:
        request = {}
    try:
        result = apply(request)
    except Exception as e:  # noqa: BLE001
        result = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    sys.stdout.write(json.dumps(result) + "\n")
    sys.stdout.flush()
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
