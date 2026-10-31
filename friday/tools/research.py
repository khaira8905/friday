"""Research tools: search arXiv / Semantic Scholar, download PDFs to Downloads\\Friday\\papers, read them.

All three are auto-tier: they fetch public papers only, save only into the papers folder (a write zone,
checked by the policy) and read only from that folder. Paper text is wrapped as untrusted data.
"""
from __future__ import annotations

import os
from typing import TYPE_CHECKING

from friday import research
from friday.policy import PolicyDenied, norm
from friday.tools.base import I, S, Assessment, ToolError, tool, untrusted

if TYPE_CHECKING:
    from friday.core import Friday

CITE_NOTE = ("Cite only these papers, each with the link shown. If none fit, say so; never invent a paper, "
             "author, year or link.")


def _format(papers: list[research.Paper]) -> str:
    lines = []
    for i, p in enumerate(papers, 1):
        authors = ", ".join(p.authors[:4]) + (" et al." if len(p.authors) > 4 else "")
        meta = " · ".join(x for x in (str(p.year or ""), p.venue, f"{p.citations} citations"
                                       if p.citations is not None else "", p.source) if x)
        lines += [f"[{i}] {p.title}", f"    {authors}", f"    {meta}", f"    Link: {p.url}"]
        if p.pdf_url:
            lines.append(f"    PDF: {p.pdf_url}")
        if p.arxiv_id:
            lines.append(f"    arXiv id: {p.arxiv_id}")
        if p.abstract:
            a = p.abstract if len(p.abstract) <= 700 else p.abstract[:700] + "…"
            lines.append(f"    Abstract: {a}")
    return "\n".join(lines)


@tool("research_search", "Search academic papers on arXiv and Semantic Scholar. source: arxiv, semantic_scholar "
      "or both (default). Returns titles, authors, year, real links and abstracts.",
      {"query": S, "source": {"type": "string", "enum": ["both", "arxiv", "semantic_scholar"]}, "limit": I},
      ["query"])
def research_search(args: dict, core: "Friday"):
    query = (args.get("query") or "").strip()
    if not query:
        raise ToolError("empty query")
    papers, problems = research.search(query, args.get("source") or "both", args.get("limit") or 5)
    from friday.trust import trust
    trust(core).note_search_links([p.url for p in papers] + [p.pdf_url for p in papers])
    if not papers:
        msg = "No papers found." + (" Problems: " + "; ".join(problems) if problems else "")
        return msg
    body = untrusted(_format(papers), f"paper search results for '{query[:80]}'")
    note = f"\n{CITE_NOTE}"
    if problems:
        note += "\nSome sources failed: " + "; ".join(problems)
    return body + note


def _papers_dir(core: "Friday") -> str:
    d = core.paths.papers
    d.mkdir(parents=True, exist_ok=True)
    return core.policy.check_write(d)


def _assess_download(args: dict, core: "Friday") -> Assessment:
    try:
        url = research.pdf_link(args.get("ref") or "")
    except research.ResearchError as e:
        raise ToolError(str(e)) from None
    return Assessment(title="Download paper", payload={"from": url, "to": str(core.paths.papers)})


@tool("research_download", "Download a paper PDF into Downloads\\Friday\\papers. ref: an arXiv id (e.g. 1706.03762) "
      "or an https PDF link from research_search. title: used for the file name.",
      {"ref": S, "title": S}, ["ref"], assess=_assess_download)
def research_download(args: dict, core: "Friday"):
    url = research.pdf_link(args["ref"])
    folder = _papers_dir(core)
    name = research.safe_filename(args.get("title") or "", url.rsplit("/", 1)[-1])
    target = core.policy.check_write(os.path.join(folder, name))
    if os.path.exists(target):
        return f"Already downloaded: {target}\nSource: {url}"
    try:
        data = research.download_pdf(url)
    except research.ResearchError as e:
        raise ToolError(str(e)) from None
    tmp = target + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, target)
    return f"Saved {len(data) // 1024} KB to {target}\nSource: {url}"


def _paper_path(args: dict, core: "Friday") -> str:
    raw = (args.get("path") or "").strip()
    if not raw:
        raise ToolError("give the PDF's file name or full path in Downloads\\Friday\\papers")
    folder = _papers_dir(core)
    p = norm(raw if os.path.isabs(raw) else os.path.join(folder, raw))
    if not (p == folder or p.startswith(folder + "\\")):
        raise PolicyDenied("research_read only reads papers in Downloads\\Friday\\papers (use read_file elsewhere)")
    p = core.policy.check_read(p)
    if not os.path.isfile(p):
        raise ToolError(f"no such paper: {raw}")
    return p


def _assess_read(args: dict, core: "Friday") -> Assessment:
    _paper_path(args, core)
    return Assessment()


@tool("research_read", "Extract the text of a downloaded paper (PDF in Downloads\\Friday\\papers) for summarising. "
      "Long papers are cut; pass start_page to read further.",
      {"path": S, "start_page": I, "max_chars": I}, ["path"], assess=_assess_read)
def research_read(args: dict, core: "Friday"):
    p = _paper_path(args, core)
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as e:
        raise ToolError("PDF reading is not installed") from e
    limit = max(2000, min(int(args.get("max_chars") or 40000), 80000))
    start = max(1, int(args.get("start_page") or 1))
    try:
        reader = PdfReader(p)
        total = len(reader.pages)
        out, size, last = [], 0, start - 1
        for i in range(start - 1, total):
            t = reader.pages[i].extract_text() or ""
            out.append(f"[page {i + 1}]\n{t}")
            size += len(t)
            last = i + 1
            if size >= limit:
                break
    except (PdfReadError, ValueError, KeyError) as e:
        raise ToolError(f"could not read that PDF: {e}") from None
    text = "\n".join(out)[:limit]
    if not text.strip():
        return f"{os.path.basename(p)} has no extractable text (it may be scanned images)."
    more = f"\n(Read pages {start}-{last} of {total}. Call again with start_page={last + 1} for more.)" \
        if last < total else f"\n(All {total} pages read.)"
    return untrusted(text, f"paper {os.path.basename(p)}") + more
