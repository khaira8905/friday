"""Amizone pages sent by the "Friday for Amizone" extension (Phase 36) -> a store snapshot.

The extension's content script turns the page into plain JSON (tables as header + rows of text, the dashboard's
attendance list, notice links, calendar events). This module maps that to the same snapshot the Playwright scraper
produces (friday/amizone/store.py: courses, marks, timetable, assignments, notices), using the same parsers where
they exist (client.parse_attendance). Everything here is untrusted text: it is only matched against patterns and
stored; nothing from it is ever passed to a brain as instructions.

Layouts follow the real pages (s.amizone.net, mapped from saved pages): the dashboard list `ul#tasks > li`
("MATH242 Applied Mathematics-IV 95.83 % 46/48"), My Courses (Course Code | Course Name | Type | ... | Attendance
"46/48 (95.83)" | Internal Asses. "35.00[30.00+5.00]/40.00"), Examination results (Sno | Course Code | Course Title |
Max Total | ACU | Go | GP | CP | ECU | PublishDate). Timetable and assignment tables are matched by their headers.
"""
from __future__ import annotations

import hashlib
import re

from friday.amizone.client import parse_attendance

CODE_RX = re.compile(r"^[A-Z]{2,6}\s?\d{3}[A-Z]?$")
FRACTION_RX = re.compile(r"(\d+)\s*/\s*(\d+)")
SCORE_RX = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(?:\[[^\]]*\])?\s*/\s*(\d+(?:\.\d+)?)")
TIME_RX = re.compile(r"(\d{1,2}[:.]\d{2})\s*(?:[AaPp][Mm])?\s*(?:-|to|–)\s*(\d{1,2}[:.]\d{2})\s*(?:[AaPp][Mm])?")
DAYS = {d[:3].lower(): d[:3] for d in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")}


def _clean(s) -> str:
    return " ".join(str(s or "").split())


def _code(s) -> str:
    s = _clean(s).rstrip("-").replace(" ", "").upper()
    return s if CODE_RX.match(s) else ""


def _col(headers: list[str], *words: str) -> int:
    """Index of the first header containing any of the words (case-insensitive), or -1."""
    for i, h in enumerate(headers):
        h = _clean(h).lower().rstrip("-. ")
        if any(w in h for w in words):
            return i
    return -1


def _cell(row: list[str], i: int) -> str:
    return _clean(row[i]) if 0 <= i < len(row) else ""


def _id(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:16]


# ---- one table each ----------------------------------------------------------------------------------------------
def courses_table(headers: list[str], rows: list[list[str]]) -> tuple[list[dict], list[dict]]:
    """My Courses: courses (with attendance) and internal-assessment marks."""
    ci, ni, ai = _col(headers, "course code"), _col(headers, "course name", "course title"), _col(headers, "attendance")
    ii = _col(headers, "internal")
    courses, marks = [], []
    for r in rows:
        code = _code(_cell(r, ci))
        if not code:
            continue
        m = FRACTION_RX.search(_cell(r, ai))
        if m and int(m.group(1)) <= int(m.group(2)):
            courses.append({"code": code, "name": _cell(r, ni), "attended": int(m.group(1)), "total": int(m.group(2))})
        s = SCORE_RX.match(_cell(r, ii))
        if s and float(s.group(1)) <= float(s.group(2)):
            marks.append({"code": code, "item": "Internal assessment", "score": float(s.group(1)),
                          "max": float(s.group(2))})
    return courses, marks


def results_table(headers: list[str], rows: list[list[str]]) -> list[dict]:
    """Examination results: one 'marks' item per course and publish date (grade point out of 10)."""
    ci, gi, gpi, di = _col(headers, "course code"), _col(headers, "go", "grade"), _col(headers, "gp"), \
        _col(headers, "publish")
    out = []
    for r in rows:
        code = _code(_cell(r, ci))
        grade, gp = _cell(r, gi), _cell(r, gpi)
        if not code or not grade:
            continue
        try:
            score = float(gp)
        except ValueError:
            score = None
        out.append({"code": code, "item": f"Result {grade}" + (f" ({_cell(r, di)})" if _cell(r, di) else ""),
                    "score": score, "max": 10.0 if score is not None else None})
    return out


def timetable_table(headers: list[str], rows: list[list[str]]) -> list[dict]:
    """Either a list (Day | Time | Course | Room | Faculty) or a grid (Time | Mon | Tue ...)."""
    di = next((i for i, h in enumerate(headers) if _clean(h).lower().rstrip(":-. ") in ("day", "days", "weekday")), -1)
    ti = _col(headers, "time", "slot", "period")          # ("Monday" contains "day": the Day column must be exact)
    out = []
    if di >= 0 and ti >= 0:
        ci, ri, fi = _col(headers, "course", "subject"), _col(headers, "room", "venue"), _col(headers, "faculty")
        for r in rows:
            day, t = DAYS.get(_cell(r, di)[:3].lower()), TIME_RX.search(_cell(r, ti))
            code = _code(_cell(r, ci).split(" ")[0]) or _code(_cell(r, ci))
            if day and t and code:
                out.append({"day": day, "start": t.group(1).replace(".", ":"), "end": t.group(2).replace(".", ":"),
                            "code": code, "room": _cell(r, ri), "faculty": _cell(r, fi)})
        return out
    day_cols = {i: DAYS[h[:3].lower()] for i, h in enumerate(map(_clean, headers)) if h[:3].lower() in DAYS}
    if day_cols:
        for r in rows:
            t = TIME_RX.search(_cell(r, 0))
            if not t:
                continue
            for i, day in day_cols.items():
                words = _cell(r, i).split()
                code = next((_code(w) for w in words if _code(w)), "")
                if code:
                    room = next((w for w in words if re.match(r"^[A-Z]\d?-?\d{2,4}$", w)), "")
                    out.append({"day": day, "start": t.group(1).replace(".", ":"), "end": t.group(2).replace(".", ":"),
                                "code": code, "room": room, "faculty": ""})
    return out


def assignments_table(headers: list[str], rows: list[list[str]]) -> list[dict]:
    ti, ci, di = _col(headers, "title", "assignment", "quiz", "topic", "name"), _col(headers, "course", "subject"), \
        _col(headers, "due", "last date", "deadline", "end date", "submission")
    ki = _col(headers, "type")
    if ti < 0 or di < 0:
        return []
    out = []
    for r in rows:
        title, due = _cell(r, ti), _cell(r, di)
        code = _code(_cell(r, ci).split(" ")[0]) or _code(_cell(r, ci))
        if not title:
            continue
        kind = "quiz" if "quiz" in (_cell(r, ki) + " " + title).lower() else "assignment"
        out.append({"id": _id(code, title), "code": code, "title": title[:200], "kind": kind, "due": due[:40]})
    return out


# ---- a whole page --------------------------------------------------------------------------------------------------
def snapshot(page: dict) -> dict:
    """A validated extension message (friday/amizone/schema.py) -> a partial store snapshot.

    Only the parts the page actually contains are set, so a partial page never wipes other data
    (store.apply leaves missing keys alone)."""
    snap: dict = {}
    courses, marks, timetable, assignments = [], [], [], []
    rows = (page.get("lists") or {}).get("attendance") or []
    if rows:
        courses += parse_attendance(rows)
    for t in page.get("tables") or []:
        h, r = t.get("headers") or [], t.get("rows") or []
        if _col(h, "course code") >= 0 and _col(h, "attendance", "internal") >= 0:
            c, m = courses_table(h, r)
            courses += c
            marks += m
        elif _col(h, "course code") >= 0 and _col(h, "go", "grade") >= 0:
            marks += results_table(h, r)
        elif page.get("page_type") == "timetable" or (_col(h, "time") >= 0 and timetable_table(h, r)):
            timetable += timetable_table(h, r)
        elif page.get("page_type") == "assignments" or _col(h, "due", "deadline", "last date") >= 0:
            assignments += assignments_table(h, r)
    for e in page.get("events") or []:                              # timetable calendar (fullcalendar) events
        t = TIME_RX.search(_clean(e.get("time")))
        code = next((_code(w) for w in _clean(e.get("text")).split() if _code(w)), "")
        day = DAYS.get(_clean(e.get("day"))[:3].lower())
        if t and code and day:
            timetable.append({"day": day, "start": t.group(1).replace(".", ":"), "end": t.group(2).replace(".", ":"),
                              "code": code, "room": "", "faculty": ""})
    merged: dict[str, dict] = {}
    for c in courses:                                               # dashboard and My Courses may both list one
        merged[c["code"]] = {**merged.get(c["code"], {}), **{k: v for k, v in c.items() if v not in ("", None)}}
    if merged:
        snap["courses"] = list(merged.values())
    if marks:
        snap["marks"] = marks
    if timetable:
        snap["timetable"] = timetable
    if assignments:
        snap["assignments"] = assignments
    notices = [{"id": _clean(n.get("id"))[:64], "title": _clean(n.get("title"))[:200], "date": _clean(n.get("date"))[:40]}
               for n in page.get("notices") or [] if _clean(n.get("id")) and _clean(n.get("title"))]
    if notices:
        snap["notices"] = notices
    return snap


def counts(snap: dict) -> dict:
    return {k: len(v) for k, v in snap.items() if isinstance(v, list)}
