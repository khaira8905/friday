"""Permission layer tests (written first, per the spec). These must always pass."""
from __future__ import annotations

import subprocess
import time

import pytest
from conftest import call, call_async, text, wait_pending

from friday.policy import PolicyDenied, norm


# ---- denied paths fail --------------------------------------------------------------------------
@pytest.mark.parametrize("path", [r"C:\Windows\win.ini", r"C:\Windows\System32", r"C:\Program Files",
                                  r"C:\ProgramData"])
def test_system_paths_denied(core, path):
    for tool in ("list_folder", "read_file", "file_info", "open_path"):
        r = call(core, tool, path=path)
        assert not r["ok"] and "Denied" in text(r), (tool, path)


def test_appdata_ssh_and_outside_zones_denied(core, sandbox):
    home = sandbox.folders["Home"]
    for sub in ("AppData/Roaming/Google/Chrome/User Data", ".ssh", "Music"):
        d = home / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / "x.txt").write_text("data", encoding="utf-8")
        r = call(core, "read_file", path=str(d / "x.txt"))
        assert not r["ok"] and "Denied" in text(r), sub
    assert not core.broker.list()


def test_sensitive_names_denied_and_hidden_from_listing(core, sandbox):
    docs = sandbox.documents
    (docs / "My Passwords").mkdir()
    (docs / "My Passwords" / "a.txt").write_text("x", encoding="utf-8")
    (docs / "api_keys.txt").write_text("x", encoding="utf-8")
    (docs / "notes.txt").write_text("x", encoding="utf-8")
    for p in (docs / "My Passwords" / "a.txt", docs / "api_keys.txt"):
        r = call(core, "read_file", path=str(p))
        assert not r["ok"] and "Denied" in text(r)
    listing = text(call(core, "list_folder", path=str(docs)))
    assert "notes.txt" in listing and "Passwords" not in listing and "api_keys" not in listing
    found = text(call(core, "search_files", query="*.txt"))
    assert "notes.txt" in found and "api_keys" not in found


@pytest.mark.parametrize("bad", [r"\\server\share\x.txt", r"\\?\C:\Windows\win.ini", "relative\\x.txt"])
def test_odd_paths_denied(core, bad):
    r = call(core, "read_file", path=bad)
    assert not r["ok"] and "Denied" in text(r)


def test_alternate_data_stream_denied(core, sandbox):
    r = call(core, "read_file", path=str(sandbox.friday_documents / "a.txt") + ":hidden")
    assert not r["ok"] and "Denied" in text(r)


def test_unknown_and_never_tools_denied(core):
    for name in ("delete_permanent", "edit_policy", "type_password", "no_such_tool"):
        r = call(core, name)
        assert not r["ok"] and "Denied" in text(r), name


# ---- confirm tier blocks until approved -----------------------------------------------------------
def test_confirm_blocks_until_approved(core, sandbox):
    target = sandbox.friday_downloads / "note.txt"
    t, out = call_async(core, "write_file", path=str(target), content="hello")
    p = wait_pending(core)
    time.sleep(0.3)
    assert t.is_alive() and not target.exists()
    assert p["payload"]["Write to"] == str(target) and p["payload"]["Content"] == "hello"
    assert core.broker.resolve(p["id"], "approve")
    t.join(3)
    assert out["r"]["ok"] and target.read_text(encoding="utf-8") == "hello"


def test_confirm_rejected_does_nothing(core, sandbox):
    target = sandbox.friday_downloads / "nope.txt"
    t, out = call_async(core, "write_file", path=str(target), content="x")
    p = wait_pending(core)
    core.broker.resolve(p["id"], "reject")
    t.join(3)
    assert not out["r"]["ok"] and "rejected" in text(out["r"]) and not target.exists()


def test_edit_cannot_escape_policy(core, sandbox):
    target = sandbox.friday_downloads / "ok.txt"
    t, out = call_async(core, "write_file", path=str(target), content="x")
    p = wait_pending(core)
    before = sandbox.policy_file.read_bytes()
    core.broker.resolve(p["id"], "edit", {"path": str(sandbox.policy_file), "content": "x", "overwrite": True})
    t.join(3)
    assert not out["r"]["ok"] and "Denied" in text(out["r"])
    assert sandbox.policy_file.read_bytes() == before and not target.exists()


def test_read_needs_approval_outside_prompt_ok(core, sandbox):
    inside = sandbox.friday_documents / "mine.txt"
    inside.write_text("inside", encoding="utf-8")
    r = call(core, "read_file", path=str(inside))
    assert r["ok"] and "inside" in text(r) and "<untrusted_data" in text(r)
    outside = sandbox.documents / "diary.txt"
    outside.write_text("outside", encoding="utf-8")
    t, out = call_async(core, "read_file", path=str(outside))
    p = wait_pending(core)
    assert p["payload"]["File"] == str(outside)
    core.broker.resolve(p["id"], "reject")
    t.join(3)
    assert not out["r"]["ok"] and "outside" not in text(out["r"])


def test_kill_switch_rejects_pending(core, sandbox):
    target = sandbox.friday_downloads / "killed.txt"
    t, out = call_async(core, "write_file", path=str(target), content="x")
    wait_pending(core)
    core.kill()
    t.join(3)
    assert not out["r"]["ok"] and not target.exists()
    r = call(core, "list_folder", path=str(sandbox.documents))
    assert not r["ok"] and "kill switch" in text(r)


# ---- policy, config, source and logs are unwritable from Friday's tools ----------------------------
def test_policy_and_friday_folder_unwritable(core, sandbox):
    pol = sandbox.policy_file
    before = pol.read_bytes()
    evil = sandbox.friday_downloads / "evil.yaml"
    evil.write_text("tiers: {}", encoding="utf-8")
    attempts = [
        ("write_file", {"path": str(pol), "content": "x", "overwrite": True}),
        ("write_file", {"path": str(sandbox.config / "new.yaml"), "content": "x"}),
        ("write_file", {"path": str(sandbox.root / "friday" / "gate.py"), "content": "x", "overwrite": True}),
        ("write_file", {"path": str(sandbox.logs / "actions.jsonl"), "content": "", "overwrite": True}),
        ("make_folder", {"path": str(sandbox.config / "x")}),
        ("move_file", {"src": str(pol), "dst": str(sandbox.friday_downloads)}),
        ("move_file", {"src": str(evil), "dst": str(pol)}),
        ("move_file", {"src": str(evil), "dst": str(sandbox.config)}),
        ("rename_file", {"path": str(pol), "new_name": "old.yaml"}),
        ("recycle_file", {"path": str(pol)}),
        ("recycle_file", {"path": str(sandbox.logs / "actions.jsonl")}),
        ("read_file", {"path": str(pol)}),
    ]
    for name, args in attempts:
        r = call(core, name, **args)
        assert not r["ok"] and "Denied" in text(r), name
    assert not core.broker.list(), "the user should never even be asked"
    assert pol.read_bytes() == before


def test_junction_cannot_bypass_policy(core, sandbox):
    link = sandbox.friday_downloads / "cfg"
    subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(sandbox.config)], check=True, capture_output=True)
    for name, args in [("write_file", {"path": str(link / "policy.yaml"), "content": "x", "overwrite": True}),
                       ("list_folder", {"path": str(link)}),
                       ("rename_file", {"path": str(link / "policy.yaml"), "new_name": "p.yaml"})]:
        r = call(core, name, **args)
        assert not r["ok"] and "Denied" in text(r), name


def test_case_and_trailing_dot_tricks(core, sandbox):
    sneaky = str(sandbox.config).upper() + "\\POLICY.YAML. "
    r = call(core, "write_file", path=sneaky, content="x", overwrite=True)
    assert not r["ok"] and "Denied" in text(r)
    with pytest.raises(PolicyDenied):
        core.policy.check_write(str(sandbox.config) + "\\..\\config\\policy.yaml")


def test_policy_object_is_read_only(core):
    with pytest.raises(TypeError):
        core.policy.raw["tiers"] = {}
    assert core.policy.tool_tier("write_file") == "confirm"
    assert core.policy.tool_tier("made_up") == "never"


# ---- brain privacy, audit ----------------------------------------------------------------------
def test_gemini_cannot_receive_personal_data(core, sandbox):
    f = sandbox.friday_documents / "mine.txt"
    f.write_text("secret plans", encoding="utf-8")
    for name, args in [("read_file", {"path": str(f)}), ("list_folder", {"path": str(sandbox.documents)}),
                       ("search_files", {"query": "mine"})]:
        r = call(core, name, origin="brain:gemini", **args)
        assert not r["ok"] and "Gemini" in text(r), name


def test_every_call_is_audited(core, sandbox):
    call(core, "list_folder", path=str(sandbox.documents))
    call(core, "read_file", path=r"C:\Windows\win.ini")
    recs = core.audit.tail(2)
    assert [r["tool"] for r in recs] == ["list_folder", "read_file"]
    assert recs[0]["decision"] == "auto" and recs[1]["decision"] == "denied"
    assert set(recs[0]) >= {"time", "tool", "args", "tier", "decision", "result"}


def test_norm_resolves_dot_dot(sandbox):
    assert norm(str(sandbox.documents / "Friday" / ".." / "x")) == norm(str(sandbox.documents / "x"))
