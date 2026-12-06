"""The permission gate. Every tool call, from any brain, routine or fast-path command, passes here:

    policy tier -> per-call assessment (may only raise the tier) -> brain privacy rules
    -> confirmation (blocks) -> run -> audit log
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from friday import permissions
from friday.policy import PolicyDenied, tier_max
from friday.tools.base import (REGISTRY, Assessment, HandoffNeeded, ToolError, call_origin, needs_network,
                               to_content)

if TYPE_CHECKING:
    from friday.core import Friday


def action_label(action: str) -> str:
    return permissions.ACTIONS.get(action, (action,))[0]


class Gate:
    def __init__(self, core: "Friday"):
        self.core = core

    def call(self, name: str, args: dict | None, origin: str = "user", channel: str = "") -> dict:
        token = call_origin.set(origin)
        try:
            return self._call(name, args, origin, channel)
        finally:
            call_origin.reset(token)

    def _call(self, name: str, args: dict | None, origin: str, channel: str) -> dict:
        core = self.core
        args = dict(args or {})
        channel = channel or (core.current.channel if core.current else "")
        policy = core.policy
        policy.maybe_reload()

        def finish(decision: str, tier: str, result: Any, ok: bool) -> dict:
            content = to_content(result)
            if any("<untrusted_data" in str(c.get("text", "")) for c in content):
                permissions.mark_tainted(core, f"{name} returned read content")   # later actions in this task ask
            core.audit.log(name, args, tier, decision, content, origin=origin, channel=channel)
            core.add_step(name, decision, " ".join(c.get("text", "") for c in content if c.get("type") == "text"))
            if decision == "denied":
                core.on_denied(name, args, str(result))
            return {"ok": ok, "content": content}

        tool = REGISTRY.get(name)
        if tool is None:
            return finish("denied", "never", f"Denied: there is no tool called {name}.", False)
        if core.cancel_event.is_set():
            return finish("cancelled", "-", "Stopped: the user pressed the kill switch.", False)
        if core.paused and origin != "user":
            return finish("denied", "-", "Friday is paused by the user.", False)

        # A brain may only call tools offered to it, even if it guesses another tool's name.
        if (origin.startswith(("brain:claude", "brain:local")) and not tool.claude) or \
                (origin.startswith("brain:gemini") and not tool.gemini) or \
                (origin.startswith("brain:") and
                 not origin.startswith(("brain:claude", "brain:gemini", "brain:local"))):
            return finish("denied", "never", f"Denied: '{name}' is not available to the brain.", False)
        # Offline mode: nothing in Friday reaches the internet, whoever asks.
        from friday.modes import offline
        if offline(core) and needs_network(name):
            if name in permissions.MESSAGE_TOOLS and origin != "queue":     # Phase 31: send it when back online
                from friday import offline_queue
                offline_queue.add(core, "tool", {"name": name, "args": args, "origin": origin}, task=core.current)
                return finish("queued", "-", "Offline: the message is queued. When you're back online it goes "
                                             "through the usual checks (and asks you if it would normally ask).", True)
            return finish("denied", "-", f"Offline mode: '{name}' needs the internet. Switch to Local or an "
                                         "online mode if you want this.", False)

        tier = policy.tool_tier(name)
        if tier == "never":
            if _pending(core, name):                       # Round 10: a new tool still waiting for the user's PIN
                return finish("denied", tier, f"'{name}' needs a permission you haven't applied yet. Run "
                              r".venv\Scripts\python scripts\apply_policy_pending.py (it shows the lines and asks "
                              "for your PIN).", False)
            return finish("denied", tier, f"Denied: '{name}' is never allowed by policy.", False)

        gemini = origin.startswith("brain:gemini")
        gem = policy.section("gemini", {})
        if gemini and name in (gem.get("blocked_tools") or ()):
            return finish("denied", tier, f"Denied: '{name}' is unavailable while the Gemini brain is active "
                                          "(privacy rule: no personal data goes to Gemini).", False)

        try:
            a = tool.assess(args, core) if tool.assess else Assessment()
        except PolicyDenied as e:
            return finish("denied", tier, f"Denied: {e}", False)
        except HandoffNeeded as h:
            return finish("handoff", tier, core.handoff(h.reason, h.instruction), True)
        except ToolError as e:
            return finish("error", tier, f"Error: {e}", False)
        except Exception as e:  # noqa: BLE001 — bad arguments etc.: refuse, and still log it
            return finish("error", tier, f"Error: {_crash(core, name, e)}", False)

        tier = tier_max(tier, a.tier)
        if gemini and name in (gem.get("confirm_tools") or ()):
            tier = tier_max(tier, "confirm")
        if tier == "never":
            return finish("denied", tier, f"Denied: {a.title or name} is never allowed by policy.", False)
        if a.submit and core.current and core.current.flags.get("no_submit"):
            return finish("stopped", tier, "Stopped before submitting: this routine leaves the final submit "
                                           "to the user. Report what is filled in and finish.", True)

        # Phase 26: the user's own Auto / Ask / Off settings. Off denies, Ask raises, and Auto may skip the approval
        # only for a direct, untainted request from the user (never for Gemini's privacy confirmations).
        setting, action = permissions.resolve(core, name, args, a)
        if setting == "off":
            return finish("denied", tier, f"Denied: '{action_label(action)}' is set to Off in your Permissions.", False)
        auto_setting = False
        if setting == "ask":
            tier = tier_max(tier, "confirm")
        elif setting == "auto" and tier == "confirm" and not (gemini and name in (gem.get("confirm_tools") or ())):
            auto_setting, why = permissions.may_auto(core, origin, action)
            if auto_setting:
                tier = "auto"
            elif why:
                a.payload = {**(a.payload or args), "Why Friday is asking": f"normally Auto, but {why}"}

        decision = "auto-setting" if auto_setting else "auto"
        from friday import plans
        if tier == "confirm" and plans.covered(core, name, args):     # Phase 52: this exact step was on the plan card
            decision = "approved-in-plan"
        elif tier == "confirm" and not self._trusted(name, a):
            decision, new_args = core.broker.request(name, a.title or name, a.payload or args, args,
                                                     origin=origin, channel=channel)
            if decision == "edit":
                # The user's edit is re-checked from scratch; it can't get past the policy either.
                args = new_args
                try:
                    a2 = tool.assess(args, core) if tool.assess else Assessment()
                except PolicyDenied as e:
                    return finish("denied", tier, f"Denied after edit: {e}", False)
                if tier_max(tier, a2.tier) == "never":
                    return finish("denied", "never", "Denied after edit: never allowed by policy.", False)
                decision = "approved"
            elif decision == "approve":
                decision = "approved"
            else:
                return finish("rejected", tier, "The user rejected this action. Do not retry it; "
                                                "ask the user what they want instead.", False)

        if auto_setting and action.startswith("message"):
            permissions.count_auto_message(core)
            if not core.undo_window(a.title or name, a.payload or args):
                return finish("cancelled", tier, "The user pressed Undo, so the message was not sent. Don't retry.",
                              False)
        if core.cancel_event.is_set():
            return finish("cancelled", tier, "Stopped: the user pressed the kill switch.", False)
        from friday import breaker
        svc = breaker.service_for(name)                       # Phase 31: a failing service is paused, not retried
        if svc and not breaker.get(core, svc).allow():
            return finish("error", tier, f"Error: {breaker.get(core, svc).message()}", False)
        try:
            result = run_tool(core, tool, name, args)
            if svc:
                breaker.get(core, svc).record(True)
        except PolicyDenied as e:
            return finish("denied", tier, f"Denied: {e}", False)
        except HandoffNeeded as h:
            return finish("handoff", tier, core.handoff(h.reason, h.instruction), True)
        except ToolError as e:
            if svc and any(k in str(e).lower() for k in NETWORK_ERRORS):
                breaker.get(core, svc).record(False, str(e))
            return finish("error", tier, f"Error: {e}", False)
        except Exception as e:  # noqa: BLE001 — report any tool crash back to the brain
            return finish("error", tier, f"Error: {_crash(core, name, e)}", False)
        return finish(decision, tier, result, True)

    def _trusted(self, name: str, a: Assessment) -> bool:
        trust = self.core.policy.section("trust", {})
        if not trust.get("enabled") or not a.trust_key:
            return False
        if name == "send_whatsapp":
            return a.trust_key.lower() in [c.lower() for c in trust.get("whatsapp_contacts") or ()]
        if a.submit and name.startswith("browser_"):
            return a.trust_key.lower() in [s.lower() for s in trust.get("sites") or ()]
        return False


# ---- task engine pieces (Phase 25): per-tool timeouts, retries for network tools, latency log --------------
NETWORK_ERRORS = ("not reachable", "timed out", "timeout", "temporarily", "connection reset", "rate-limiting", "503")
DEFAULT_TIMEOUT = 120.0
SLOW_TOOLS = {"browser_open": 90.0, "browser_read": 60.0, "research_download": 150.0, "send_whatsapp": 120.0,
              "amizone_sync": 300.0, "amizone_feedback_fill": 180.0, "amizone_draft": 240.0, "amizone_login_fill": 150.0,
              "run_routine": 3600.0, "request_handoff": 6 * 3600.0, "screen_ocr": 90.0}


def run_tool(core: "Friday", tool, name: str, args: dict):
    """Runs a tool with a timeout (the approval already happened; only the action itself is timed). Network tools
    get up to two retries with backoff (1 s, 3 s) when the error looks transient; nothing else is ever retried."""
    import threading
    import time as _time
    timeout = float(core.settings.get(f"tools.timeout.{name}", SLOW_TOOLS.get(name, DEFAULT_TIMEOUT)))
    attempts = 3 if needs_network(name) else 1
    for attempt in range(attempts):
        box: dict = {}
        t0 = _time.perf_counter()

        def go():
            try:
                box["r"] = tool.run(args, core)
            except BaseException as e:  # noqa: BLE001 — handed back to the caller's thread
                box["e"] = e
        import contextvars
        ctx = contextvars.copy_context()      # keeps call_origin (who is calling) inside the tool's thread
        th = threading.Thread(target=ctx.run, args=(go,), daemon=True, name=f"tool-{name}")
        th.start()
        th.join(timeout)
        ms = (_time.perf_counter() - t0) * 1000
        if th.is_alive():
            _perf(core, name, ms, False)
            raise ToolError(f"'{name}' took longer than {timeout:.0f} s and was abandoned")
        err = box.get("e")
        _perf(core, name, ms, err is None)
        if err is None:
            return box.get("r")
        transient = isinstance(err, ToolError) and any(k in str(err).lower() for k in NETWORK_ERRORS)
        if attempt + 1 < attempts and transient and not core.cancel_event.is_set():
            _time.sleep((1, 3)[attempt])
            continue
        raise err


def _pending(core: "Friday", name: str) -> bool:
    """Is this tool one of the new ones listed in config/policy_pending.yaml (and not in policy.yaml's never list)?"""
    import yaml
    never = set(((core.policy.raw.get("tiers") or {}).get("never")) or ())
    try:
        add = (yaml.safe_load((core.paths.root / "config" / "policy_pending.yaml").read_text(encoding="utf-8")) or {})
        add = add.get("add") or {}
    except (OSError, ValueError, AttributeError):
        return False
    return name not in never and any(name in (add.get(t) or {}) for t in ("auto", "confirm"))


def _crash(core: "Friday", name: str, e: BaseException) -> str:
    """A tool crashed (not a ToolError written for the user): the raw error goes to the audit log for the guardian, the
    brain and the user get a plain sentence."""
    from friday import errors
    try:
        core.audit.log(f"crash:{name}", {}, "-", "error", f"{type(e).__name__}: {e}"[:500], origin="system")
    except Exception:  # noqa: BLE001
        pass
    return errors.explain(e, f"running {name}")


def _perf(core: "Friday", name: str, ms: float, ok: bool) -> None:
    import json
    from datetime import datetime
    try:
        with open(core.paths.logs / "perf.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"time": datetime.now().astimezone().isoformat(timespec="seconds"), "tool": name,
                                "ms": round(ms, 1), "ok": ok}) + "\n")
    except OSError:
        pass
