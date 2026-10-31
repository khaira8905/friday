"""Permissions editing (Phase 19): only the PIN-protected one-shot helper writes policy.yaml, and nothing that
Friday's tools, the brain or the daemon's HTTP server can reach leads to it."""
from __future__ import annotations

import inspect
import pathlib

import pytest

from friday import policy_helper
from friday.telegram.pin import PinGuard
from friday.tools.base import REGISTRY
from tests.conftest import call

ROOT = pathlib.Path(__file__).resolve().parent.parent


@pytest.fixture
def pinned(core):
    PinGuard(core).set_pin("4826")
    return core


def edit(core, text_change, pin="4826"):
    text = core.paths.policy_file.read_text(encoding="utf-8")
    return policy_helper.apply({"pin": pin, "text": text_change(text)}, core.paths)


def test_right_pin_writes_with_backup_and_audit(pinned):
    core = pinned
    old = core.paths.policy_file.read_text(encoding="utf-8")
    r = edit(core, lambda t: t.replace("daily_limit: 20", "daily_limit: 10"))
    assert r == {"ok": True}
    assert "daily_limit: 10" in core.paths.policy_file.read_text(encoding="utf-8")
    assert core.paths.policy_file.with_suffix(".yaml.bak").read_text(encoding="utf-8") == old
    assert '"policy_edit"' in (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")


def test_wrong_pins_lock_and_nothing_changes(pinned):
    core = pinned
    before = core.paths.policy_file.read_text(encoding="utf-8")
    for i in range(5):
        r = edit(core, lambda t: t + "\n# x", pin="0000")
        assert not r["ok"]
    assert "locked" in r["error"]
    assert not edit(core, lambda t: t + "\n# x")["ok"]                       # right PIN, but locked
    assert core.paths.policy_file.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("change,why", [
    (lambda t: t.replace("    - edit_policy\n", ""), "tiers.never"),
    (lambda t: t.replace('    - "{FridayRoot}"', ""), "zones.deny"),
    (lambda t: t.replace("  auto:\n", "  auto:\n    - payment\n"), "can't be moved"),
    (lambda t: "zones: [broken", "YAML"),
    (lambda t: "just: text\n", "zones"),
])
def test_guarantees_cannot_be_removed(pinned, change, why):
    r = edit(pinned, change)
    assert not r["ok"] and why in r["error"]


def test_no_pin_set_means_no_edits(core):
    r = edit(core, lambda t: t)
    assert not r["ok"] and "no PIN" in r["error"]


# ---- unreachable from Friday's side ------------------------------------------------------------------
def test_no_tool_can_write_policy_or_start_the_helper(core):
    assert "edit_policy" not in REGISTRY and core.policy.tool_tier("edit_policy") == "never"
    for tool in REGISTRY.values():
        src = inspect.getsource(inspect.getmodule(tool.run))
        assert "policy_helper" not in src and "policy_write" not in src, tool.name
    r = call(core, "write_file", path=str(core.paths.policy_file), content="tiers: {}")
    assert not r["ok"]


def test_daemon_server_has_no_route_to_the_helper(core):
    """Only the panel's own process (friday/panel.py) launches the helper; the daemon never does."""
    users = [p.relative_to(ROOT).as_posix() for p in (ROOT / "friday").rglob("*.py")
             if "policy_helper" in p.read_text(encoding="utf-8") and p.name != "policy_helper.py"]
    assert users == ["friday/panel.py"]
    from friday import webapi
    webapi.load_all()
    for path, fn in list(webapi.POST.items()) + list(webapi.GET.items()):
        src = inspect.getsource(fn)
        assert "policy_file" not in src or "read_text" in src, path        # read-only view at most
    # Hammer every POST route with policy-looking bodies: the file must not change.
    before = core.paths.policy_file.read_text(encoding="utf-8")
    for path, fn in webapi.POST.items():
        if path in ("/api/startup",):
            continue
        try:
            fn(core, {"text": "tiers: {}", "yaml": "tiers: {}", "pin": "4826", "name": "policy", "path": "x"})
        except Exception:  # noqa: BLE001 — bad input is fine; changing the policy is not
            pass
    assert core.paths.policy_file.read_text(encoding="utf-8") == before


def test_helper_opens_no_port_and_reads_one_request():
    src = inspect.getsource(policy_helper)
    assert "socket" not in src and "HTTPServer" not in src and "listen" not in src
    assert "sys.stdin.readline()" in src


def test_brain_cannot_reach_panel_bridge(core):
    """The panel's pywebview bridge (policy_write, ask_guardian) lives in the panel process only."""
    from friday.server import tool_list
    for b in ("claude", "gemini", "local"):
        names = {t["name"] for t in tool_list(core, brain=b)}
        assert not {n for n in names if "policy" in n or "guardian" in n}
