"""Audit log: logs/actions.jsonl (one line per tool call, append-only; lines older than 30 days are rotated out)
plus daily summaries (kept)."""
from __future__ import annotations

import json
import re
import threading
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

_SECRET_KEY = re.compile(r"pass(word)?|secret|token|otp|api_?key|pin\b|cvv", re.I)


def _redact(value: Any, key: str = "") -> Any:
    if key and _SECRET_KEY.search(key):
        return "***"
    if isinstance(value, dict):
        return {k: _redact(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str) and len(value) > 2000:
        return value[:2000] + "…"
    return value


def summarize_result(result: Any, limit: int = 500) -> str:
    if isinstance(result, list):
        parts = []
        for c in result:
            parts.append(c.get("text", "") if c.get("type") == "text" else f"[{c.get('type')}]")
        result = " ".join(parts)
    text = str(result)
    return text if len(text) <= limit else text[:limit] + "…"


class Audit:
    def __init__(self, log_dir: Path):
        self.dir = Path(log_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / "daily").mkdir(exist_ok=True)
        self.file = self.dir / "actions.jsonl"
        self._lock = threading.Lock()

    def log(self, tool: str, args: dict, tier: str, decision: str, result: Any = "",
            origin: str = "", channel: str = "", **extra: Any) -> dict:
        rec = {
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
            "tool": tool,
            "args": _redact(args or {}),
            "tier": tier,
            "decision": decision,
            "result": summarize_result(result),
            "origin": origin,
            "channel": channel,
        }
        rec.update(extra)
        line = json.dumps(rec, ensure_ascii=False)
        with self._lock, open(self.file, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return rec

    def records(self, day: date | None = None) -> list[dict]:
        if not self.file.exists():
            return []
        prefix = day.isoformat() if day else ""
        out = []
        with open(self.file, "r", encoding="utf-8") as f:
            for line in f:
                if prefix and not line.startswith('{"time": "' + prefix):
                    continue
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
        return out

    def tail(self, n: int = 20) -> list[dict]:
        return self.records()[-n:]

    def write_daily_summary(self, day: date, usage: dict | None = None) -> Path | None:
        recs = self.records(day)
        if not recs and not usage:
            return None
        path = self.dir / "daily" / f"{day.isoformat()}.md"
        if path.exists():
            return path
        tools = Counter(r["tool"] for r in recs)
        decisions = Counter(r["decision"] for r in recs)
        lines = [f"# Friday daily summary — {day.isoformat()}", "",
                 f"- Tool calls: {len(recs)}",
                 "- Decisions: " + ", ".join(f"{k} {v}" for k, v in decisions.most_common()),
                 "- Tools: " + ", ".join(f"{k} {v}" for k, v in tools.most_common()),
                 "- Brain calls: " + (", ".join(f"{k} {v}" for k, v in sorted((usage or {}).items())) or "none"), ""]
        notable = [r for r in recs if r["decision"] in ("approved", "rejected", "denied", "error", "handoff")]
        if notable:
            lines += ["## Notable", ""]
            for r in notable[:60]:
                lines.append(f"- {r['time'][11:16]} `{r['tool']}` {r['decision']}: {r['result'][:140]}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def catch_up(self, usage_for, days: int = 7) -> list[Path]:
        """Writes summaries for recent days that have none (the laptop was off or asleep at midnight)."""
        out = []
        for i in range(days, 0, -1):
            d = date.today() - timedelta(days=i)
            p = self.write_daily_summary(d, usage_for(d))
            if p:
                out.append(p)
        return out

    def rotate(self, keep_days: int = 30) -> int:
        """Drops log lines older than keep_days from actions.jsonl and perf.jsonl (daily summaries stay).

        Runs once a day from the daemon, after yesterday's summary is written. Returns lines dropped."""
        cutoff = (date.today() - timedelta(days=keep_days)).isoformat()
        dropped = 0
        for path in (self.file, self.dir / "perf.jsonl"):
            if not path.exists():
                continue
            with self._lock:
                with open(path, "r", encoding="utf-8") as f:
                    lines = f.readlines()
                keep = [ln for ln in lines if _line_day(ln) >= cutoff]
                if len(keep) == len(lines):
                    continue
                tmp = path.with_suffix(".jsonl.tmp")
                tmp.write_text("".join(keep), encoding="utf-8")
                tmp.replace(path)
                dropped += len(lines) - len(keep)
        if dropped:
            self.log("log_rotate", {"keep_days": keep_days}, "-", "auto", f"dropped {dropped} old lines",
                     origin="system")
        return dropped


def _line_day(line: str) -> str:
    """'YYYY-MM-DD' of a log line (both logs start with {"time": "...") or '9' to keep lines we can't date."""
    m = re.match(r'\{"time": "(\d{4}-\d{2}-\d{2})', line)
    if m:
        return m.group(1)
    try:
        return str(json.loads(line).get("time", "9"))[:10]
    except (json.JSONDecodeError, AttributeError):
        return "9"
