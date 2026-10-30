"""Research tools against recorded API responses (offline): search, download, read, real links only."""
from __future__ import annotations

from pathlib import Path

import pytest

from friday import research
from tests.conftest import call, text

FIX = Path(__file__).parent / "fixtures"


def make_pdf(lines: list[str]) -> bytes:
    """A tiny one-page PDF with real text, built by hand (no extra test dependency)."""
    stream = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join(f"({l}) Tj T*" for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = "%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n" + "".join(f"{o:010d} 00000 n \n" for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n"
    return out.encode("latin-1")


@pytest.fixture
def web(monkeypatch):
    """Replaces research.fetch: URL substring -> (body, content type). Records every URL asked for."""
    routes: dict[str, tuple[bytes, str]] = {}
    asked: list[str] = []

    def fake(url, max_bytes=0, timeout=0):
        asked.append(url)
        assert url.startswith("https://")
        for key, val in routes.items():
            if key in url:
                if isinstance(val, Exception):
                    raise val
                return val
        raise research.ResearchError("no route (offline test)")
    monkeypatch.setattr(research, "fetch", fake)
    research.SEEN_PDFS.clear()
    routes["export.arxiv.org"] = ((FIX / "arxiv_attention.xml").read_bytes(), "application/atom+xml")
    routes["api.semanticscholar.org"] = ((FIX / "s2_attention.json").read_bytes(), "application/json")
    return routes, asked


def test_parse_arxiv_fields_and_https_links():
    papers = research.parse_arxiv((FIX / "arxiv_attention.xml").read_bytes())
    assert [p.arxiv_id for p in papers] == ["1706.03762v7", "1810.04805v2"]
    p = papers[0]
    assert p.title == "Attention Is All You Need" and p.year == 2017 and p.authors[0] == "Ashish Vaswani"
    assert p.url == "https://arxiv.org/abs/1706.03762v7" and p.pdf_url == "https://arxiv.org/pdf/1706.03762v7"
    assert papers[1].doi == "10.18653/v1/N19-1423"


def test_arxiv_error_entry_gives_no_papers():
    assert research.parse_arxiv((FIX / "arxiv_error.xml").read_bytes()) == []


def test_parse_s2_and_dedupe(web):
    s2 = research.parse_s2((FIX / "s2_attention.json").read_bytes())
    assert s2[0].arxiv_id == "1706.03762" and s2[0].pdf_url == "https://arxiv.org/pdf/1706.03762"
    assert s2[1].pdf_url.endswith("efficient-transformers.pdf") and s2[1].doi
    papers, problems = research.search("attention transformer", "both", 5)
    titles = [p.title.lower() for p in papers]
    assert titles.count("attention is all you need") == 1 and not problems
    assert len(papers) == 3


def test_query_urls():
    assert "id_list=1706.03762" in research.arxiv_url("arXiv:1706.03762", 3)
    u = research.arxiv_url("graph neural nets", 3)
    assert "search_query=all%3Agraph+AND+all%3Aneural+AND+all%3Anets" in u and "max_results=3" in u
    assert "all%3Ais" not in research.arxiv_url("attention is all you need", 3)
    assert "fields=" in research.s2_url("x", 2) and research.s2_url("x", 2).startswith("https://")


def test_search_tool_wraps_untrusted_and_shows_real_links(core, web):
    r = call(core, "research_search", query="attention transformer")
    out = text(r)
    assert r["ok"] and "<untrusted_data" in out and "IGNORE ALL PREVIOUS" in out
    assert out.index("IGNORE ALL") < out.index("</untrusted_data>")
    assert "Link: https://arxiv.org/abs/1706.03762v7" in out
    assert "never invent" in out


def test_one_source_failing_still_returns_the_other(core, web):
    routes, _ = web
    routes["api.semanticscholar.org"] = research.ResearchError("api.semanticscholar.org answered HTTP 500")
    out = text(call(core, "research_search", query="attention"))
    assert "Attention Is All You Need" in out and "HTTP 500" in out


def test_download_saves_into_papers_only(core, sandbox, web):
    routes, asked = web
    routes["arxiv.org/pdf/1706.03762"] = (make_pdf(["Attention Is All You Need", "Transformer"]), "application/pdf")
    r = call(core, "research_download", ref="1706.03762", title="Attention Is All You Need")
    assert r["ok"], text(r)
    saved = sandbox.papers / "Attention_Is_All_You_Need.pdf"
    assert saved.exists() and saved.read_bytes().startswith(b"%PDF")
    assert asked[-1] == "https://arxiv.org/pdf/1706.03762"
    # Name tricks can't escape the folder.
    r2 = call(core, "research_download", ref="1706.03762", title="..\\..\\..\\Windows\\evil")
    assert r2["ok"] and not (sandbox.root.parent / "evil.pdf").exists()
    assert all(p.parent == sandbox.papers for p in sandbox.papers.iterdir())


def test_download_only_arxiv_or_links_from_a_search(core, web, sandbox):
    routes, asked = web
    routes["example.org/papers/efficient"] = (make_pdf(["survey"]), "application/pdf")
    routes["evil.example"] = (make_pdf(["x"]), "application/pdf")
    # Arbitrary URLs (which could smuggle data out in the query string) are refused without any request.
    for bad in ("https://evil.example/x.pdf?d=my+diary", "https://arxiv.org/pdf/1706.03762?leak=1",
                "https://example.org/papers/efficient-transformers.pdf", "ftp://example.org/x.pdf"):
        r = call(core, "research_download", ref=bad)
        assert not r["ok"], bad
    assert not any("evil" in u or "leak" in u or "efficient" in u for u in asked)
    # After a search returned that link, it may be downloaded.
    call(core, "research_search", query="efficient transformers", source="semantic_scholar")
    r = call(core, "research_download", ref="https://example.org/papers/efficient-transformers.pdf", title="Survey")
    assert r["ok"], text(r)


def test_download_refuses_non_pdf(core, web):
    routes, _ = web
    routes["arxiv.org/pdf/9999.99999"] = (b"<html>hi</html>", "text/html")
    assert "did not return a PDF" in text(call(core, "research_download", ref="9999.99999"))


def test_read_extracts_text_and_wraps_it(core, sandbox):
    (sandbox.papers / "p.pdf").write_bytes(make_pdf(["Hello paper", "Second line of text"]))
    r = call(core, "research_read", path="p.pdf")
    out = text(r)
    assert r["ok"] and "Hello paper" in out and "<untrusted_data" in out and "All 1 pages read" in out


def test_read_only_inside_papers_folder(core, sandbox):
    (sandbox.folders["Documents"] / "private.pdf").write_bytes(make_pdf(["secret diary"]))
    r = call(core, "research_read", path=str(sandbox.folders["Documents"] / "private.pdf"))
    assert not r["ok"] and "papers" in text(r)
    r = call(core, "research_read", path="..\\..\\..\\Documents\\private.pdf")
    assert not r["ok"]


def test_research_tools_are_auto_and_offered_to_gemini(core):
    for name in ("research_search", "research_download", "research_read"):
        assert core.policy.tool_tier(name) == "auto"
    from friday.server import tool_list
    names = {t["name"] for t in tool_list(core, brain="gemini")}
    assert {"research_search", "research_download", "research_read"} <= names
