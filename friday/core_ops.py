"""The core's control commands, routines, status, kill switch and handoff (split out of core.py; same behaviour).

Mixed into friday.core.Friday, so every method here is still core.<name>.
"""
from __future__ import annotations

import queue
import re
import shlex
import time


def _task():
    from friday.core import Task
    return Task


class CoreOps:
    # ---- control ----------------------------------------------------------------------------
    def control(self, cmd: str, arg: str = "", text: str = "") -> str:
        if cmd == "record":
            m = re.search(r"\b(?:at|on|from)\s+(https?://\S+)", text)
            return self.recorder.start(arg, m.group(1) if m else "")
        if cmd == "stop_recording":
            return self.recorder.stop()
        if cmd == "routine":
            return self.run_routine_command(arg, text)
        if cmd == "skill":                          # Phase 43: "save that as a skill [called X]"
            from friday import learn
            return learn.save_from_last(self, arg)
        if cmd in ("brain", "mode"):
            return self.switch_mode(arg)
        if cmd == "profile":                                     # Phase 48: power profiles (the user only)
            from friday import profiles
            return profiles.switch(self, arg)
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
        if cmd == "quiet":                                       # Phase 29: dnd / focus / study / sleep / off
            from friday import quiet
            mode, minutes = quiet.parse(arg or text)
            if mode == "off":
                return quiet.stop(self)
            try:
                return quiet.start(self, mode or "dnd", minutes)
            except ValueError as e:
                return f"Couldn't start that: {e}."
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
            self.system_note("Friday briefing", text, important=True, kind="briefing")
            voice = self.services.get("voice")
            if voice is not None and hasattr(voice, "speak"):
                voice.speak(text)                                   # spoken, but not posted into the chat
        desk.system_warnings(self, self.services.setdefault("monitor_state", {}))
        from friday import offline_queue, quiet
        quiet.tick(self)
        offline_queue.tick(self)                                 # Phase 31: send what waited while offline                                         # Phase 29: session end, Pomodoro, app block list
        if self.services["vault"].has("amizone_username"):     # Phase 27: due reminders + sync every few hours
            from friday.amizone.sync import get
            get(self).tick()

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
        task = _task()(text=instructions, channel=channel, model=r.model,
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
            self.system_note("Routine", f"Starting the daily routine '{r.name}'.", kind="schedule")
            if r.kind == "recorded":
                self._queue.put(_task()(text=f"daily routine {r.name}", channel="schedule", flags={"replay": r.name}))
            else:
                self._queue.put(_task()(text=smart_instructions(r, r.values({})[0]), channel="schedule", model=r.model,
                                     flags={"no_submit": r.stop_before_submit, "complex": True, "routine": r.name}))

    # ---- usage and memory recall (moved from core.py) ----------------------------------------------------
    def count_usage(self, model: str) -> None:
        n = self.usage.add(model)
        warn = self.settings.get(f"brain.usage_warn.{model}")
        if warn and n == int(warn):
            msg = f"Heads up: {n} {model} calls today. That's a heavy day for your plan's allowance."
            if model != "gemini" and "gemini" in self.brains:
                msg += " If you want, say 'switch to Gemini' to save Claude credit."
            self.system_note("Friday usage", msg, important=True)
        self.emit("state")

    def recall_for(self, text: str, task=None) -> list[str]:
        mem = self.services.get("memory")
        if not mem:
            return []
        rows = mem.search(text, 5)
        if task is not None and any(str(r.get("source", "")).startswith("untrusted") for r in rows):
            task.flags.setdefault("tainted", "a memory saved while reading outside content")   # Phase 26
        return [f"{r['text']} ({r['created'][:10]})" for r in rows]

    # ---- Phase 30: command history and the notification centre (data/state.json) ------------------------------
    def remember_command(self, text: str) -> None:
        text = text.strip()[:300]
        if not text or text.startswith("<untrusted_data"):
            return
        hist = [h for h in (self.state.get("cmd_history") or []) if h["text"] != text]
        self.state.set("cmd_history", ([{"text": text, "t": time.time()}] + hist)[:100])

    def system_note(self, title: str, text: str, important: bool = False, kind: str = "system") -> None:
        """Round 7: scheduled jobs and system alerts go to the Notifications tab, not the chat thread. Important
        ones also raise a toast (Windows + panel), following the quiet-mode rules."""
        if important:
            self.notify(title, text, kind=kind)                      # records it in the notification centre too
        else:
            self.remember_notification(title, text, kind)
        self.emit("state")

    def remember_notification(self, title: str, text: str, kind: str = "", held: bool = False) -> None:
        items = self.state.get("notifications") or []
        items.append({"t": time.time(), "title": title[:120], "text": text[:400], "kind": kind, "held": held})
        self.state.set("notifications", items[-300:])

    # ---- Phase 26: the 5-second "Sending... Undo" window for messages sent automatically ----------------------
    def undo_window(self, title: str, payload: dict) -> bool:
        """Shows a Sending... Undo toast (panel, and the phone for phone tasks); True if the user let it go."""
        import secrets
        import threading
        seconds = float(self.settings.get("messages.undo_seconds", 5) or 0)
        sid = secrets.token_hex(4)
        info = {"id": sid, "title": title, "to": str(payload.get("To", "")), "until": time.time() + seconds,
                "text": str(payload.get("Message") or payload.get("Body") or "")[:240], "undone": False,
                "channel": self.current.channel if self.current else "desktop"}
        event = threading.Event()
        self.sending[sid] = (info, event)
        self.emit("sending", **info)
        try:
            while not event.wait(0.1) and time.time() < info["until"]:
                if self.cancel_event.is_set():
                    return False
        finally:
            self.sending.pop(sid, None)
            self.emit("state")
        return not info["undone"] and not self.cancel_event.is_set()

    def undo_send(self, sid: str) -> bool:
        item = self.sending.get(sid)
        if not item:
            return False
        item[0]["undone"] = True
        item[1].set()
        self.audit.log("undo_send", {"id": sid}, "-", "user", f"stopped: {item[0]['title']}", origin="user")
        return True

    def shutdown(self, timeout: float = 10.0) -> str:
        """Phase 35 graceful shutdown: take no new tasks, let the running one finish (up to `timeout` s), keep the
        queued ones in the journal (they resume at the next start), and save state. A task still running at the end
        stays 'running' in the journal and is reported as stopped after the restart."""
        self.shutting_down = True
        end = time.time() + timeout
        while self.current is not None and time.time() < end:
            time.sleep(0.1)
        finished = self.current is None
        self.state.set("clean_exit", True)
        self.audit.log("shutdown", {"waited_s": round(timeout - max(0.0, end - time.time()), 1)}, "-", "auto",
                       "finished the running task" if finished else "a task was still running; it is saved",
                       origin="system")
        return "finished" if finished else "saved"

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
