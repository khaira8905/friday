"""Undo for moves, renames and Recycle Bin actions; file name case is preserved."""
from __future__ import annotations

import os

from friday import winshell
from tests.conftest import call, call_async, text, wait_pending


def approve(core, tool, **args):
    t, out = call_async(core, tool, **args)
    p = wait_pending(core)
    core.broker.resolve(p["id"], "approve")
    t.join(5)
    return out["r"]


def test_move_keeps_case_and_undo_restores(core, sandbox):
    src = sandbox.folders["Downloads"] / "Report Q3.PDF"
    src.write_text("x", encoding="utf-8")
    r = approve(core, "move_file", src=str(src), dst=str(sandbox.friday_documents))
    assert r["ok"], text(r)
    moved = sandbox.friday_documents / "Report Q3.PDF"
    assert [p.name for p in sandbox.friday_documents.iterdir()] == ["Report Q3.PDF"] and not src.exists()
    r = approve(core, "undo", count=1)
    assert r["ok"] and "Undid" in text(r)
    assert [p.name for p in sandbox.folders["Downloads"].iterdir() if p.is_file()] == ["Report Q3.PDF"]
    assert not moved.exists()


def test_rename_then_undo_last_two(core, sandbox):
    f = sandbox.friday_documents / "Draft.txt"
    f.write_text("x", encoding="utf-8")
    assert approve(core, "rename_file", path=str(f), new_name="Final.txt")["ok"]
    assert approve(core, "rename_file", path=str(sandbox.friday_documents / "Final.txt"), new_name="Final v2.txt")["ok"]
    assert [p.name for p in sandbox.friday_documents.iterdir()] == ["Final v2.txt"]
    r = approve(core, "undo", count=2)
    assert text(r).count("Undid") == 2
    assert [p.name for p in sandbox.friday_documents.iterdir()] == ["Draft.txt"]


def test_recycle_and_undo_use_the_recycle_bin(core, sandbox, monkeypatch):
    calls = []
    monkeypatch.setattr(winshell, "recycle", lambda p: (calls.append(("recycle", p)), os.remove(p)))
    monkeypatch.setattr(winshell, "restore_from_recycle_bin",
                        lambda p: (calls.append(("restore", p)), open(p, "w").close()))
    f = sandbox.folders["Desktop"] / "Old Notes.txt"
    f.write_text("x", encoding="utf-8")
    assert approve(core, "recycle_file", path=str(f))["ok"] and not f.exists()
    assert approve(core, "undo")["ok"] and f.exists()
    assert calls[1] == ("restore", str(f))


def test_undo_with_nothing_to_undo(core):
    r = call(core, "undo")
    assert not r["ok"] and "nothing to undo" in text(r)
