"""File tools. Reads stay in the read zones, changes stay in the write zones, all changes are confirm-tier."""
from __future__ import annotations

import fnmatch
import os
import shutil
import time
from datetime import datetime
from typing import TYPE_CHECKING

from friday import winshell
from friday.policy import PolicyDenied, norm, resolve
from friday.tools.base import B, I, S, Assessment, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday

TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".yaml", ".yml", ".xml", ".html", ".htm", ".css",
            ".js", ".ts", ".py", ".java", ".c", ".cpp", ".h", ".cs", ".go", ".rs", ".sql", ".ini",
            ".cfg", ".log", ".tex", ".bib", ".rtf", ".srt", ".ipynb"}


def _size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def _stamp(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M")


def extract_text(path: str, max_chars: int) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:
            raise ToolError("PDF reading is not installed yet") from e
        reader = PdfReader(path)
        out, total = [], 0
        for i, page in enumerate(reader.pages):
            t = page.extract_text() or ""
            out.append(f"[page {i + 1}]\n{t}")
            total += len(t)
            if total > max_chars:
                break
        text = "\n".join(out)
    elif ext in TEXT_EXT or os.path.getsize(path) < 200_000:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            text = f.read(max_chars + 1)
        if "\x00" in text[:2000]:
            raise ToolError("that looks like a binary file, not text")
    else:
        raise ToolError("Friday can only read text and PDF files")
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n…[truncated at {max_chars} characters]"
    return text


# ---- read-only tools (auto) ------------------------------------------------------------------
@tool("list_folder", "List the files and folders inside a folder in Friday's read zones "
      "(Documents, Downloads, Desktop).", {"path": S}, ["path"],
      assess=lambda a, c: (c.policy.check_read(a["path"]), Assessment())[1])
def list_folder(args: dict, core: "Friday"):
    p = core.policy.check_read(args["path"])
    if not os.path.isdir(p):
        raise ToolError("not a folder")
    rows = []
    with os.scandir(p) as it:
        for e in sorted(it, key=lambda e: (not e.is_dir(), e.name.lower())):
            if core.policy.denied_reason(norm(e.path)):
                continue
            try:
                st = e.stat()
            except OSError:
                continue
            rows.append(f"{e.name}/" if e.is_dir() else f"{e.name}  ({_size(st.st_size)}, {_stamp(st.st_mtime)})")
            if len(rows) >= 300:
                rows.append("…(more not shown)")
                break
    return f"{args['path']}:\n" + ("\n".join(rows) or "(empty)")


@tool("search_files", "Search file names in the read zones (or one folder). Supports wildcards like *.pdf.",
      {"query": S, "folder": S, "max_results": I}, ["query"])
def search_files(args: dict, core: "Friday"):
    q = args["query"].strip().lower()
    pattern = q if any(ch in q for ch in "*?[") else f"*{q}*"
    roots = [core.policy.check_read(args["folder"])] if args.get("folder") else list(core.policy.read_zones)
    limit = min(int(args.get("max_results") or 30), 100)
    found, deadline = [], time.time() + 8
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "$"))
                           and not core.policy.denied_reason(norm(os.path.join(dirpath, d)))]
            for name in dirnames + filenames:
                if fnmatch.fnmatch(name.lower(), pattern):
                    full = os.path.join(dirpath, name)
                    if not core.policy.denied_reason(norm(full)):
                        found.append(full + (os.sep if name in dirnames else ""))
                        if len(found) >= limit:
                            return "\n".join(found)
            if time.time() > deadline:
                found.append("…(search stopped after 8 seconds)")
                return "\n".join(found)
    return "\n".join(found) or "No matching files."


@tool("file_info", "Size, dates and type of a file in the read zones.", {"path": S}, ["path"])
def file_info(args: dict, core: "Friday"):
    p = core.policy.check_read(args["path"])
    st = os.stat(p)
    kind = "folder" if os.path.isdir(p) else (os.path.splitext(p)[1] or "file")
    return f"{args['path']}: {kind}, {_size(st.st_size)}, modified {_stamp(st.st_mtime)}, created {_stamp(st.st_ctime)}"


def _assess_read(args: dict, core: "Friday") -> Assessment:
    p = core.policy.check_read(args["path"])
    if not os.path.isfile(p):
        raise ToolError("file not found")
    if core.policy.prompt_ok(p):
        return Assessment()
    return Assessment(tier="confirm", title="Send a file's contents to the brain",
                      payload={"File": args["path"], "Size": _size(os.path.getsize(p)),
                               "Goes to": f"{core.brain_name.title()} (as part of the prompt)"})


@tool("read_file", "Read a text or PDF file and return its contents. Files outside Documents\\Friday "
      "need the user's approval first.", {"path": S, "max_chars": I}, ["path"], assess=_assess_read)
def read_file(args: dict, core: "Friday"):
    p = core.policy.check_read(args["path"])
    text = extract_text(p, min(int(args.get("max_chars") or 15000), 60000))
    return untrusted(text, f"file {args['path']}")


# ---- changes (confirm) ---------------------------------------------------------------------
def _assess_write(args: dict, core: "Friday") -> Assessment:
    core.policy.check_write(args["path"])
    content = args.get("content", "")
    return Assessment(tier="confirm", title="Write a file",
                      payload={"Write to": args["path"],
                               "Overwrite": "yes" if args.get("overwrite") else "no",
                               "Content": content if len(content) <= 4000 else content[:4000] + "…"})


@tool("write_file", "Create a text file in Downloads\\Friday or Documents\\Friday.",
      {"path": S, "content": S, "overwrite": B}, ["path", "content"], assess=_assess_write)
def write_file(args: dict, core: "Friday"):
    core.policy.check_write(args["path"])
    p = resolve(args["path"])
    if os.path.exists(p) and not args.get("overwrite"):
        raise ToolError("file already exists; set overwrite to replace it")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    core.policy.check_write(os.path.dirname(p))
    with open(p, "w", encoding="utf-8", newline="") as f:
        f.write(args["content"])
    return f"Saved {args['path']}"


@tool("make_folder", "Create a folder inside Downloads\\Friday or Documents\\Friday.", {"path": S}, ["path"],
      assess=lambda a, c: (c.policy.check_write(a["path"]),
                           Assessment(tier="confirm", title="Create a folder", payload={"Folder": a["path"]}))[1])
def make_folder(args: dict, core: "Friday"):
    core.policy.check_write(args["path"])
    p = resolve(args["path"])
    os.makedirs(p, exist_ok=True)
    return f"Created {args['path']}"


def _move_target(args: dict, core: "Friday") -> tuple[str, str]:
    """Checked with case-folded paths; returned with the real letter case for the move itself."""
    core.policy.check_read(args["src"])
    core.policy.check_write(args["dst"])
    src, dst = resolve(args["src"]), resolve(args["dst"])
    if os.path.isdir(dst):
        dst = os.path.join(dst, os.path.basename(src))
        core.policy.check_write(dst)
    return src, dst


def _assess_move(args: dict, core: "Friday") -> Assessment:
    src, dst = _move_target(args, core)
    if not os.path.exists(src):
        raise ToolError("source not found")
    return Assessment(tier="confirm", title="Move a file", payload={"From": args["src"], "To": dst})


@tool("move_file", "Move a file or folder from the read zones into Downloads\\Friday or Documents\\Friday "
      "(or between them). Can be undone.", {"src": S, "dst": S}, ["src", "dst"], assess=_assess_move)
def move_file(args: dict, core: "Friday"):
    src, dst = _move_target(args, core)
    if os.path.exists(dst):
        raise ToolError(f"{dst} already exists")
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    core.undo.record("move", src, dst)
    return f"Moved to {dst}"


def _rename_target(args: dict, core: "Friday") -> tuple[str, str]:
    name = args["new_name"].strip()
    if not name or any(ch in name for ch in '\\/:*?"<>|') or name in (".", ".."):
        raise PolicyDenied("new_name must be a plain file name")
    core.policy.check_write(args["path"])
    src = resolve(args["path"])
    dst = os.path.join(os.path.dirname(src), name)
    core.policy.check_write(dst)
    return src, dst


def _assess_rename(args: dict, core: "Friday") -> Assessment:
    src, dst = _rename_target(args, core)
    if not os.path.exists(src):
        raise ToolError("file not found")
    return Assessment(tier="confirm", title="Rename a file", payload={"File": args["path"], "New name": args["new_name"]})


@tool("rename_file", "Rename a file or folder inside the write zones. Can be undone.",
      {"path": S, "new_name": S}, ["path", "new_name"], assess=_assess_rename)
def rename_file(args: dict, core: "Friday"):
    src, dst = _rename_target(args, core)
    if os.path.exists(dst):
        raise ToolError("a file with that name already exists")
    os.rename(src, dst)
    core.undo.record("rename", src, dst)
    return f"Renamed to {os.path.basename(dst)}"


def _assess_recycle(args: dict, core: "Friday") -> Assessment:
    p = core.policy.check_read(args["path"])
    if not os.path.exists(p):
        raise ToolError("file not found")
    return Assessment(tier="confirm", title="Move to the Recycle Bin", payload={"File": args["path"]})


@tool("recycle_file", "Send a file or folder in the read zones to the Recycle Bin (never a permanent "
      "delete). Can be undone.", {"path": S}, ["path"], assess=_assess_recycle)
def recycle_file(args: dict, core: "Friday"):
    core.policy.check_read(args["path"])
    p = resolve(args["path"])
    winshell.recycle(p)
    core.undo.record("recycle", p)
    return f"Moved {args['path']} to the Recycle Bin"


def _assess_undo(args: dict, core: "Friday") -> Assessment:
    from friday.undo import describe
    entries = core.undo.peek(int(args.get("count") or 1))
    if not entries:
        raise ToolError("nothing to undo")
    return Assessment(tier="confirm", title=f"Undo {len(entries)} file action(s)",
                      payload={f"Step {i + 1}": describe(e) for i, e in enumerate(entries)})


@tool("undo", "Undo the last N file moves, renames or Recycle Bin actions.", {"count": I}, [],
      assess=_assess_undo)
def undo(args: dict, core: "Friday"):
    return "\n".join(core.undo.undo(int(args.get("count") or 1), core))
