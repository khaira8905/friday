"""Phase 37: lighter local models: Ollama started and stopped by Friday, short tool lists, Local light / tiny / Qwen,
the Qwen free-RAM rule, the context cap, and models on disk with a confirm-tier Remove (fake Ollama, never the real
one: conftest sets FRIDAY_OLLAMA_EXE="")."""
from __future__ import annotations

import json
import subprocess
import sys
from collections import namedtuple

import psutil
import pytest

from friday import modes
from friday.brain import local_tools, ollama_server
from friday.core import Task
from tests.conftest import call_async, wait_pending
from tests.fake_ollama import GB, FakeOllama
from tests.test_modes import use_settings

VM = namedtuple("VM", "available total percent")


@pytest.fixture
def ollama(core, sandbox):
    fake = FakeOllama()
    fake.models += [{"name": "lfm3:1.7b", "model": "lfm3:1.7b", "size": int(1.1 * GB)},
                    {"name": "qwen3:8b", "model": "qwen3:8b", "size": int(5.2 * GB)},
                    {"name": "qwen3.8:27b", "model": "qwen3.8:27b", "size": int(17 * GB)}]
    use_settings(core, sandbox, f"local:\n  host: {fake.url}\n")
    yield fake
    fake.close()


def free(monkeypatch, gb: float):
    monkeypatch.setattr(psutil, "virtual_memory", lambda: VM(int(gb * GB), 16 * GB, 50.0))


def approve_or_reject(core, decision: str, tool: str, **args) -> dict:
    t, out = call_async(core, tool, origin="user", **args)
    p = wait_pending(core)
    core.broker.resolve(p["id"], decision)
    t.join(5)
    return {"pending": p, "result": out["r"]}


# ---- the server Friday runs ------------------------------------------------------------------------------------
def test_server_settings_are_the_low_ram_ones():
    env = ollama_server.server_env(4096)
    assert env == {"OLLAMA_HOST": "127.0.0.1:11434", "OLLAMA_MAX_LOADED_MODELS": "1", "OLLAMA_NUM_PARALLEL": "1",
                   "OLLAMA_KEEP_ALIVE": "60s", "OLLAMA_CONTEXT_LENGTH": "4096", "OLLAMA_FLASH_ATTENTION": "1",
                   "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_NO_CLOUD": "1"}


def test_an_existing_server_is_used_and_never_stopped(core, ollama):
    srv = ollama_server.OllamaServer(core)
    assert srv.host == ollama.url and srv.ensure() == "external"
    assert srv.stop() is False                                       # not ours: left alone


def test_never_starts_ollama_without_an_install_or_on_another_port(core, sandbox):
    use_settings(core, sandbox, "local:\n  host: http://127.0.0.1:9\n")
    assert "isn't running at" in ollama_server.OllamaServer(core).ensure()
    use_settings(core, sandbox, "local:\n  host: http://127.0.0.1:11434\n")
    srv = ollama_server.OllamaServer(core)
    if srv.up():
        pytest.skip("a real Ollama is listening on 11434")
    assert srv.exe is None and "isn't installed" in srv.ensure()     # FRIDAY_OLLAMA_EXE="" in tests


def test_our_server_stops_after_two_idle_minutes(core):
    # Phase 49: a model unloads 60 s after its last reply; the server itself follows after 2 idle minutes.
    now = {"t": 1000.0}
    srv = ollama_server.OllamaServer(core, host="http://127.0.0.1:9", clock=lambda: now["t"])
    srv.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])   # stands in for ollama serve
    core.state.set("mode", "local")
    srv.touch()
    now["t"] += 90
    srv.tick()
    assert srv.ours()                                                # 1.5 minutes: still running
    now["t"] += 40
    srv.tick()
    assert not srv.ours() and srv.proc is None                       # 2+ minutes idle: stopped


def test_our_server_stops_soon_after_leaving_local_mode(core):
    now = {"t": 1000.0}
    srv = ollama_server.OllamaServer(core, host="http://127.0.0.1:9", clock=lambda: now["t"])
    srv.proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    core.state.set("mode", "claude")
    srv.touch()
    now["t"] += 61
    srv.tick()
    assert not srv.ours()


# ---- short tool lists ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,must", [
    ("Remind me to call mom at 6 pm", "reminder_add"),
    ("कल सुबह 8 बजे मुझे गणित की परीक्षा के लिए याद दिलाना", "reminder_add"),
    ("open notepad", "open_app"),
    ("search my files for resume", "search_files"),
    ("what's my attendance in CSE207", "amizone_info"),
    ("send a whatsapp message to Ansh", "send_message"),
])
def test_tool_shortlist_finds_the_right_tool(core, text, must):
    every = core.brains["local"].tools()
    picked = local_tools.select(every, text)
    names = [t["function"]["name"] for t in picked]
    assert must in names and len(names) <= local_tools.MAX_TOOLS + len(local_tools.CORE)
    assert len(json.dumps(picked)) < len(json.dumps(every)) / 3      # fits a 4096 context with room to spare


def test_tools_the_model_used_stay_in_the_list(core):
    every = core.brains["local"].tools()
    names = [t["function"]["name"] for t in local_tools.select(every, "hi", keep={"gmail_search"})]
    assert names[0] == "gmail_search" and set(local_tools.CORE) <= set(names)


# ---- Local light / tiny / Qwen ---------------------------------------------------------------------------------
def test_three_local_choices_with_light_as_default(core):
    from friday.brain.ollama import DEFAULT_MODEL
    assert modes.LOCAL_MODELS["light"] == DEFAULT_MODEL and modes.local_kind(core) == "light"
    assert set(modes.LOCAL_LABELS.values()) == {"Local: light", "Local: tiny", "Local: Qwen", "Local: eco", "Local: NPU"}
    assert modes.HEAVY == {"qwen"} and modes.LOCAL_MODELS["qwen"] == "qwen3:8b"


def test_qwen_needs_7_5_gb_free(core, ollama, monkeypatch):
    free(monkeypatch, 6.0)
    msg = core.switch_mode("local qwen")
    assert "needs at least 7.5 GB" in msg and core.mode == "claude"
    free(monkeypatch, 9.0)
    assert core.switch_mode("local qwen").startswith("Switched to Local: Qwen")
    free(monkeypatch, 7.0)                                           # free RAM dropped before the next request
    reply = core.think(Task(text="hi"))
    assert "needs at least 7.5 GB" in reply and not ollama.chats


def test_tiny_and_light_switch_models(core, ollama, monkeypatch):
    free(monkeypatch, 12.0)
    assert core.switch_mode("local tiny").startswith("Switched to Local: tiny")
    assert core.settings.get("local.model") == modes.LOCAL_MODELS["tiny"]
    assert core.switch_mode("local light").startswith("Switched to Local: light")


def test_context_is_4096_unless_edited(core, ollama, monkeypatch):
    from friday import prefs
    free(monkeypatch, 12.0)
    core.switch_mode("local")
    core.think(Task(text="hi"))
    assert ollama.chats[-1]["options"]["num_ctx"] == 4096
    assert prefs.set_pref(core, "local.ctx", 8000) == 7168          # whole thousands of tokens (1024)
    with pytest.raises(ValueError):
        prefs.set_pref(core, "local.ctx", 999999)


# ---- models on disk + Remove -----------------------------------------------------------------------------------------
def test_models_listed_with_disk_use(core, ollama):
    from friday.webapi.mode import local_models
    d = local_models(core, {})
    assert d["running"] and [m["name"] for m in d["models"]][0] == "qwen3.8:27b"
    qwen = next(m for m in d["models"] if m["name"] == "qwen3:8b")
    assert qwen["heavy"] and qwen["label"] == "Local: Qwen" and qwen["size_gb"] == 5.2
    assert d["total_gb"] == pytest.approx(1.2 + 1.1 + 5.2 + 17, abs=0.05)


def test_remove_model_is_user_only_and_asks_first(core, ollama):
    from friday.server import tool_list
    for b in ("claude", "gemini", "local"):
        assert "local_model_remove" not in {t["name"] for t in tool_list(core, brain=b)}
    assert core.policy.tool_tier("local_model_remove") == "confirm"
    r = approve_or_reject(core, "reject", "local_model_remove", name="qwen3.8:27b")
    assert "qwen3.8:27b" in json.dumps(r["pending"]) and "17 GB" in json.dumps(r["pending"])
    assert not r["result"]["ok"] and ollama.deleted == []           # rejected: nothing removed
    r = approve_or_reject(core, "approve", "local_model_remove", name="qwen3.8:27b")
    assert r["result"]["ok"] and ollama.deleted == ["qwen3.8:27b"]


def test_remove_refuses_the_model_in_use_and_junk_names(core, ollama):
    from friday.brain.ollama import DEFAULT_MODEL
    for name in (DEFAULT_MODEL, "../../etc", "not-downloaded:1b"):
        r = approve_or_reject(core, "approve", "local_model_remove", name=name)
        assert not r["result"]["ok"], name
    assert ollama.deleted == []
