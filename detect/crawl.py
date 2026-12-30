"""Find a company's real careers page and the ATS behind it."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

from core.http import FetchError, Http, HttpStatus, registrable_domain
from .fingerprints import find_ats, match_url

CAREER_TEXT = re.compile(
    r"\b(careers?|jobs?|join (us|our team|the team)|work (with|for|at) us|vacanc|current openings?|open (positions?|roles?)"
    r"|opportunit(y|ies)|we.?re hiring|life at|search jobs|view (all )?(jobs|openings|roles)|explore (jobs|roles|opportunit))", re.I)
CAREER_HREF = re.compile(r"career|/jobs?\b|join-?us|join-?our|work-?with|vacanc|current-?opening|open-?(positions|roles)|hiring|opportunit", re.I)
DEEP_HREF = re.compile(r"search|opening|opportunit|join-us|career-job|vacanc|positions|roles|/jobs?\b|(job|career)-?list|current|india|apply|experienced", re.I)
SKIP = re.compile(r"\.(pdf|docx?|jpe?g|png|svg|zip|mp4)(\?|$)|^(mailto|tel|javascript):|linkedin\.com|naukri\.com|iimjobs\.com"
                  r"|facebook\.com|twitter\.com|x\.com/|instagram\.com|youtube\.com|glassdoor|indeed\.", re.I)
GUESSES = ["/careers", "/career", "/careers/", "/about-us/careers", "/join-us", "/jobs"]


@dataclass
class Detection:
    careers_url: str = ""
    ats: str = ""
    ats_url: str = ""
    pages: dict[str, str] = field(default_factory=dict)
    tried: list[str] = field(default_factory=list)
    candidates: list[tuple[str, str]] = field(default_factory=list)
    error: str = ""


def career_links(page: str, base: str, pattern=CAREER_HREF) -> list[str]:
    soup = BeautifulSoup(page, "lxml")
    scored: dict[str, int] = {}
    home = registrable_domain(base)
    for tag in soup.find_all(["a", "iframe"]):
        href = (tag.get("href") or tag.get("src") or "").strip()
        if not href or href.startswith("#") or SKIP.search(href):
            continue
        url = urldefrag(urljoin(base, href))[0]
        if not url.startswith("http"):
            continue
        text = " ".join(tag.get_text(" ").split())[:80]
        score = 0
        if CAREER_TEXT.search(text):
            score += 3
        if pattern.search(urlsplit(url).path + " " + (urlsplit(url).hostname or "")):
            score += 2
        if score and tag.name == "iframe":
            score += 3
        if score and match_url(url):
            score += 5
        if score and registrable_domain(url) != home and not match_url(url):
            score -= 1
        if score > 0 and len(text) < 80:
            scored[url] = max(scored.get(url, 0), score)
    return [u for u, _ in sorted(scored.items(), key=lambda kv: -kv[1])]


async def detect(http: Http, url: str, max_pages: int = 7) -> Detection:
    out = Detection()
    direct = match_url(url)
    if direct:
        out.careers_url, (out.ats, out.ats_url) = url, direct
        out.candidates = [direct]
        return out
    parts = urlsplit(url)
    root = f"{parts.scheme}://{parts.netloc}/"
    queue = [url] + ([root] if parts.path not in ("", "/") else [])
    queued = set(queue)
    guessed = False
    while queue and len(out.pages) + len(out.tried) < max_pages + 6 and len(out.pages) < max_pages:
        target = queue.pop(0)
        # The home page is only a fallback for finding the careers link.
        if target == root and out.pages and out.careers_url:
            continue
        try:
            resp = await http.get(target)
        except FetchError as exc:
            out.tried.append(f"{target}: {exc.kind} ({str(exc)[:90]})")
            out.error = out.error or f"{exc.kind}: {exc}"
            if not queue and not guessed and isinstance(exc, HttpStatus):
                guessed = True
                queue += [urljoin(root, g) for g in GUESSES if urljoin(root, g) not in queued]
            continue
        out.pages[resp.url] = resp.text
        is_careers = bool(CAREER_HREF.search(resp.url)) or target == url and parts.path not in ("", "/")
        if is_careers and not out.careers_url:
            out.careers_url = resp.url
        found = find_ats(resp.text, resp.url)
        for item in found:
            if item not in out.candidates:
                out.candidates.append(item)
        strong = [c for c in out.candidates if c[0] not in ("notion", "consider", "getro")]
        if strong:
            out.ats, out.ats_url = strong[0]
            out.careers_url = out.careers_url or resp.url
            return out
        for link in career_links(resp.text, resp.url)[:6]:
            if link not in queued and link.rstrip("/") != resp.url.rstrip("/"):
                queued.add(link)
                if match_url(link):
                    out.candidates.append(match_url(link))
                    out.ats, out.ats_url = match_url(link)
                    out.careers_url = out.careers_url or resp.url
                    return out
                queue.insert(0, link) if DEEP_HREF.search(link) and is_careers else queue.append(link)
        if not queue and not guessed and not out.careers_url:
            guessed = True
            queue += [urljoin(root, g) for g in GUESSES if urljoin(root, g) not in queued]
    if out.candidates and not out.ats:
        out.ats, out.ats_url = out.candidates[0]
    return out
