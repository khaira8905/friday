"""Phase 15: brain modes (Claude, Gemini, Local, Offline) against a fake Ollama server."""
from __future__ import annotations

import time
from collections import namedtuple

import psutil
import pytest

from friday import fastpath
from friday.core import Task
from friday.settings import Settings
from tests.conftest import call, text
from friday.brain.ollama import DEFAULT_MODEL
from tests.fake_ollama import GB, FakeOllama


def use_settings(core, sandbox, extra: str) -> None:
    with open(sandbox.settings_file, "a", encoding="utf-8") as f:
        f.write("\n" + extra + "\n")
    core.settings = Settings(sandbox.settings_file, overlay=lambda: core.state.get("prefs") or {})


@pytest.fixture
def ollama(core, sandbox):
    fake = FakeOllama()
    use_settings(core, sandbox, f"local:\n  host: {fake.url}\n")
    yield fake
    fake.close()


@pytest.fixture
def plenty_of_ram(monkeypatch):
    VM = namedtuple("VM", "available total percent")
    monkeypatch.setattr(psutil, "virtual_memory", lambda: VM(12 * GB, 16 * GB, 25.0))


# ---- switching ---------------------------------------------------------------------------------------
def test_local_mode_refused_without_ollama(core, sandbox):
    use_settings(core, sandbox, "local:\n  host: http://127.0.0.1:9\n")      # nothing listens there
    msg = core.switch_mode("local")
    assert core.mode == "claude" and "isn't ready" in msg and "Ollama" in msg


def test_switch_modes_and_badges(core, ollama):
    from friday.modes import BADGE
    assert core.switch_mode("local").startswith("Switched to Local") and core.brain_name == "local"
    assert core.switch_mode("offline").startswith("Switched to Offline") and core.brain_name == "local"
    assert core.switch_mode("online") == "Switched to Online: Claude." and core.brain_name == "claude"
    assert BADGE["local"] == "L" and BADGE["offline"] == "O"
    assert "don't know a mode" in core.switch_mode("turbo")


def test_offline_allowed_without_model_but_says_so(core, sandbox):
    use_settings(core, sandbox, "local:\n  host: http://127.0.0.1:9\n")
    msg = core.switch_mode("offline")
    assert core.mode == "offline" and "Only quick local commands" in msg


@pytest.mark.parametrize("said,mode", [("switch to local", "local"), ("go offline", "offline"),
                                       ("offline mode", "offline"), ("/mode gemini", "gemini"),
                                       ("local mode", "local"), ("go online", "online"),
                                       ("local pe switch karo", "local")])
def test_mode_phrases(said, mode):
    assert fastpath.control(said) == ("brain", mode)


def test_no_tool_can_switch_modes(core):
    from friday.server import tool_list
    for b in ("claude", "gemini", "local"):
        assert not any("mode" in t["name"] or "brain" in t["name"] for t in tool_list(core, brain=b))


# ---- the local brain -----------------------------------------------------------------------------------
def test_local_brain_uses_tools_through_the_gate_with_full_access(core, ollama, plenty_of_ram):
    core.services["memory"].add("My thesis is about graph neural networks")
    core.switch_mode("local")
    ollama.replies = [{"tool_calls": [{"function": {"name": "time_now", "arguments": {}}}]},
                      {"content": "It is Sunday."}]
    parts = []
    core.on("partial", lambda task, text: parts.append(text))
    reply = core.think(Task(text="what day is it and what's my thesis about graph neural networks"))
    assert reply == "It is Sunday."
    first = ollama.chats[0]
    assert first["keep_alive"] == "60s" and first["stream"] is True      # Phase 49: 60 s (was 2 min)
    assert first["options"]["num_thread"] in (2, 4, 8)                  # Phase 48: thread cap by profile
    assert "graph neural networks" in first["messages"][-1]["content"]          # memories: full access
    names = {t["function"]["name"] for t in first["tools"]}
    every = {t["name"] for t in __import__("friday.server", fromlist=["x"]).tool_list(core, brain="local")}
    # Phase 37: a short list that fits the 4096 context (from the same tools as Claude), core tools included
    assert names <= every and "time_now" in names and len(names) <= 15 < len(every)
    assert ollama.chats[1]["messages"][-1]["role"] == "tool"
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert '"origin": "brain:local"' in log and parts and parts[-1] == "It is Sunday."


def test_context_capped_to_budget(core, ollama, plenty_of_ram):
    from friday import prefs
    core.switch_mode("local")
    core.think(Task(text="hi"))
    assert ollama.chats[0]["options"]["num_ctx"] == 4096                # Phase 37: 4096 by default
    prefs.set_pref(core, "local.ctx", 32768)                             # editable; then the budget caps it
    core.brains["local"].histories.clear()
    core.think(Task(text="hi there"))
    # 4 GB budget - 1.2 GB weights - 0.5 GB overhead = 2.3 GB at 0.1 GB per 1k tokens -> 23k
    assert ollama.chats[-1]["options"]["num_ctx"] == 23 * 1024
    prefs.set_pref(core, "local.ram_budget_gb", 2)
    core.brains["local"].histories.clear()
    core.think(Task(text="hi again"))
    assert ollama.chats[-1]["options"]["num_ctx"] == 3 * 1024


def test_refuses_to_load_when_free_ram_is_short(core, ollama, monkeypatch):
    VM = namedtuple("VM", "available total percent")
    monkeypatch.setattr(psutil, "virtual_memory", lambda: VM(int(5.0 * GB), 16 * GB, 70.0))
    core.switch_mode("local")
    reply = core.think(Task(text="hello"))
    assert "Not enough free RAM" in reply and "5.0 GB free" in reply and "5.5 GB" in reply
    assert ollama.chats == [] and not list(core.paths.escalations.glob("*.md"))


def test_already_loaded_model_skips_the_ram_check(core, ollama, monkeypatch):
    ollama.loaded = [DEFAULT_MODEL]
    VM = namedtuple("VM", "available total percent")
    monkeypatch.setattr(psutil, "virtual_memory", lambda: VM(int(1 * GB), 16 * GB, 95.0))
    core.switch_mode("local")
    assert core.think(Task(text="hello")) == "ok"


def test_model_bigger_than_budget_is_refused(core, ollama, plenty_of_ram):
    ollama.models[0]["size"] = int(6 * GB)
    core.switch_mode("local")
    assert "bigger than your RAM budget" in core.think(Task(text="hello")) and ollama.chats == []


def test_local_host_must_be_this_laptop(core, sandbox):
    use_settings(core, sandbox, "local:\n  host: http://192.168.1.50:11434\n")
    ok, why = core.brains["local"].status()
    assert not ok and "on this laptop" in why


def test_failing_twice_offers_claude_but_never_switches(core, ollama, plenty_of_ram):
    core.switch_mode("local")
    ollama.replies = [{"error": "model crashed"}, {"error": "model crashed"}]
    reply = core.think(Task(text="plan my semester"))
    assert "switch to Claude" in reply and core.mode == "local"


# ---- offline: no network anywhere ------------------------------------------------------------------------
def test_offline_blocks_every_network_tool_without_escalation(core, sandbox):
    core.state.set("mode", "offline")
    for tool, args in [("browser_open", {"url": "https://example.org"}), ("research_search", {"query": "x"}),
                       ("open_url", {"url": "https://example.org"}),
                       ("research_download", {"ref": "1706.03762"}), ("browser_read", {})]:
        for origin in ("brain:local", "user", "phone"):
            r = call(core, tool, origin=origin, **args)
            assert not r["ok"] and "Offline mode" in text(r), (tool, origin)
    # Phase 31: a message isn't sent while offline either; it waits in the offline queue for the usual checks later
    r = call(core, "send_whatsapp", origin="user", contact="A", text="hi")
    assert "queued" in text(r) and [i["payload"]["name"] for i in core.state.get("offline_queue")] == ["send_whatsapp"]
    assert call(core, "time_now", origin="brain:local")["ok"]
    assert call(core, "list_folder", origin="brain:local", path=str(sandbox.folders["Downloads"]))["ok"]
    assert not list(core.paths.escalations.glob("*.md"))


def test_offline_pauses_the_telegram_remote(core, sandbox):
    from friday.telegram import pin as pinmod
    from friday.telegram.api import TelegramAPI
    from friday.telegram.bot import PhoneRemote
    from friday.telegram.setup import set_allowed_id
    from tests.fake_telegram import TOKEN, FakeTelegram
    set_allowed_id(sandbox.policy_file, 42)
    core.policy.reload()
    pinmod.PinGuard(core).set_pin("1357")
    fake = FakeTelegram()
    try:
        remote = PhoneRemote(core, TelegramAPI(TOKEN, base=fake.base))
        core.state.set("mode", "offline")
        remote.start()
        time.sleep(0.5)
        assert not fake.calls                         # not a single request while offline
        remote.stop()
    finally:
        fake.close()


def test_gemini_still_gets_no_memories(core):
    from friday.brain.base import build_prompt
    core.services["memory"].add("My bank PIN hint is the dog's birthday")
    assert "birthday" not in build_prompt(core, Task(text="bank pin hint dog"), "gemini")
    assert "birthday" in build_prompt(core, Task(text="bank pin hint dog"), "local")


# ---- panel endpoints -------------------------------------------------------------------------------------
def test_prefs_allowlist_and_validation(core):
    from friday import prefs
    assert prefs.set_pref(core, "local.ram_budget_gb", "6") == 6.0
    assert core.brains["local"].budget_gb == 6.0
    for key, value in (("local.ram_budget_gb", 50), ("brain.default", "gemini"), ("ui.accent", "red"),
                       ("local.model", "../../evil")):
        with pytest.raises(ValueError):
            prefs.set_pref(core, key, value)


def test_resources_and_mode_api(core, ollama):
    from friday.webapi import GET, POST, load_all
    load_all()
    r = GET["/api/resources"](core, {})
    assert {"friday", "local_model_mb", "free_gb", "budget_gb", "model"} <= set(r) and r["friday"]["ram_mb"] > 0
    out = POST["/api/mode"](core, {"mode": "local"})
    assert out["ok"] and out["mode"] == "local"


# ---- Local: strong (qwen3:8b) and real loaded sizes --------------------------------------------------
def test_local_qwen_picks_the_bigger_model(core, ollama, plenty_of_ram):
    from friday.brain.ollama import DEFAULT_MODEL
    ollama.models.append({"name": "qwen3:8b", "model": "qwen3:8b", "size": int(4.9 * GB)})
    msg = core.switch_mode("local qwen")
    assert msg.startswith("Switched to Local: Qwen") and core.settings.get("local.model") == "qwen3:8b"
    from friday.server import api_state
    assert api_state(core)["mode_label"] == "Local: Qwen"
    assert core.switch_mode("local strong").startswith("Switched to Local: Qwen")     # the old name still works
    assert core.switch_mode("local light").startswith("Switched to Local: light")
    assert core.settings.get("local.model") == DEFAULT_MODEL


def test_guard_uses_the_real_loaded_size(core, ollama, plenty_of_ram):
    core.switch_mode("local")
    core.think(Task(text="hi"))                          # loads; fake /api/ps reports no size -> file size kept
    core.state.set("local_loaded_sizes", {DEFAULT_MODEL: int(4.5 * GB)})   # what Ollama really used last time
    ollama.loaded = []
    reply = core.think(Task(text="hi again"))
    assert "4.5 GB" in reply and "bigger than your RAM budget" in reply


def test_budget_slider_tops_out_at_8(core):
    from friday import prefs
    assert prefs.set_pref(core, "local.ram_budget_gb", 8) == 8.0
    with pytest.raises(ValueError):
        prefs.set_pref(core, "local.ram_budget_gb", 8.5)
