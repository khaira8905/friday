"""The permission gate. Every tool call, from any brain, routine or fast-path command, passes here:

    policy tier -> per-call assessment (may only raise the tier) -> brain privacy rules
    -> confirmation (blocks) -> run -> audit log
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from friday.policy import PolicyDenied, tier_max
from friday.tools.base import (REGISTRY, Assessment, HandoffNeeded, ToolError, call_origin, needs_network,
                               to_content)

if TYPE_CHECKING:
    from friday.core import Friday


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
            return finish("denied", "-", f"Offline mode: '{name}' needs the internet. Switch to Local or an "
                                         "online mode if you want this.", False)

        tier = policy.tool_tier(name)
        if tier == "never":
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
            return finish("error", tier, f"Error: {type(e).__name__}: {e}", False)

        tier = tier_max(tier, a.tier)
        if gemini and name in (gem.get("confirm_tools") or ()):
            tier = tier_max(tier, "confirm")
        if tier == "never":
            return finish("denied", tier, f"Denied: {a.title or name} is never allowed by policy.", False)
        if a.submit and core.current and core.current.flags.get("no_submit"):
            return finish("stopped", tier, "Stopped before submitting: this routine leaves the final submit "
                                           "to the user. Report what is filled in and finish.", True)

        decision = "auto"
        if tier == "confirm" and not self._trusted(name, a):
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

        if core.cancel_event.is_set():
            return finish("cancelled", tier, "Stopped: the user pressed the kill switch.", False)
        try:
            result = tool.run(args, core)
        except PolicyDenied as e:
            return finish("denied", tier, f"Denied: {e}", False)
        except HandoffNeeded as h:
            return finish("handoff", tier, core.handoff(h.reason, h.instruction), True)
        except ToolError as e:
            return finish("error", tier, f"Error: {e}", False)
        except Exception as e:  # noqa: BLE001 — report any tool crash back to the brain
            return finish("error", tier, f"Error: {type(e).__name__}: {e}", False)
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
