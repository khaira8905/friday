"""Research APIs: arXiv (Atom feed) and Semantic Scholar (Graph API). Both free, no key.

Network access goes through `fetch()` only, so tests replace it with recorded responses.
Every paper carries the real link it came from; Friday never makes up a citation.
"""
from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, field

ARXIV_API = "https://export.arxiv.org/api/query"
S2_API = "https://api.semanticscholar.org/graph/v1/paper/search"
S2_FIELDS = "title,authors,year,abstract,url,externalIds,openAccessPdf,citationCount,venue"
USER_AGENT = "Friday/1.0 (personal research assistant; low volume)"
MAX_PDF_BYTES = 40 * 1024 * 1024
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
ARXIV_ID_RX = re.compile(r"^(?:arxiv:)?(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+(?:\.[A-Z]{2})?/\d{7}(?:v\d+)?)$", re.I)

STOPWORDS = set("a an the is are was were be of in on for to and or with by from at as it its this that these "
                "those all you your we our i me my need about into using use via how what which who why paper papers "
                "find search show get some any".split())

_last_call: dict[str, float] = {}
# PDF links that a search actually returned. research_download fetches only these (and arXiv), so the brain
# can't be steered into fetching an arbitrary URL that smuggles data out in its query string.
SEEN_PDFS: set[str] = set()
_rate_lock = threading.Lock()


class ResearchError(Exception):
    pass


@dataclass
class Paper:
    title: str
    authors: list[str]
    year: int | None
    abstract: str
    url: str                      # the paper's landing page (always a real link from the API)
    pdf_url: str = ""
    source: str = ""              # arxiv | semantic_scholar
    arxiv_id: str = ""
    doi: str = ""
    citations: int | None = None
    venue: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("extra")
        return {k: v for k, v in d.items() if v not in ("", None, [])}


def _throttle(host: str, gap: float) -> None:
    """arXiv asks for one request every 3 s; be polite to Semantic Scholar too."""
    with _rate_lock:
        wait = _last_call.get(host, 0) + gap - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_call[host] = time.time()


def fetch(url: str, max_bytes: int = 5 * 1024 * 1024, timeout: int = 30) -> tuple[bytes, str]:
    """GET a URL over https. Returns (body, content type). Replaced in tests."""
    if not url.startswith("https://"):
        raise ResearchError("only https links are fetched")
    host = urllib.parse.urlparse(url).hostname or ""
    _throttle(host, 3.0 if host.endswith("arxiv.org") else 1.0)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(max_bytes + 1)
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        if e.code == 429:
            raise ResearchError(f"{host} is rate-limiting requests; try again in a minute") from None
        raise ResearchError(f"{host} answered HTTP {e.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ResearchError(f"could not reach {host}: {e}") from None
    if len(body) > max_bytes:
        raise ResearchError(f"the file is larger than {max_bytes // (1024 * 1024)} MB")
    return body, ctype


# ---- arXiv ------------------------------------------------------------------------------------
def arxiv_url(query: str, limit: int) -> str:
    q = query.strip()
    if ARXIV_ID_RX.match(q):
        params = {"id_list": ARXIV_ID_RX.match(q).group(1)}
    else:
        words = [w for w in re.findall(r"[\w\-]+", q.lower()) if w not in STOPWORDS and len(w) > 1]
        terms = " AND ".join(f"all:{w}" for w in words[:8]) or "all:" + (q.split() or ["*"])[0]
        params = {"search_query": terms, "start": 0, "max_results": limit, "sortBy": "relevance"}
    return ARXIV_API + "?" + urllib.parse.urlencode(params)


def parse_arxiv(xml_bytes: bytes) -> list[Paper]:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise ResearchError(f"arXiv sent an unreadable answer: {e}") from None
    out = []
    for e in root.findall("a:entry", ATOM):
        abs_url = (e.findtext("a:id", "", ATOM) or "").strip()
        if "/abs/" not in abs_url:
            continue  # arXiv returns an "Error" entry for bad queries
        pdf = next((l.get("href", "") for l in e.findall("a:link", ATOM)
                    if l.get("title") == "pdf" or l.get("type") == "application/pdf"), "")
        aid = abs_url.rsplit("/abs/", 1)[-1]
        published = e.findtext("a:published", "", ATOM) or ""
        out.append(Paper(
            title=" ".join((e.findtext("a:title", "", ATOM) or "").split()),
            authors=[" ".join((a.findtext("a:name", "", ATOM) or "").split()) for a in e.findall("a:author", ATOM)],
            year=int(published[:4]) if published[:4].isdigit() else None,
            abstract=" ".join((e.findtext("a:summary", "", ATOM) or "").split()),
            url=abs_url.replace("http://", "https://"),
            pdf_url=(pdf or f"https://arxiv.org/pdf/{aid}").replace("http://", "https://"),
            source="arxiv", arxiv_id=aid,
            doi=e.findtext("arxiv:doi", "", ATOM) or ""))
    return out


def search_arxiv(query: str, limit: int = 5) -> list[Paper]:
    body, _ = fetch(arxiv_url(query, limit))
    return parse_arxiv(body)[:limit]


# ---- Semantic Scholar ---------------------------------------------------------------------------
def s2_url(query: str, limit: int) -> str:
    return S2_API + "?" + urllib.parse.urlencode({"query": query.strip()[:300], "limit": limit, "fields": S2_FIELDS})


def parse_s2(json_bytes: bytes) -> list[Paper]:
    try:
        data = json.loads(json_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ResearchError(f"Semantic Scholar sent an unreadable answer: {e}") from None
    out = []
    for p in data.get("data") or []:
        ids = p.get("externalIds") or {}
        url = p.get("url") or (f"https://www.semanticscholar.org/paper/{p['paperId']}" if p.get("paperId") else "")
        if not url or not p.get("title"):
            continue
        aid = ids.get("ArXiv") or ""
        pdf = (p.get("openAccessPdf") or {}).get("url") or (f"https://arxiv.org/pdf/{aid}" if aid else "")
        out.append(Paper(
            title=" ".join(p["title"].split()),
            authors=[a.get("name", "") for a in p.get("authors") or []],
            year=p.get("year"),
            abstract=" ".join((p.get("abstract") or "").split()),
            url=url, pdf_url=pdf, source="semantic_scholar", arxiv_id=aid, doi=ids.get("DOI") or "",
            citations=p.get("citationCount"), venue=p.get("venue") or ""))
    return out


def search_s2(query: str, limit: int = 5) -> list[Paper]:
    try:
        body, _ = fetch(s2_url(query, limit))
    except ResearchError as e:
        if "rate-limiting" not in str(e):
            raise
        time.sleep(3)   # the shared unauthenticated pool is often busy; one polite retry
        body, _ = fetch(s2_url(query, limit))
    return parse_s2(body)[:limit]


def search(query: str, source: str = "both", limit: int = 5) -> tuple[list[Paper], list[str]]:
    """Returns (papers, problems). One source failing doesn't stop the other."""
    limit = max(1, min(int(limit or 5), 20))
    papers: list[Paper] = []
    problems: list[str] = []
    for name, fn in (("arxiv", search_arxiv), ("semantic_scholar", search_s2)):
        if source not in ("both", name):
            continue
        try:
            papers += fn(query, limit)
        except ResearchError as e:
            problems.append(f"{name}: {e}")
    seen, unique = set(), []
    for p in papers:   # the same arXiv paper often comes back from both
        key = p.arxiv_id.split("v")[0] if p.arxiv_id else p.title.lower()
        if key not in seen:
            seen.add(key)
            unique.append(p)
    with _rate_lock:
        SEEN_PDFS.update(p.pdf_url.replace("http://", "https://") for p in unique if p.pdf_url)
    return unique, problems


# ---- PDFs ---------------------------------------------------------------------------------------
def pdf_link(ref: str) -> str:
    """An arXiv id or an https link to a PDF."""
    ref = ref.strip()
    m = ARXIV_ID_RX.match(ref)
    if m:
        return f"https://arxiv.org/pdf/{m.group(1)}"
    m = re.match(r"^https?://(?:www\.)?arxiv\.org/abs/(.+)$", ref)
    if m:
        return f"https://arxiv.org/pdf/{m.group(1)}"
    if ref.startswith("http://"):
        ref = "https://" + ref[7:]
    if not ref.startswith("https://"):
        raise ResearchError("give an arXiv id (like 1706.03762) or an https link to a PDF")
    host = urllib.parse.urlparse(ref).hostname or ""
    if host in ("arxiv.org", "export.arxiv.org") and urllib.parse.urlparse(ref).path.startswith("/pdf/")             and not urllib.parse.urlparse(ref).query:
        return ref
    with _rate_lock:
        if ref in SEEN_PDFS:
            return ref
    raise ResearchError("Friday only downloads arXiv PDFs or PDF links returned by research_search; "
                        "search for the paper first")


def safe_filename(title: str, fallback: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9 _\-.]+", "", title or "").strip().replace(" ", "_")[:80].strip("._")
    if not stem:
        stem = re.sub(r"[^A-Za-z0-9_\-.]+", "_", fallback)[-60:].strip("._") or "paper"
    return stem + ".pdf"


def download_pdf(url: str) -> bytes:
    body, ctype = fetch(url, max_bytes=MAX_PDF_BYTES, timeout=90)
    if not body.startswith(b"%PDF"):
        raise ResearchError(f"that link did not return a PDF (got {ctype or 'unknown type'})")
    return body
