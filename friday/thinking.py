"""The core's brain call (split out of core.py in Phase 49; same behaviour plus smart routing).

Mixed into friday.core.Friday, so this is still core.think(task). Phase 49: routing.choose() may send a short or
private request to the local model while the mode stays "Online: Claude"; if the local model can't answer, Claude
answers instead. task.flags["answered_by"] says which brain did, and is shown under the reply.
"""
from __future__ import annotations


class Thinking:
    def think(self, task) -> str:
        from friday import routing
        name = routing.choose(self, task)                  # Phase 49: short/private requests may go to the local model
        routed = name != self.brain_name
        if routed:
            task.flags["routed"] = True
        brain = self.brains[name]
        mode = self.mode
        # Friday may suggest another mode, never switch on its own.
        other = {"claude": "gemini" if "gemini" in self.brains else "", "gemini": "claude", "local": "claude",
                 "offline": ""}.get(mode, "")
        res = None
        from friday import breaker
        circuit = breaker.get(self, "ollama" if brain.name == "local" else brain.name)   # Phase 31
        if routed and not circuit.allow():               # the local model is paused: Claude answers, no message
            routed, brain, task.flags["routed"] = False, self.brains[self.brain_name], False
            circuit = breaker.get(self, brain.name)
        if not circuit.allow():
            return circuit.message() + (f" Say 'switch to {other.title()}' to carry on now." if other else "")
        for _ in range(2):
            res = brain.run(task)
            if self.cancel_event.is_set():
                return "Stopped."
            if routed and not (res.ok and res.text):     # the local model couldn't: Claude answers instead
                task.tried.append(f"routed to local, fell back to Claude: {res.error[:120]}")
                task.flags.pop("routed", None)
                routed, brain = False, self.brains[self.brain_name]
                circuit = breaker.get(self, brain.name)
                res = brain.run(task)                     # (the local failure still counts for the ollama breaker)
                if self.cancel_event.is_set():
                    return "Stopped."
            task.flags["answered_by"] = routing.label(brain.name, res.model)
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
