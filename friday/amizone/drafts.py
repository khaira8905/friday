"""Phase 50 (demo feature): drafts for assignments the user marked "ungraded" themselves.

Every assignment counts as graded unless the user ticks "ungraded" for it in the Amizone tab (table `ungraded` in
data/amizone.db). Only for those, Friday can write a first draft: it reads the brief (from the extension, or the title
if the brief can't be read), asks Claude for a draft in a text-only call (no tools; the brief is wrapped as untrusted
data) and saves FridayData\\amizone\\drafts\\<course>\\<assignment>.docx with a "Draft for review" banner at the top.
Every draft is audit-logged. Nothing is uploaded or submitted: there is no tool for that, and a test proves it.
"""
from __future__ import annotations

import re
import time
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING
from xml.sax.saxutils import escape

if TYPE_CHECKING:
    from friday.amizone.store import Store
    from friday.core import Friday

BANNER = "DRAFT FOR REVIEW: written by Friday from the assignment brief. Check every line, rewrite it in your own words."


def ensure_table(store: "Store") -> None:
    with store._lock:
        store._db.execute("CREATE TABLE IF NOT EXISTS ungraded(id TEXT PRIMARY KEY, t REAL)")
        store._db.commit()


def ungraded(store: "Store") -> set[str]:
    ensure_table(store)
    return {r["id"] for r in store._rows("SELECT id FROM ungraded")}


def mark(store: "Store", aid: str, on: bool) -> None:
    ensure_table(store)
    with store._lock:
        if on:
            store._db.execute("INSERT OR REPLACE INTO ungraded VALUES (?, ?)", (aid, time.time()))
        else:
            store._db.execute("DELETE FROM ungraded WHERE id = ?", (aid,))
        store._db.commit()


def safe(name: str, cap: int = 60) -> str:
    s = re.sub(r"[^A-Za-z0-9 ._-]+", "", str(name)).strip(" .")[:cap]
    return s or "untitled"


def path_for(fridaydata: Path, course: str, title: str) -> Path:
    return Path(fridaydata) / "amizone" / "drafts" / safe(course, 30) / f"{safe(title)}.docx"


def write_docx(path: Path, title: str, paragraphs: list[str], banner: str = BANNER) -> Path:
    """A minimal Word document (no extra packages): a shaded banner, a title, plain paragraphs."""
    def para(text: str, style: str = "") -> str:
        shade = '<w:shd w:val="clear" w:color="auto" w:fill="FFE8A3"/>' if style == "banner" else ""
        bold = "<w:b/>" if style in ("banner", "title") else ""
        size = '<w:sz w:val="32"/>' if style == "title" else ""
        return (f"<w:p><w:pPr>{shade}</w:pPr><w:r><w:rPr>{bold}{size}</w:rPr>"
                f'<w:t xml:space="preserve">{escape(text)}</w:t></w:r></w:p>')
    body = para(banner, "banner") + para(title, "title") + "".join(para(p) for p in paragraphs if p.strip())
    doc = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           f"<w:body>{body}</w:body></w:document>")
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/'
                   'vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/'
                   'xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.'
                   'openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.'
                   'openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '</Relationships>')
        z.writestr("word/document.xml", doc)
    return path


def draft(core: "Friday", aid: str, brief: str = "", write=None) -> dict:
    """Write the draft for one ungraded assignment. `write(prompt) -> text` is the text-only brain call."""
    from friday.amizone.sync import get
    store = get(core).store
    a = next((x for x in store.assignments(include_gone=True) if x["id"] == aid), None)
    if a is None:
        return {"ok": False, "error": "no such assignment"}
    if aid not in ungraded(store):
        return {"ok": False, "error": "this assignment isn't marked ungraded, so Friday won't draft it"}
    from friday.tools.base import untrusted
    known = f"Course: {a['code']}\nTitle: {a['title']}\nBrief:\n{brief or '(only the title is known)'}"
    prompt = ("Write a first draft for this university assignment, to be reviewed and rewritten by the student. Plain "
              "paragraphs, no headings markup, about 400 words. Say clearly where the student must add their own "
              "work.\n" + untrusted(known[:12000], "Amizone assignment"))
    text = (write or (lambda p: _write(core, p)))(prompt)
    if not text.strip():
        return {"ok": False, "error": "the brain gave no draft"}
    path = write_docx(path_for(core.paths.fridaydata, a["code"], a["title"]), f"{a['code']}: {a['title']}",
                      [p.strip() for p in text.split("\n")])
    core.audit.log("amizone_draft", {"assignment": aid, "path": str(path)}, "-", "auto", "draft written",
                   origin="user")
    return {"ok": True, "path": str(path)}


def _write(core: "Friday", prompt: str) -> str:
    from friday.core import Task
    task = Task(text=prompt, channel="system", flags={"no_tools": True, "no_route": True, "complex": True})
    res = core.brains["claude"].run(task)
    return res.text if res.ok else ""
