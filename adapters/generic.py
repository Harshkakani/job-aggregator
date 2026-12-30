"""Fallbacks for careers pages without a known ATS: JSON-LD, sitemap/RSS, HTML, then a headless browser."""
from __future__ import annotations

import json
import re
from urllib.parse import unquote, urldefrag, urljoin, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup

from core.http import Blocked, FetchError, HttpStatus, RobotsDisallowed, registrable_domain
from core.models import Company, FetchResult, Job
from detect.crawl import DEEP_HREF, career_links
from detect.fingerprints import find_ats
from normalize import clean_text, extract_experience, is_relevant, locate, parse_date
from .base import REGISTRY, Adapter, Context, join_places, register

JOB_PATH = re.compile(r"/(job|jobs|career|careers|vacanc\w+|opening\w*|position\w*|opportunit\w+|current-openings?|job-?description\w*|jobdetails?|job-details?|apply-job|join-us)/[^/?#]{4,}|/\w*(job-?detail|career-?s?detail|job-?description|vacancy-?detail)\w*(\.\w+)?/?$", re.I)
NOT_JOB = re.compile(r"/(category|categories|tag|page|author|feed|blog|news|life|culture|benefits|faq|team|people|search|login|privacy|departments?|locations?|students?|graduates?)(/|$)"
                     r"|\.(pdf|jpe?g|png|docx?)$", re.I)
NOT_LISTING = re.compile(r"/(blog|news|media/news|perspectives|insights?|podcast|products?|solution|investment-advisory|strategies|investing)/|\.(jpe?g|png|pdf)(\?|$)", re.I)
MAX_DETAIL = 25


class NoCareersPage(FetchError):
    kind = "no careers page"


# -- (a) JobPosting JSON-LD ----------------------------------------------------------
def job_postings(page: str) -> list[dict]:
    out = []

    def walk(node):
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                out.append(node)
            else:
                for key in ("@graph", "itemListElement", "item", "mainEntity"):
                    if key in node:
                        walk(node[key])
    for block in re.findall(r'(?is)<script[^>]+application/ld\+json[^>]*>(.*?)</script>', page):
        text = re.sub(r"^\s*(<!--|//<!\[CDATA\[)|(-->|//\]\]>)\s*$", "", block.strip())
        try:
            walk(json.loads(text, strict=False))
        except ValueError:
            continue
    return out


def _place(value) -> str:
    places = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, str):
            places.append(item)
        elif isinstance(item, dict):
            addr = item.get("address") or item
            if isinstance(addr, str):
                places.append(addr)
            else:
                bits = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry") or item.get("name")]
                places.append(", ".join(str(b.get("name") if isinstance(b, dict) else b) for b in bits if b))
    return join_places(places)


def posting_to_job(adapter: Adapter, company: Company, item: dict, page_url: str) -> Job | None:
    title = clean_text(item.get("title") or item.get("name"))
    if not title:
        return None
    ident = item.get("identifier")
    ident = ident.get("value") if isinstance(ident, dict) else ident
    place = _place(item.get("jobLocation") or "")
    if item.get("jobLocationType") == "TELECOMMUTE":
        place = f"Remote ({_place(item.get('applicantLocationRequirements') or '') or place or 'unspecified'})"
    url = item.get("url") if str(item.get("url") or "").startswith("http") else page_url
    job = adapter.job(company, title, url, location=place, job_id=ident if isinstance(ident, (str, int)) else "", posted=item.get("datePosted"),
                      description=str(item.get("description") or ""), scope=urlsplit(page_url).hostname)
    need = item.get("experienceRequirements")
    if isinstance(need, dict) and str(need.get("monthsOfExperience") or "").replace(".", "").isdigit():
        job.experience = f"{float(need['monthsOfExperience']) / 12:g} years"
    elif isinstance(need, str):
        job.experience = clean_text(need)[:60]
    return job


# -- (b) sitemap / RSS ----------------------------------------------------------------
def sitemap_entries(xml: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ([(job url, lastmod)], [child sitemaps])."""
    # Split first: one pattern over a multi-megabyte sitemap backtracks for minutes.
    def tag(block: str, name: str) -> str:
        start = block.find(f"<{name}>")
        end = block.find(f"</{name}>", start)
        return clean_text(re.sub(r"<!\[CDATA\[|\]\]>", "", block[start + len(name) + 2:end])) if 0 <= start < end else ""
    locs = [(tag(b, "loc"), tag(b, "lastmod")) for b in xml.split("<url>")[1:]]
    children = [tag(b, "loc") for b in xml.split("<sitemap>")[1:]]
    return [x for x in locs if x[0]], [c for c in children if c]


def slug_title(url: str) -> str:
    parts = [p for p in unquote(urlsplit(url).path).split("/") if p]
    parts = [p for p in parts if re.search(r"[A-Za-z]{3}", p)] or parts
    return re.sub(r"\.(html?|aspx|php)$", "", re.sub(r"[-_+]+", " ", parts[-1])) if parts else ""


def city_in_path(url: str) -> str:
    """Some sites use /job/<city>/<title>/<id>."""
    m = re.search(r"/jobs?/([a-z][a-z-]{2,30})/[^/]*-[^/]*/[\w-]*\d[\w-]*/?$", urlsplit(url).path, re.I)
    return m[1].replace("-", " ").title() if m else ""


async def sitemap_jobs(ctx: Context, company: Company, url: str, label: str) -> FetchResult:
    """List jobs from a sitemap. The URL slug is used to pick candidates, and each candidate page is then read once."""
    xml = (await ctx.http.get(url)).text
    entries, children = sitemap_entries(xml)
    for child in [c for c in children if re.search(r"job|career|vacanc|opening|position", c, re.I)][:5] or children[:2]:
        entries += sitemap_entries((await ctx.http.get(child)).text)[0]
    jobs_only = [(u, d) for u, d in entries if JOB_PATH.search(urlsplit(u).path) and not NOT_JOB.search(urlsplit(u).path)]
    adapter = GenericPage()
    adapter.name = label
    picked = [(u, d) for u, d in jobs_only if is_relevant(slug_title(u), company.category)]
    here = [(u, d) for u, d in picked if locate(slug_title(u), "GL").keep] if label == "successfactors" else picked
    out = []
    if len({str(d)[:10] for _, d in jobs_only}) == 1 and len(jobs_only) > 5:
        here = [(u, "") for u, _ in here]  # every page has today's date: that is the sitemap build, not the posting date
    for link, when in here[:MAX_DETAIL * 6]:
        m = re.search(r"/(\d{5,})/?$", link)
        # SuccessFactors slugs start with the city: /job/Mumbai-Senior-Analyst-MH/123/
        place = locate(slug_title(link), "GL").city if label == "successfactors" else city_in_path(link)
        out.append(adapter.job(company, slug_title(link).title(), link, location=place, job_id=m.group(1) if m else "", posted=when,
                               scope=urlsplit(link).hostname, from_slug=True))
    return FetchResult(out, len(here) <= MAX_DETAIL * 6, len(jobs_only), adapter=label if label == "successfactors" else "sitemap")


def rss_jobs(adapter: Adapter, company: Company, xml: str, base: str) -> list[Job]:
    try:
        root = ElementTree.fromstring(xml.encode())
    except ElementTree.ParseError:
        return []
    out = []
    for item in root.iter("item"):
        link = item.findtext("link") or ""
        if link:
            out.append(adapter.job(company, item.findtext("title"), urljoin(base, link), location=item.findtext("location") or "",
                                   posted=(item.findtext("pubDate") or "")[5:16], description=item.findtext("description") or "", scope=urlsplit(base).hostname))
    return out


# -- (c) HTML -------------------------------------------------------------------------
_GENERIC_TEXT = re.compile(r"^(apply( now| here| online)?|view( job| details| more| all.*| (and|&) apply)?|read more|know more|learn more|details|more|click here|submit.*|share|download.*|see (all|more).*"
                           r"|open positions?|current openings?|careers?|jobs?|join us|home|contact.*|back.*|next|previous|\d+)\W*$", re.I)
_PLACE_CLASS = re.compile(r"location|city|place|office", re.I)
_HEADING = ["h1", "h2", "h3", "h4", "h5", "h6", "strong", "b", "button", "summary", "dt"]
_CLASS_TITLE = re.compile(r"(job|position|opening|career|vacancy|role|accordion|card)[-_]?\w*(title|name|head|heading|header|btn|button)|^title$|panel-title", re.I)


def html_jobs(adapter: Adapter, company: Company, page: str, base: str) -> list[Job]:
    """Find job titles in a page: links to job pages first, then headings/accordions that read like finance job titles."""
    soup = BeautifulSoup(page, "lxml")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "select"]):
        tag.decompose()
    for tag in soup("form"):  # drop application forms, but not the page-wide form of ASP.NET sites
        if not tag.decomposed and len(tag.find_all("a", href=True)) < 5:
            tag.decompose()
    host, out, seen = urlsplit(base).hostname, [], set()

    def near(node) -> tuple[str, str]:
        """Location and surrounding text from the smallest block holding just this job."""
        block = node
        for _ in range(4):
            if block.parent is None or block.parent.name in ("body", "main", "html", "tbody", "ul", "ol") or len(block.parent.get_text(" ")) > 6000:
                break
            block = block.parent
            if len(clean_text(block.get_text(" "))) > 120:
                break
        tag = block.find(class_=_PLACE_CLASS)
        place = clean_text(tag.get_text(" "))[:120] if tag else ""
        text = clean_text(block.get_text(" "))
        if not place:
            m = re.search(r"(?:location|place of posting|based (?:in|at|out of))\s*[:\-–]?\s*([^|\n]{3,60})", text, re.I)
            place = re.split(r"(?i)\s*(experience|qualification|compensation|salary|job type|department|apply|posted|openings?|\()", m.group(1))[0].strip(" -:|,") if m else ""
            if place and not locate(place, "GL").city:
                place = ""
        if not place:
            loc = locate(text[:600], "GL")
            place = loc.city if loc.keep and loc.city not in ("", "Remote") else ""
        return place, text

    def add(title: str, url: str, node) -> None:
        title = clean_text(re.sub(r"(?i)\s*(apply now|view details|read more|know more)\s*$", "", title)).strip(" -–|:•")
        key = title.lower()
        if not 4 <= len(title) <= 110 or key in seen or _GENERIC_TEXT.match(title):
            return
        if not _ROLE.search(title) and (len(title.split()) > 7 or _PROSE.search(title)):
            return  # a headline, not a job title
        seen.add(key)
        place, text = near(node)
        job = adapter.job(company, title, url, location=place, scope=host)
        job.experience = extract_experience(text[:4000])
        out.append(job)

    for link in soup.find_all("a", href=True):
        url = urldefrag(urljoin(base, link["href"]))[0]
        path = urlsplit(url).path
        if not url.startswith("http") or url.rstrip("/") == base.rstrip("/") or NOT_JOB.search(path):
            continue
        if not JOB_PATH.search(path) and not re.search(r"job|vacan|opening|position", urlsplit(url).query, re.I):
            continue
        heading = link.find(_HEADING[:6])
        title = clean_text((heading or link).get_text(" "))
        if _GENERIC_TEXT.match(title) or not title:
            block = link.find_parent(["li", "tr", "article"]) or link.parent.parent
            heading = block.find(_HEADING[:6]) if block else None
            title = clean_text(heading.get_text(" ")) if heading else slug_title(url).title()
        add(title, url, link)
    # Many small firms list openings as plain headings or accordions with no page of their own.
    for tag in soup.find_all(_HEADING) + soup.find_all(class_=_CLASS_TITLE) + soup.select("table td:first-child, table td:nth-child(2), tbody th, li > span:first-child"):
        title = clean_text(tag.get_text(" "))
        if 5 <= len(title) <= 90 and not _NOT_OPENING.search(title) and looks_like_title(title, company.category):
            add(title, base + "#" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"), tag)
    # Last: plain text that reads like a finance job title, on pages that talk about applying.
    if re.search(r"career|job|opening|opportunit|join|vacanc|work-with|people", base, re.I) and re.search(r"\b(apply|openings?|vacanc|positions?|resume|cv)\b", soup.get_text(" "), re.I):
        for text in soup.find_all(string=True):
            title = clean_text(text).strip(" -–|:•")
            if 8 <= len(title) <= 80 and len(title.split()) <= 9 and not _NOT_OPENING.search(title) and looks_like_title(title, company.category):
                add(title, base + "#" + re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"), text.parent)
    # Job descriptions offered as documents: "JD - Research Associate.pdf"
    for link in soup.find_all("a", href=re.compile(r"\.(pdf|docx?)(\?|$)", re.I)):
        title = re.sub(r"(?i)^\s*(jd|job description)\s*[-–:]*\s*", "", clean_text(link.get_text(" ")))
        if 5 <= len(title) <= 90 and looks_like_title(title, company.category):
            add(title, urljoin(base, link["href"]), link)
    return out


_ROLE = re.compile(r"\b(analysts?|associates?|manager|intern(ship)?|trainee|vice president|vp|avp|director|principal|head|lead|executive|officer|specialist|consultant|researcher|economist|strategist"
                   r"|partner|advis[oe]r|valuer|modell?er|dealer|trader|fellow)\b", re.I)
_PROSE = re.compile(r"\b(our|we|you|your|why|how|what|meet|about|welcome|join|insights?|report|awards?|services|solutions|testimonial|said|says|years? of)\b|[?!]|\.\s", re.I)
_NOT_OPENING = re.compile(r"\b(sebi|regn?|registration|registered|inh\d*|inp\d*|grievance|compliance|principal officer|nodal|investor relations|name of|coverage$|joined|founder|co-founder|ex-|formerly)\b|:\s*\S|\d{5}|@", re.I)
_PERSON = re.compile(r"^(mr|ms|mrs|dr)\.?\s", re.I)


def looks_like_title(text: str, category: str = "") -> bool:
    return bool(_ROLE.search(text) and not _PROSE.search(text) and not _PERSON.match(text) and is_relevant(text, category) and len(text.split()) >= 2)


# -- driver ---------------------------------------------------------------------------
@register
class GenericPage(Adapter):
    """Tries every fallback in order and keeps the first that finds jobs."""

    name = "generic"
    structured = False
    has_detail = True

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        url, tried = company.ats_url or company.careers_url, []
        try:
            page = await ctx.http.get(url)
        except HttpStatus as exc:
            tried.append(f"careers page: {exc}")
            page = await self._find_page(ctx, url, tried)
            if page is None:
                raise NoCareersPage(f"{url} no longer exists ({exc.args[0][:8]}) and the home page has no working careers link") from exc
        # (a) structured data
        jobs = [j for j in (posting_to_job(self, company, p, page.url) for p in job_postings(page.text)) if j]
        if jobs:
            return FetchResult(jobs, adapter="json-ld", tried=["JSON-LD"])
        tried.append("JSON-LD: none")
        # (b) sitemap and RSS
        root = "{0.scheme}://{0.netloc}".format(urlsplit(page.url))
        for candidate in self._feeds(page.text, page.url):
            try:
                feed = rss_jobs(self, company, (await ctx.http.get(candidate)).text, page.url)
                if feed:
                    return FetchResult(feed, adapter="rss", tried=tried + [f"RSS {candidate}"])
            except FetchError as exc:
                tried.append(f"RSS: {exc.kind}")
        rules = await ctx.http.robots_for(page.url)
        maps = list(rules.sitemaps)[:2] if rules else []
        found_map = None
        for candidate in maps or [root + "/sitemap.xml"]:
            try:
                found_map = await sitemap_jobs(ctx, company, candidate, "generic")
                break
            except FetchError as exc:
                tried.append(f"sitemap: {exc.kind}")
        # (c) HTML. Checked before accepting the sitemap, because old sitemaps often keep expired jobs.
        jobs = html_jobs(self, company, page.text, page.url)
        if jobs:
            return FetchResult(jobs, adapter="html", tried=tried + ["HTML"])
        if found_map and found_map.jobs:
            fresh = [j for j in found_map.jobs if not j.posted or not ctx.today or (ctx.today - j.posted).days < 120]
            if fresh:
                found_map.jobs, found_map.tried = fresh, tried + ["sitemap"]
                return found_map
        # The careers page often only links to the list of openings.
        browse = page.url
        for link in career_links(page.text, page.url):
            if NOT_LISTING.search(link):
                continue
            if DEEP_HREF.search(link) and link.rstrip("/") != page.url.rstrip("/") and registrable_domain(link) == registrable_domain(page.url):
                browse = link
                try:
                    deeper = await ctx.http.get(link)
                except FetchError as exc:
                    tried.append(f"{link}: {exc.kind}")
                    browse = page.url
                    break
                jobs = [j for j in (posting_to_job(self, company, p, deeper.url) for p in job_postings(deeper.text)) if j] or html_jobs(self, company, deeper.text, deeper.url)
                if jobs:
                    return FetchResult(jobs, adapter="html", tried=tried + [f"HTML {deeper.url}"])
                break
        tried += ["sitemap: no matching job pages", "HTML: no job titles"]
        # (d) headless browser: run by the pipeline in its own queue, so slow pages cannot hold up the rest
        return FetchResult([], adapter="html", tried=tried, needs_browser=browse)

    async def fetch_browser(self, ctx: Context, company: Company, url: str, tried: list[str]) -> FetchResult:
        view = await ctx.browser.render(url, timeout=40)
        jobs = [j for j in (posting_to_job(self, company, p, view.url) for p in job_postings(view.html)) if j]
        jobs = jobs or json_jobs(self, company, view.json, view.url) or html_jobs(self, company, view.html, view.url)
        if not jobs:  # the finished page may reveal a careers system that the raw HTML did not
            for ats, ats_url in find_ats(view.html, view.url):
                if ats_url and ats in REGISTRY and ats not in ("generic", "getro", "consider") and not registrable_domain(ats_url) == registrable_domain(company.ats_url or "https://none.invalid"):
                    try:
                        found = await REGISTRY[ats].fetch(ctx, Company(**{**company.__dict__, "ats": ats, "ats_url": ats_url}))
                    except (FetchError, KeyError, TypeError, ValueError, AttributeError) as exc:
                        tried = tried + [f"{ats} {ats_url}: {type(exc).__name__}"]
                        continue
                    found.adapter, found.tried, found.note = ats, tried + [f"Playwright found {ats}"], f"{ats} board found by the browser: {ats_url}"
                    return found
        return FetchResult(jobs, adapter="playwright", tried=tried + ["Playwright" if jobs else "Playwright: no job titles"])

    @staticmethod
    async def _find_page(ctx: Context, url: str, tried: list[str]):
        """The careers link is dead: look for the current one on the home page."""
        root = "{0.scheme}://{0.netloc}/".format(urlsplit(url))
        try:
            home = await ctx.http.get(root)
        except FetchError as exc:
            tried.append(f"home page: {exc.kind}")
            return None
        for link in career_links(home.text, home.url)[:3]:
            if link.rstrip("/") != url.rstrip("/"):
                try:
                    return await ctx.http.get(link)
                except FetchError as exc:
                    tried.append(f"{link}: {exc.kind}")
        tried.append("home page: no careers link")
        return None

    @staticmethod
    def _feeds(page: str, base: str) -> list[str]:
        links = re.findall(r'(?i)<link[^>]+type="application/rss\+xml"[^>]+href="([^"]+)"', page)
        return [urljoin(base, u) for u in links if re.search(r"job|career|vacanc|opening", u, re.I)][:2]

    async def detail(self, ctx: Context, job: Job) -> None:
        if "#" in job.url and not job.detail.get("from_slug"):
            return
        page = await ctx.http.get(job.url)
        items = job_postings(page.text)
        if items:
            info = posting_to_job(self, Company(job.company), items[0], job.url)
            if info:
                job.title = info.title if job.detail.get("from_slug") else job.title
                job.location, job.posted = info.location or job.location, info.posted or job.posted
                job.description, job.experience = info.description, info.experience or job.experience
                return
        soup = BeautifulSoup(page.text, "lxml")
        head = soup.find("h1")
        if job.detail.get("from_slug") and head and 4 < len(clean_text(head.get_text(" "))) < 120:
            job.title = clean_text(head.get_text(" "))
        for tag in soup(["script", "style", "nav", "header", "footer"]):
            tag.decompose()
        job.description = soup.get_text(" ")[:20000]
        if not job.location:
            loc = locate(clean_text(job.description)[:1500], "GL")
            job.location = loc.city if loc.keep and loc.city != "Remote" else ""


_TITLE_KEYS = ("jobTitle", "job_title", "title", "positionTitle", "position", "designation", "name", "Title", "JobTitle", "jobName", "role")
_PLACE_KEYS = ("location", "locations", "jobLocation", "job_location", "city", "Location", "City", "locationName", "work_location", "country")
_URL_KEYS = ("url", "jobUrl", "applyUrl", "apply_url", "link", "absolute_url", "hostedUrl", "slug")
_ID_KEYS = ("jobId", "job_id", "id", "_id", "requisitionId", "reqId", "jobCode", "ID", "Id", "slug")
_DATE_KEYS = ("postedDate", "datePosted", "posted_date", "publishedAt", "published_at", "createdAt", "created_at", "postedOn", "date")
_TEXT_KEYS = ("description", "jobDescription", "job_description", "content", "details")
_EXP_KEYS = ("experience", "Experience", "workExperience", "work_experience", "exp", "experienceRequired")


def json_jobs(adapter: Adapter, company: Company, payloads: list, base: str) -> list[Job]:
    """Read job lists out of whatever JSON a careers page loaded."""
    best: list[Job] = []

    def pick(item: dict, keys) -> str:
        for key in keys:
            value = item.get(key)
            if isinstance(value, dict):
                value = value.get("name") or value.get("label") or value.get("title") or value.get("rendered") or value.get("city")
            if isinstance(value, list):
                value = join_places(v.get("name") or v.get("city") or v.get("label") if isinstance(v, dict) else v for v in value)
            if value not in (None, "", []):
                return str(value)
        return ""

    def walk(node, depth=0):
        nonlocal best
        if depth > 7:
            return
        if isinstance(node, list):
            rows = [x for x in node if isinstance(x, dict)]
            titled = [x for x in rows if _ROLE.search(pick(x, _TITLE_KEYS))]
            keys = set().union(*(x.keys() for x in rows[:5])) if rows else set()
            if titled and len(titled) >= max(1, len(rows) // 3) and (keys & set(_PLACE_KEYS + _TEXT_KEYS + _EXP_KEYS)):
                jobs = []
                for x in rows:
                    link = pick(x, _URL_KEYS)
                    ident = pick(x, _ID_KEYS)
                    url = link if link.startswith("http") else urljoin(base, link) if link.startswith("/") else f"{base.split('#')[0]}#job={ident}"
                    job = adapter.job(company, pick(x, _TITLE_KEYS), url, location=pick(x, _PLACE_KEYS), job_id=ident, posted=pick(x, _DATE_KEYS),
                                      description=pick(x, _TEXT_KEYS), scope=urlsplit(base).hostname)
                    job.experience = clean_text(pick(x, _EXP_KEYS))[:60]
                    jobs.append(job)
                if len(jobs) > len(best):
                    best = jobs
            for x in node[:200]:
                walk(x, depth + 1)
        elif isinstance(node, dict):
            for x in node.values():
                if isinstance(x, (dict, list)):
                    walk(x, depth + 1)
    for _, payload in payloads:
        walk(payload)
    return best
