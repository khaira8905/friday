"""Gemini brain: switching, function calling through the gate, privacy rules, limits and refusals.
No network: GeminiBrain._post is replaced by a fake that records each request."""
from __future__ import annotations

import json

import pytest

from friday.brain import gemini as gem
from friday.core import Task

KEY = "AIza" + "x" * 35


class FakeAPI:
    def __init__(self, replies):
        self.replies = list(replies)
        self.bodies: list[dict] = []
        self.keys: list[str] = []

    def __call__(self, model, body, key):
        self.bodies.append(json.loads(json.dumps(body)))
        self.keys.append(key)
        r = self.replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def say(text):
    return {"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}, "finishReason": "STOP"}]}


def calls(*fcs):
    return {"candidates": [{"content": {"role": "model", "parts": [{"functionCall": f} for f in fcs]},
                            "finishReason": "STOP"}]}


@pytest.fixture
def g(core, monkeypatch):
    core.services["vault"].set("gemini_key", KEY)
    brain = core.brains["gemini"]

    def use(replies):
        api = FakeAPI(replies)
        monkeypatch.setattr(brain, "_post", api)
        return api
    brain.use = use
    return brain


def test_switch_needs_key_and_only_user_switches(core):
    assert "API key" in core.switch_brain("gemini")
    assert core.brain_name == "claude"
    core.services["vault"].set("gemini_key", KEY)
    assert "Gemini" in core.switch_brain("gemini")
    assert core.brain_name == "gemini"
    # There is no tool a brain could call to switch.
    assert not any("brain" in t["name"] for t in core.brains["gemini"].tools())


def test_function_call_goes_through_gate_and_key_stays_in_header(core, g):
    api = g.use([calls({"name": "time_now", "args": {}, "id": "c1"}), say("It's late.")])
    res = g.run(Task(text="what time is it in words"))
    assert res.ok and res.text == "It's late."
    turn = api.bodies[1]["contents"][-1]["parts"][0]["functionResponse"]
    assert turn["name"] == "time_now" and turn["id"] == "c1" and "result" in turn["response"]
    assert api.keys == [KEY, KEY]
    assert KEY not in json.dumps(api.bodies)
    log = (core.paths.logs / "actions.jsonl").read_text(encoding="utf-8")
    assert '"brain:gemini"' in log and KEY not in log
    assert core.usage.today()["gemini"] == 2


def test_blocked_tools_not_offered_and_refused(core, g, sandbox):
    (sandbox.folders["Documents"] / "diary.txt").write_text("very private", encoding="utf-8")
    api = g.use([calls({"name": "read_file", "args": {"path": str(sandbox.folders["Documents"] / "diary.txt")}}),
                 say("I can't read files on Gemini.")])
    g.run(Task(text="read my diary"))
    offered = {d["name"] for d in api.bodies[0]["tools"][0]["functionDeclarations"]}
    for blocked in core.policy.section("gemini")["blocked_tools"]:
        assert blocked not in offered
    assert "browser_open" in offered
    resp = api.bodies[1]["contents"][-1]["parts"][0]["functionResponse"]["response"]
    assert "error" in resp and "Gemini" in resp["error"]
    assert "very private" not in json.dumps(api.bodies)


def test_no_memories_in_gemini_prompt(core, g):
    core.services["memory"].add("My bank is Example Bank, branch 42")
    assert core.recall_for("which bank branch should I visit")   # Claude would get this note
    api = g.use([say("ok")])
    g.run(Task(text="which bank branch should I visit"))
    assert "Example Bank" not in json.dumps(api.bodies)


def test_rate_limit_offers_switch_back(core, g):
    g.use([gem.GeminiHTTPError(429, "Resource has been exhausted (e.g. check quota).")])
    core.services["vault"].set("gemini_key", KEY)
    core.switch_brain("gemini")
    reply = core.think(Task(text="plan my week"))
    assert "Gemini's free-tier limit" in reply and "switch to Claude" in reply


def test_refusal_offers_claude(core, g):
    g.use([{"promptFeedback": {"blockReason": "SAFETY"}}])
    core.switch_brain("gemini")
    reply = core.think(Task(text="something"))
    assert "declined" in reply and "switch to Claude" in reply


def test_legacy_schema_fallback_decodes_json_maps(core, g):
    api = g.use([gem.GeminiHTTPError(400, "Invalid JSON payload received. Unknown name \"parametersJsonSchema\""),
                 calls({"name": "list_routines", "args": {}}), say("done")])
    g.run(Task(text="list routines"))
    assert g.legacy_schema
    decl = {d["name"]: d for d in api.bodies[1]["tools"][0]["functionDeclarations"]}
    assert decl["browser_fill_form"]["parameters"]["properties"]["fields"]["type"] == "STRING"
    assert g._args("browser_fill_form", {"fields": '{"3": "hi"}'}) == {"fields": {"3": "hi"}}


def test_kill_switch_abandons_request(core, g, monkeypatch):
    import threading
    started = threading.Event()

    def slow(model, body, key):
        started.set()
        threading.Event().wait(5)
        return say("too late")
    monkeypatch.setattr(g, "_post", slow)
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("r", g.run(Task(text="slow"))))
    t.start()
    started.wait(2)
    core.kill()
    t.join(2)
    assert not t.is_alive() and out["r"].error == "cancelled"


def test_history_kept_per_channel_without_images(core, g):
    g.use([say("first"), say("second")])
    g.run(Task(text="hello", channel="desktop"))
    api = g.use([say("again")])
    g.run(Task(text="and again", channel="desktop"))
    assert len(api.bodies[0]["contents"]) == 3
    # another channel starts fresh
    api2 = g.use([say("x")])
    g.run(Task(text="hi", channel="phone"))
    assert len(api2.bodies[0]["contents"]) == 1
