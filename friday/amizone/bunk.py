"""Bunk calculator (Phase 27): pure arithmetic, easy to test.

can_miss(a, t, thr)      classes you can still skip and stay at or above thr (0.75 = 75 %)
must_attend(a, t, thr)   classes in a row you must attend to get back to thr (0 if already there)
what_if(a, t, miss, go)  the percentage after skipping `miss` and attending `go` more classes
"""
from __future__ import annotations

import math


def pct(attended: int, total: int) -> float:
    return 100.0 * attended / total if total else 100.0


def can_miss(attended: int, total: int, threshold: float = 0.75) -> int:
    if not 0 < threshold < 1:
        raise ValueError("threshold must be between 0 and 1")
    if total and attended / total < threshold:
        return 0
    return max(0, math.floor(attended / threshold - total + 1e-9))


def must_attend(attended: int, total: int, threshold: float = 0.75) -> int:
    if not 0 < threshold < 1:
        raise ValueError("threshold must be between 0 and 1")
    if not total or attended / total >= threshold:
        return 0
    return max(0, math.ceil((threshold * total - attended) / (1 - threshold) - 1e-9))


def what_if(attended: int, total: int, miss: int = 0, attend: int = 0) -> float:
    return round(pct(attended + attend, total + attend + miss), 1)


def level(percent: float, warn: float = 80.0, danger: float = 75.0) -> str:
    return "danger" if percent < danger else "warning" if percent < warn else "ok"


def advice(code: str, attended: int, total: int, threshold: float = 0.75) -> str:
    p = pct(attended, total)
    if p >= threshold * 100:
        n = can_miss(attended, total, threshold)
        return (f"{code}: {attended}/{total} = {p:.1f}%. You can miss {n} more class{'es' if n != 1 else ''} "
                f"and stay at or above {threshold * 100:.0f}%.")
    n = must_attend(attended, total, threshold)
    return (f"{code}: {attended}/{total} = {p:.1f}%, below {threshold * 100:.0f}%. Attend the next {n} "
            f"class{'es' if n != 1 else ''} in a row to get back.")
