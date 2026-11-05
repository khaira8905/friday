"""2026-11-01: Friday's own files live in FridayData, outside OneDrive; the doctor warns if a write zone syncs."""
from __future__ import annotations

from pathlib import Path

from friday import onedrive
from friday.paths import Paths


def test_roots_from_known_folder_and_client_env(tmp_path):
    personal, work = tmp_path / "OneDrive", tmp_path / "OneDrive - Uni"
    got = onedrive.roots(env={"OneDrive": str(personal), "OneDriveCommercial": str(work), "OneDriveConsumer": ""},
                         known=lambda: personal)
    assert [p.name for p in got] == ["OneDrive", "OneDrive - Uni"]           # de-duplicated, empty vars ignored
    assert onedrive.roots(env={}, known=lambda: None) == []


def test_root_of_matches_whole_path_components(tmp_path):
    root = tmp_path / "OneDrive"
    assert onedrive.root_of(root / "Documents" / "Friday", [root]) == root
    assert onedrive.root_of(root, [root]) == root
    assert onedrive.root_of(tmp_path / "OneDriveTemp" / "x", [root]) is None   # a prefix isn't a parent
    assert onedrive.root_of(tmp_path / "FridayData", [root]) is None


def test_check_warns_for_a_write_zone_in_onedrive(tmp_path):
    root = tmp_path / "OneDrive"
    folders = {"Documents": root / "Documents", "Downloads": tmp_path / "Downloads"}
    status, text = onedrive.check([str(tmp_path / "Downloads" / "Friday"), str(root / "Documents" / "Friday")],
                                  folders, [root])
    assert status == "WARN" and str(root / "Documents" / "Friday") in text and "Downloads" not in text
    status, text = onedrive.check([str(tmp_path / "Downloads" / "Friday"), str(tmp_path / "FridayData")],
                                  folders, [root])
    assert status == "PASS" and "Documents redirected to OneDrive" in text
    assert onedrive.check([str(tmp_path / "FridayData")], folders, [])[0] == "PASS"


def test_fridaydata_defaults_to_home_and_is_a_write_zone(core, sandbox):
    assert sandbox.fridaydata == Path(sandbox.folders["Home"]) / "FridayData"
    assert sandbox.backups.parent == sandbox.fridaydata and sandbox.screenshots.parent == sandbox.fridaydata
    assert sandbox.fridaydata.is_dir()
    assert core.policy.check_write(sandbox.fridaydata / "x.txt")
    assert core.policy.prompt_ok(sandbox.fridaydata / "x.txt")
    assert not core.policy.prompt_ok(sandbox.documents / "Friday" / "x.txt")


def test_doctor_has_a_onedrive_line(core, monkeypatch):
    from friday import doctor
    monkeypatch.setattr(core.brains["local"], "status", lambda: (False, "Ollama not running"))
    monkeypatch.setattr(onedrive, "roots", lambda: [Path(core.paths.documents)])     # Documents redirected
    status = {n: (s, d) for s, n, d in doctor.run(core)}
    assert status["onedrive"][0] == "PASS" and "Documents redirected" in status["onedrive"][1]
    monkeypatch.setattr(onedrive, "roots", lambda: [Path(core.paths.folders["Home"])])  # whole profile synced
    status = {n: (s, d) for s, n, d in doctor.run(core)}
    assert status["onedrive"][0] == "WARN" and "FridayData" in status["onedrive"][1]
