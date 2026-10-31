"""Friday's core: owns the policy, gate, brains and the task queue.

GUI-free, so the daemon, the terminal chat and the tests all use the same object.
"""
from __future__ import annotations

import queue
import re
import secrets
import shlex
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

import friday.tools  # noqa: F401  (registers every tool)
from friday import fastpath
from friday.audit import Audit
from friday.brain import make_brains
from friday.confirm import Broker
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


class Friday:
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
        self._listeners: dict[str, list[Callable[..., Any]]] = {}
        self.handoff_info: dict | None = None
        self.pending_screens: list[str] = []      # Ctrl+Alt+S captures waiting for the next message
        self.pending_files: list[str] = []        # files dropped on the orb, for the next message
        self.steps: list[dict] = []               # live timeline of the current task (panel)
        self.partial: dict | None = None          # streaming reply text of the current task (panel)
        self.on("partial", lambda task, text: setattr(self, "partial", {"task": task, "text": text}))
        self._handoff_done = threading.Event()
        self.services: dict[str, Any] = {"memory": Memory(self.paths.data / "memory.db"),
                                         "vault": Vault(self.state)}
        self.brains = make_brains(self)
        from friday.engine import Journal, TaskQueue
        self._queue = TaskQueue()
        self.journal = Journal(self.paths.data / "tasks.json")
        self.broker.listeners.append(lambda kind, data: self.emit("pending", kind=kind, data=data))
        self.on("tick", lambda **_: self._daily_routines())
        self.on("tick", lambda **_: self.schedules.tick())
        self.on("tick", lambda **_: self._gmail_reminders())
        self.on("tick", lambda **_: self._phase24_tick())
        if start_worker:
            threading.Thread(target=self._worker, daemon=True, name="friday-worker").start()

    # ---- events ----------------------------------------------------------------------------
    def on(self, event: str, fn: Callable[..., Any]) -> None:
        self._listeners.setdefault(event, []).append(fn)

    def emit(self, event: str, **data: Any) -> None:
        for fn in list(self._listeners.get(event, [])):
            try:
                fn(**data)
            except Exception:  # noqa: BLE001 — a broken listener must not break Friday
                pass

    def say(self, text: str, channel: str = "desktop", role: str = "friday", voice: bool = False) -> dict:
        with self._lock:
            self._msg_id += 1
            msg = {"id": self._msg_id, "role": role, "text": text, "channel": channel, "time": time.time()}
            self.messages = (self.messages + [msg])[-300:]
        self.emit("message", msg=msg, voice=voice)
        return msg

    def notify(self, title: str, text: str, urgent: bool = False) -> None:
        """Windows notification. Muted in focus mode unless urgent (approvals and handoffs still get through)."""
        from friday.tools.extras import focus_active
        if focus_active(self) and not urgent and "approval" not in text.lower() and "your turn" not in text.lower():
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

    def count_usage(self, model: str) -> None:
        n = self.usage.add(model)
        warn = self.settings.get(f"brain.usage_warn.{model}")
        if warn and n == int(warn):
            msg = f"Heads up: {n} {model} calls today. That's a heavy day for your plan's allowance."
            if model != "gemini" and "gemini" in self.brains:
                msg += " If you want, say 'switch to Gemini' to save Claude credit."
            self.say(msg)
            self.notify("Friday usage", msg)
        self.emit("state")

    def recall_for(self, text: str) -> list[str]:
        mem = self.services.get("memory")
        return mem.relevant(text) if mem else []

    # ---- tasks ------------------------------------------------------------------------------
    def submit(self, text: str, channel: str = "desktop", voice: bool = False,
               attachments: list[str] | None = None, flags: dict | None = None) -> Task:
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
        task = Task(text=text, channel=channel, voice=voice, attachments=attachments, flags=flags)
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
            except Exception as e:  # noqa: BLE001
                reply = f"Something went wrong: {type(e).__name__}: {e}"
            finally:
                self.current = None
                self.partial = None
                self.emit("state")
            self.journal.mark(task, "done")
            if reply and reply.startswith(("I couldn't", "Something went wrong")):
                self.emit("task_error")   # the orb flashes red
            if reply:
                self.say(reply, task.channel, voice=task.voice)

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
            self.say(msg, f.get("channel") or "desktop")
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
            return intent.reply(res, fastpath.is_hinglish(text))
        return self.think(task)

    def think(self, task: Task) -> str:
        brain = self.brains[self.brain_name]
        mode = self.mode
        # Friday may suggest another mode, never switch on its own.
        other = {"claude": "gemini" if "gemini" in self.brains else "", "gemini": "claude", "local": "claude",
                 "offline": ""}.get(mode, "")
        res = None
        for _ in range(2):
            res = brain.run(task)
            if self.cancel_event.is_set():
                return "Stopped."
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
        msg = f"I couldn't do that (tried twice). I wrote an escalation note for the guardian. Last error: {res.error[:300]}"
        if mode == "local":
            msg += "\n\nThe local model may be too small for this one. If you want, say 'switch to Claude' and ask again."
        return msg

    # ---- control ----------------------------------------------------------------------------
    def control(self, cmd: str, arg: str = "", text: str = "") -> str:
        if cmd == "record":
            m = re.search(r"\b(?:at|on|from)\s+(https?://\S+)", text)
            return self.recorder.start(arg, m.group(1) if m else "")
        if cmd == "stop_recording":
            return self.recorder.stop()
        if cmd == "routine":
            return self.run_routine_command(arg, text)
        if cmd in ("brain", "mode"):
            return self.switch_mode(arg)
        if cmd == "kill":
            return self.kill()
        if cmd == "pause":
            self.paused = True
            self.emit("state")
            return "Paused. I won't act until you say 'resume'."
        if cmd == "resume":
            self.paused = False
            self.emit("state")
            return "Resumed."
        if cmd == "continue":
            self.continue_handoff()
            return "Continuing."
        if cmd == "undo":
            n = int(arg) if arg and arg.isdigit() else 1
            r = self.gate.call("undo", {"count": n}, origin="user")
            return " ".join(c.get("text", "") for c in r["content"])
        if cmd == "usage":
            return self.usage.summary() + f" Active brain: {self.brain_name}."
        if cmd == "status":
            return self.status_text()
        return ""

    def _phase24_tick(self) -> None:
        """Due reminders/timers/alarms, the daily briefing at its time, and low RAM / battery warnings."""
        from datetime import datetime

        from friday.features import desk, store
        store.announce_due(self)
        bt = str(self.settings.get("briefing.time", "") or "")
        today = datetime.now().strftime("%Y-%m-%d")
        if bt and datetime.now().strftime("%H:%M") >= bt.zfill(5) and self.state.get("briefing_day") != today:
            self.state.set("briefing_day", today)
            text = desk.briefing(self)
            self.state.set("briefing_text", text)
            self.say(text, voice=True)
            self.notify("Friday briefing", text[:240])
        desk.system_warnings(self, self.services.setdefault("monitor_state", {}))

    def _gmail_reminders(self) -> None:
        from friday.gmail import reminders
        reminders.check(self)

    def enqueue(self, task: Task) -> None:
        """Queue a task Friday started itself (schedules, daily routines); no user message echoed."""
        self._queue.put(task)

    @property
    def schedules(self):
        from friday.schedules import _get
        return _get(self)

    # ---- routines ---------------------------------------------------------------------------
    @property
    def recorder(self):
        if "recorder" not in self.services:
            from friday.recorder import Recorder
            self.services["recorder"] = Recorder(self)
        return self.services["recorder"]

    def run_routine_command(self, name: str, text: str) -> str:
        """'run routine NAME key=value "key=two words"': starts a routine via the gate (confirm-tier)."""
        tail = re.split(rf"\b{re.escape(name)}\b", text, maxsplit=1, flags=re.I)[-1] if text else ""
        try:
            tokens = shlex.split(tail)
        except ValueError:
            tokens = tail.split()
        params = {k.strip().lower(): v for k, v in (t.split("=", 1) for t in tokens if "=" in t)}
        res = self.gate.call("run_routine", {"name": name, "params": params}, origin="user")
        out = " ".join(c.get("text", "") for c in res["content"] if c.get("type") == "text")
        if not res["ok"] or not out.startswith("[Saved routine"):
            return out
        return self._run_smart(name, out)

    def _run_smart(self, name: str, instructions: str) -> str:
        from friday.routines import get
        r = get(self, name)
        channel = self.current.channel if self.current else "desktop"
        task = Task(text=instructions, channel=channel, model=r.model,
                    flags={"no_submit": r.stop_before_submit, "complex": True, "routine": name})
        previous, self.current = self.current, task
        try:
            return self.think(task)
        finally:
            self.current = previous

    def _daily_routines(self) -> None:
        """Routines whose YAML (written by the user) has daily_at start themselves once a day."""
        from friday.routines import due_daily, mark_ran, smart_instructions
        for r in due_daily(self):
            mark_ran(self, r.name)
            self.say(f"Starting the daily routine '{r.name}'.", "schedule")
            if r.kind == "recorded":
                self._queue.put(Task(text=f"daily routine {r.name}", channel="schedule", flags={"replay": r.name}))
            else:
                self._queue.put(Task(text=smart_instructions(r, r.values({})[0]), channel="schedule", model=r.model,
                                     flags={"no_submit": r.stop_before_submit, "complex": True, "routine": r.name}))

    def status_text(self) -> str:
        import psutil
        vm = psutil.virtual_memory()
        bat = psutil.sensors_battery()
        bat_s = f"{bat.percent:.0f}%{' charging' if bat.power_plugged else ''}" if bat else "n/a"
        task = self.current.text[:60] if self.current else "idle"
        return (f"Laptop on. Battery {bat_s}. RAM used {vm.percent:.0f}%. Brain: {self.brain_name}. "
                f"{'Paused. ' if self.paused else ''}Current task: {task}.")

    def kill(self) -> str:
        self.cancel_event.set()
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        self.broker.reject_all()
        for b in self.brains.values():
            b.cancel()
        browser = self.services.get("browser")
        if browser:
            browser.close()
        self._handoff_done.set()
        self.audit.log("kill_switch", {}, "-", "user", "stopped task, closed Chrome, cancelled brain", origin="user")
        self.emit("state")
        return "Stopped. Current task cancelled, pending actions rejected, Chrome closed."

    # ---- policy denials and handoff -----------------------------------------------------------
    def on_denied(self, tool: str, args: dict, message: str) -> None:
        task = self.current
        if "use a full path" in message or "no tool called" in message or message.startswith("Offline mode"):
            return  # input mistakes the brain can fix itself, not policy questions for the guardian
        if task:
            task.tried.append(f"{tool} {args} -> {message[:200]}")
            self.escalations.write(task.text, f"request fell outside policy ({tool})", task.tried,
                                   task.channel, key=task.id)

    def handoff(self, reason: str, instruction: str) -> str:
        self.handoff_info = {"reason": reason, "instruction": instruction, "since": time.time()}
        self._handoff_done.clear()
        browser = self.services.get("browser")
        if browser:
            browser.bring_to_front()
        channel = self.current.channel if self.current else "desktop"
        self.say(f"Your turn: {instruction}, then press Continue.", channel)
        self.notify("Friday needs you", f"Your turn: {instruction}")
        self.emit("handoff", **self.handoff_info)
        self.emit("state")
        try:
            while not self._handoff_done.wait(0.5):
                if self.cancel_event.is_set():
                    return "Stopped by the kill switch during the handoff."
        finally:
            self.handoff_info = None
            self.emit("state")
        if self.cancel_event.is_set():
            return "Stopped by the kill switch during the handoff."
        return (f"The user finished the step ({reason}) and pressed Continue. "
                "Re-read the page and carry on from where you stopped.")

    def continue_handoff(self) -> None:
        self._handoff_done.set()
