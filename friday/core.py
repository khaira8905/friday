"""Friday's core: owns the policy, gate, brains and the task queue.

GUI-free, so the daemon, the terminal chat and the tests all use the same object.
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import friday.tools  # noqa: F401  (registers every tool)
from friday import fastpath, language
from friday.audit import Audit
from friday.brain import make_brains
from friday.confirm import Broker
from friday.core_ops import CoreOps
from friday.escalation import Escalations
from friday.gate import Gate
from friday.memory import Memory
from friday.paths import Paths
from friday.policy import Policy
from friday.settings import Settings
from friday.state import State
from friday.undo import UndoJournal
from friday.usage import Usage
from friday.vault import Vault


@dataclass
class Task:
    text: str
    channel: str = "desktop"          # desktop | terminal | phone | schedule | routine
    voice: bool = False
    attachments: list[str] = field(default_factory=list)
    flags: dict = field(default_factory=dict)
    model: str | None = None
    priority: int | None = None      # lower runs first (engine.PRIORITY gives the channel default)
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    tried: list[str] = field(default_factory=list)


class Friday(CoreOps):
    def __init__(self, paths: Paths | None = None, start_worker: bool = True):
        self.paths = paths or Paths()
        self.paths.ensure()
        self.policy = Policy(self.paths.policy_file, self.paths.folders)
        self.state = State(self.paths.data / "state.json")
        self.settings = Settings(self.paths.settings_file, overlay=lambda: self.state.get("prefs") or {})
        self.audit = Audit(self.paths.logs)
        self.broker = Broker()
        self.usage = Usage(self.paths.data / "usage.json")
        self.escalations = Escalations(self.paths.escalations, self.audit)
        self.undo = UndoJournal(self.paths.data / "undo.jsonl")
        self.gate = Gate(self)
        self.cancel_event = threading.Event()
        self.paused = False
        self.current: Task | None = None
        self.port: int | None = None
        self.mcp_token = secrets.token_urlsafe(32)
        self.ui_token = secrets.token_urlsafe(32)
        self.messages: list[dict] = []
        self._msg_id = 0
        self._lock = threading.RLock()
        from friday.bus import Bus
        self.bus = Bus()                       # Phase 31: one event bus behind core.on / core.emit
        from friday import notifier
        notifier.install(self)                 # "alert" events -> Windows notification + Telegram copy
        self.handoff_info: dict | None = None
        self.pending_screens: list[str] = []      # Ctrl+Alt+S captures waiting for the next message
        self.pending_files: list[str] = []        # files dropped on the orb, for the next message
        self.steps: list[dict] = []               # live timeline of the current task (panel)
        self.partial: dict | None = None          # streaming reply text of the current task (panel)
        self.on("partial", lambda task, text: setattr(self, "partial", {"task": task, "text": text}))
        self._handoff_done = threading.Event()
        self.sending: dict[str, tuple] = {}     # Phase 26: auto messages waiting out their Undo window
        from friday import dbcheck, migrate     # Phase 35: check every database, then bring it up to date
        self._startup_notes = dbcheck.check_all(self.paths.data, self.paths.backups)
        migrate.run_all(self.paths.data)
        self.services: dict[str, Any] = {"memory": Memory(self.paths.data / "memory.db"),
                                         "vault": Vault(self.state)}
        from friday.quarantine import Quarantine      # Phase 38: suspicious memory / skill text waits for review
        self.services["quarantine"] = Quarantine(self.paths.data / "quarantine.db", on_add=lambda item: self.notify(
            "Friday: held for review", f"A {item['kind']} was not saved because it looks like an instruction "
            f"({item['reasons'][0]}). Review it in the panel: Memory tab."))
        self.services["memory"].quarantine = self.services["quarantine"]
        self.brains = make_brains(self)
        from friday.engine import Journal, TaskQueue
        self._queue = TaskQueue()
        self.journal = Journal(self.paths.data / "tasks.json")
        self.broker.listeners.append(lambda kind, data: self.emit("pending", kind=kind, data=data))
        self.on("tick", lambda **_: self._daily_routines())
        self.on("tick", lambda **_: self.schedules.tick())
        from friday import jobs
        self.jobs = jobs.install(self)          # Phase 31: persistent jobs (Amizone sync, log rotation, Gmail)
        self.on("tick", lambda **_: self.jobs.run_due())
        self.on("tick", lambda **_: self._phase24_tick())
        for note in self._startup_notes:            # a damaged database was repaired or restored: tell the user
            self.system_note("Friday data check", note, important=True, kind="system")
        if start_worker:
            threading.Thread(target=self._worker, daemon=True, name="friday-worker").start()

    # ---- events ----------------------------------------------------------------------------
    def on(self, event: str, fn: Callable[..., Any]) -> None:
        self.bus.subscribe(event, fn)

    def emit(self, event: str, **data: Any) -> None:
        if event == "partial" and isinstance(data.get("text"), str):
            data["text"] = language.roman(data["text"])     # streaming text follows the same language rule
        self.bus.publish(event, **data)

    def say(self, text: str, channel: str = "desktop", role: str = "friday", voice: bool = False,
            note: dict | None = None) -> dict:
        if voice:
            from friday import quiet
            voice = not quiet.silences_voice(self)          # quiet modes: text only, no speech
        if role == "friday":
            text = language.roman(text)                     # shown, stored and sent text is never Devanagari
        with self._lock:
            self._msg_id += 1
            msg = {"id": self._msg_id, "role": role, "text": text, "channel": channel, "time": time.time()}
            if note:
                msg["voice_note"] = note                    # the panel shows it as a playable bubble
            self.messages = (self.messages + [msg])[-300:]
        self.emit("message", msg=msg, voice=voice)
        return msg

    def notify(self, title: str, text: str, urgent: bool = False, kind: str = "", sender: str = "") -> None:
        """Windows notification. Focus hours mute it unless urgent; a quiet mode (Phase 29) holds it unless its kind or
        sender is on the allow-list (approvals and handoffs by default; Sleep only alarms and danger alerts)."""
        from friday import quiet
        from friday.tools.extras import focus_active
        low = text.lower()
        kind = kind or ("approval" if "approval" in low else "handoff" if "your turn" in low else "")
        if focus_active(self) and not quiet.current(self) and not urgent and kind not in ("approval", "handoff"):
            return
        held = not quiet.allows(self, kind, sender, urgent)
        self.remember_notification(title, text, kind, held)        # Phase 30: notification centre
        if held:
            quiet.hold(self, title, text, kind)
            return
        self.emit("notify", title=title, text=text)

    # ---- brain selection and usage -----------------------------------------------------------
    @property
    def mode(self) -> str:
        from friday import modes
        return modes.current(self)

    @property
    def brain_name(self) -> str:
        from friday import modes
        return modes.brain_for(self)

    def switch_mode(self, name: str) -> str:
        """Only ever called from a user command (tray, panel, phone, or the user's own words)."""
        from friday import modes
        return modes.switch(self, name)

    switch_brain = switch_mode   # older callers ("switch to Gemini", Telegram /brain)

    # ---- tasks ------------------------------------------------------------------------------
    def submit(self, text: str, channel: str = "desktop", voice: bool = False,
               attachments: list[str] | None = None, flags: dict | None = None) -> Task:
        if getattr(self, "shutting_down", False):            # Phase 35: graceful shutdown takes no new work
            self.say("Friday is shutting down; ask again after it restarts.", channel)
            return Task(text=text, channel=channel)
        attachments = list(attachments or [])
        if channel in ("desktop", "terminal") and self.pending_screens:
            attachments += self.pending_screens
            self.pending_screens = []
        from friday.screen import valid_name
        attachments = [a for a in dict.fromkeys(attachments) if valid_name(a)]
        flags = dict(flags or {})
        m = re.search(r"\b(?:in|on|using|with|use)\s+(brave|chrome)\b|\b(brave|chrome)\s+(?:mein|me|pe|par)\b",
                      text, re.I)
        if m and "browser" not in flags:   # "do this in Brave" picks the browser for this task only
            flags["browser"] = (m.group(1) or m.group(2)).lower()
        if channel in ("desktop", "terminal") and self.pending_files:   # files dropped on the orb
            flags.setdefault("files", list(self.pending_files))
            self.pending_files = []
        if "<untrusted_data" in text:          # e.g. a forwarded message: not the user's own words (Phase 26)
            flags.setdefault("tainted", "a forwarded message")
        task = Task(text=text, channel=channel, voice=voice, attachments=attachments, flags=flags)
        if not flags.get("tainted") and channel in ("desktop", "terminal", "phone"):
            self.remember_command(text)                             # Phase 30: command history
        self.say(text, channel, role="user")
        c = fastpath.control(text)
        # Control commands act immediately, even while another task is running.
        if c and c[0] in ("kill", "pause", "resume", "continue") and (c[0] != "continue" or self.handoff_info):
            self.say(self.control(c[0], c[1]), channel)
            return task
        self.journal.mark(task, "queued")
        self._queue.put(task)
        return task

    def _worker(self) -> None:
        while True:
            task = self._queue.get()
            self.journal.mark(task, "running")
            self.cancel_event.clear()
            self.current = task
            self.steps, self.partial = [], None
            self.emit("state")
            try:
                reply = self.handle(task)
            except Exception as e:  # noqa: BLE001 — the user gets a plain sentence; the raw error goes to the audit log
                from friday import errors
                self.audit.log("task_crash", {"text": task.text[:200]}, "-", "error", f"{type(e).__name__}: {e}"[:500],
                               origin="system", channel=task.channel)
                reply = errors.explain(e, "doing that")
            finally:
                self.current = None
                self.partial = None
                self.emit("state")
            self.journal.mark(task, "done")
            failed = bool(reply) and reply.startswith(("I couldn't", "Something went wrong", "The voice note was not sent"))
            if failed:
                self.emit("task_error")   # the orb flashes red
            if reply and task.channel in ("schedule", "routine"):     # round 7: not in the chat thread
                self.system_note(f"Scheduled: {task.flags.get('schedule') or task.flags.get('routine') or 'task'}",
                                 reply, important=failed,
                                 kind="schedule")
            elif reply:
                from friday import learn                       # Phase 43: skill offer, proposed memories/skills
                reply = learn.after_task(self, task, reply, self.steps)
                self.say(reply, task.channel, voice=task.voice, note=task.flags.get("voice_note"))

    def cancel_task(self, task_id: str) -> str:
        """Cancel one task: a queued one is dropped; the running one is stopped (like the kill switch, for it only)."""
        if self.current is not None and self.current.id == task_id:
            self.cancel_event.set()
            for b in self.brains.values():
                b.cancel()
            return "Stopping the current task."
        if any(t.id == task_id for t in self._queue.snapshot()):
            self._queue.cancelled.add(task_id)
            self.journal.mark(Task(text="", id=task_id), "done")
            return "Removed it from the queue."
        return "No such task."

    def recover_tasks(self) -> None:
        """After a restart: tasks that were running are marked failed (and the user is told), queued ones resume."""
        failed, resume = self.journal.recover()
        for f in failed:
            msg = f"Friday restarted while working on \"{f['text'][:80]}\"; that task was stopped. Ask again if needed."
            self.audit.log("task_failed_restart", {"id": f["id"]}, "-", "error", "daemon restarted mid-task",
                           origin="system", channel=f.get("channel", ""))
            self.system_note("Friday restarted", msg, important=True)
        for r in resume:
            t = Task(text=r["text"], channel=r.get("channel") or "desktop", flags=r.get("flags") or {}, id=r["id"])
            self.journal.mark(t, "queued")
            self._queue.put(t)

    def add_step(self, tool: str, decision: str, result: str) -> None:
        """Live task timeline for the panel: one line per tool call of the current task."""
        if self.current is None:
            return
        self.steps = (self.steps + [{"tool": tool, "decision": decision, "result": result[:160],
                                      "time": time.time()}])[-40:]
        self.emit("step")

    def handle(self, task: Task) -> str:
        text = task.text.strip()
        if task.flags.get("replay"):
            from friday.routines import get, replay
            r = get(self, task.flags["replay"])
            return replay(self, r, r.values({})[0])
        c = fastpath.control(text)
        if c and (c[0] != "continue" or self.handoff_info):
            return self.control(c[0], c[1], text)
        if self.paused:
            return "I'm paused. Say 'resume' or use the tray menu to continue."
        intent = fastpath.match(text, self)
        if intent:
            res = self.gate.call(intent.tool, intent.args, origin="user", channel=task.channel)
            from friday.errors import clean_reply
            return clean_reply(language.roman(intent.reply(res, fastpath.is_hinglish(text) or language.wants_hinglish(text))))
        from friday.errors import clean_reply
        return clean_reply(language.roman(self.think(task)))

    def think(self, task: Task) -> str:
        brain = self.brains[self.brain_name]
        mode = self.mode
        # Friday may suggest another mode, never switch on its own.
        other = {"claude": "gemini" if "gemini" in self.brains else "", "gemini": "claude", "local": "claude",
                 "offline": ""}.get(mode, "")
        res = None
        from friday import breaker
        circuit = breaker.get(self, "ollama" if brain.name == "local" else brain.name)   # Phase 31
        if not circuit.allow():
            return circuit.message() + (f" Say 'switch to {other.title()}' to carry on now." if other else "")
        for _ in range(2):
            res = brain.run(task)
            if self.cancel_event.is_set():
                return "Stopped."
            if not res.limit_hit:
                circuit.record(res.ok or bool(res.refused), res.error or "")
            if res.ok:
                text = res.text or "Done."
                if res.refused and other:
                    text += (f"\n\n({brain.name.title()} declined this one. If you want, say "
                             f"'switch to {other.title()}' and ask again.)")
                return text
            task.tried.append(f"{brain.name} error: {res.error[:300]}")
            if res.limit_hit:
                what = "Claude's allowance" if brain.name == "claude" else "Gemini's free-tier limit"
                offer = (f"Say 'switch to {other.title()}' if you want to continue on {other.title()}, or try"
                         if other else "Try")
                return f"{what} looks used up for now. {offer} again later."
        self.escalations.write(task.text, "Friday failed this task twice", task.tried, task.channel, key=task.id)
        from friday import errors
        msg = f"I couldn't do that (tried twice). {errors.brain_error(res.error)} I wrote an escalation note for the guardian."
        if mode == "local":
            msg += "\n\nThe local model may be too small for this one. If you want, say 'switch to Claude' and ask again."
        return msg
