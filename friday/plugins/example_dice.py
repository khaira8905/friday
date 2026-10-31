"""Example plugin: roll dice. Has no tier in policy.yaml, so the gate denies it until the user adds one."""
from __future__ import annotations

import random

from friday.tools.base import ToolError, tool


@tool("roll_dice", "Roll dice, e.g. sides=6 count=2.",
      {"sides": {"type": "integer"}, "count": {"type": "integer"}})
def roll_dice(args: dict, core):
    sides, count = int(args.get("sides") or 6), int(args.get("count") or 1)
    if not (2 <= sides <= 100 and 1 <= count <= 10):
        raise ToolError("sides 2-100, count 1-10")
    return ", ".join(str(random.randint(1, sides)) for _ in range(count))
