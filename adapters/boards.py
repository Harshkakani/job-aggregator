"""Multi-company job boards. Each posting carries its own employer name."""
from __future__ import annotations

import base64
import json
import re
from urllib.parse import urljoin

from core.http import Blocked, FetchError, HttpStatus
from core.models import Company, FetchResult, Job
from normalize import clean_text, extract_experience, parse_date
from .base import Adapter, Context, join_places, register
from .generic import job_postings, posting_to_job, sitemap_entries
from .html_boards import next_data, soup_of, text_of
from .json_boards import host_of

QUERIES = ("investment", "valuation", "equity research", "research analyst", "M&A", "private equity", "venture capital", "corporate development", "credit analyst", "portfolio")


def on_board(adapter: Adapter, board: Company, employer: str, *args, **kw) -> Job:
    job = adapter.job(board, *args, **kw)
    job.company = clean_text(employer) or board.name
    job.region = "GL"           # portfolio companies can be anywhere
    job.company_category = ""   # the board's own category says nothing about the employer
    return job


@register
class Getro(Adapter):
    """Getro portfolio boards. Reads the server-rendered page only; Getro's API is disallowed by robots.txt."""

    name = "getro"

    def parse(self, board: Company, page: str, host: str) -> tuple[list[Job], int]:
        block = next_data(page)["props"]["pageProps"]["initialState"]["jobs"]
        out = []
        for item in block.get("found") or []:
            places = item.get("locations") or item.get("searchableLocations") or []
            if item.get("workMode") == "remote":
                places = [f"Remote ({p})" for p in places] or ["Remote"]
            org = item.get("organization") or {}
            out.append(on_board(self, board, org.get("name"), item.get("title"),
                                f"https://{host}/companies/{org.get('slug')}/jobs/{item.get('slug')}#content", location=join_places(places),
                                job_id=item["id"], posted=item.get("createdAt"), scope=host))
        return out, block.get("total") or 0

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host, jobs, total = host_of(company.ats_url), {}, 0
        for place in ("India", "Singapore", "United Arab Emirates"):
            for query in QUERIES[:6] if place != "India" else QUERIES:
                flt = base64.b64encode(json.dumps({"q": query, "searchable_locations": [place]}, separators=(",", ":")).encode()).decode()
                batch, count = self.parse(company, (await ctx.http.get(f"https://{host}/jobs", params={"filter": flt})).text, host)
                total = max(total, count)
                jobs.update({j.job_id: j for j in batch})
                if count <= 20:
                    break  # everything for this place already fits on one page
        return FetchResult(list(jobs.values()), False, total or len(jobs), note="top matches per search term")


@register
class Consider(Adapter):
    """Consider portfolio boards, using the search call the page itself makes."""

    name = "consider"

    def parse(self, board: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("jobs") or []:
            places = item.get("locations") or [p.get("label") for p in item.get("normalizedLocations") or []]
            if item.get("remote"):
                places = [f"Remote ({p})" for p in places] or ["Remote"]
            url = item.get("applyUrl") or item.get("url") or f"https://{host}/jobs"
            job = on_board(self, board, item.get("companyName"), item.get("title"), url, location=join_places(places),
                           job_id=item.get("jobId") or item.get("id") or url, posted=item.get("timeStamp") or item.get("postedAt"), scope=host)
            low, high = item.get("minYearsExp"), item.get("maxYearsExp")
            if low is not None:
                job.experience = f"{low}-{high} years" if high else f"{low}+ years"
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        page = (await ctx.http.get(f"https://{host}/jobs")).text
        board = re.search(r'"board"\s*:\s*(\{"id":"[^"]+","isParent":(?:true|false)\})', page)
        token = re.search(r'csrfToken"\s*:\s*"([^"]+)"', page)
        if not board or not token:
            raise FetchError("Consider board settings not found on page")
        jobs, complete, everything = {}, True, 0
        for place in ("India", "Singapore", "United Arab Emirates"):
            meta, seen = {"size": 100}, 0
            for _ in range(25):
                data = await ctx.http.post_json(f"https://{host}/api-boards/search-jobs", {
                    "meta": meta, "board": json.loads(board.group(1)), "query": {"promoteFeatured": False, "locations": [place]}},
                    headers={"x-csrf-token": token.group(1)})
                batch = self.parse(company, data, host)
                jobs.update({j.uid: j for j in batch})
                seen += len(batch)
                total = data.get("total") or 0
                meta = {"size": 100, "sequence": (data.get("meta") or {}).get("sequence")}
                if not batch or seen >= total or not meta["sequence"]:
                    break
            else:
                complete = False
            everything += total
        return FetchResult(list(jobs.values()), complete, everything)


@register
class QuintEdge(Adapter):
    name = "quintedge"
    has_detail = True
    ROOT = "https://jobs.quintedge.com"

    def parse(self, board: Company, page: str) -> list[Job]:
        out = []
        for block in re.findall(r"(?is)<script[^>]+ld\+json[^>]*>(.*?)</script>", page):
            try:
                data = json.loads(block)
            except ValueError:
                continue
            if data.get("@type") != "ItemList":
                continue
            for item in data.get("itemListElement") or []:
                title, sep, employer = clean_text(item.get("name")).rpartition(" at ")
                if sep and "/jobs/" in item.get("url", ""):
                    job = on_board(self, board, employer, title, item["url"], job_id=item["url"].rsplit("-", 1)[-1], scope="quintedge")
                    job.region = "IN"
                    out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        urls = [u for u, _ in sitemap_entries((await ctx.http.get(f"{self.ROOT}/sitemap.xml")).text)[0]]
        lists = [u for u in urls if re.search(r"/jobs/(category|in)/", u)]
        lists.sort(key=lambda u: ("/category/" not in u, u.count("/")))
        jobs = {}
        for url in lists[:20] if ctx.incremental else lists[:110]:
            place = re.search(r"/jobs/in/([a-z-]+)", url)
            for job in self.parse(company, (await ctx.http.get(url)).text):
                if place and not job.location:
                    job.location = place.group(1).title()
                known = jobs.get(job.url)
                if not known or (job.location and not known.location):
                    jobs[job.url] = job
        # The sitemap lists every open job, so it decides which known rows are still open.
        open_urls = [u for u in urls if re.search(r"/jobs/[^/]+-[a-z0-9]{6}$", u)]
        return FetchResult(list(jobs.values()), True, len(open_urls), alive=open_urls)

    async def detail(self, ctx: Context, job: Job) -> None:
        for item in job_postings((await ctx.http.get(job.url)).text):
            info = posting_to_job(self, Company(job.company), item, job.url)
            if info:
                job.location, job.posted = info.location or job.location, info.posted or job.posted
                job.description, job.experience = info.description, info.experience
                org = item.get("hiringOrganization") or {}
                job.company = clean_text(org.get("name")) or job.company
            return


@register
class VCCareers(Adapter):
    """venturecapitalcareers.com. Its location pages answer bots with a challenge, so only the open listing page is read."""

    name = "vccareers"
    ROOT = "https://venturecapitalcareers.com"

    def parse(self, board: Company, page: str) -> list[Job]:
        out, seen = [], set()
        soup = soup_of(page)
        for link in soup.select("a[href*='/companies/'][href*='/jobs/']"):
            url = urljoin(self.ROOT, link["href"])
            title = text_of(link)
            if url in seen or not title:
                continue
            seen.add(url)
            card = link
            while card.parent is not None and len({a["href"] for a in card.parent.select("a[href*='/companies/'][href*='/jobs/']")}) == 1:
                card = card.parent
            firm = next((text_of(a) for a in card.select("a[href*='/companies/']") if "/jobs/" not in a["href"] and text_of(a)), "")
            place = next((text_of(a) for a in card.select("a[href*='/jobs/locations/']")), "")
            slug = url.split("/companies/")[1].split("/")[0]
            job = on_board(self, board, firm or slug.replace("-", " ").title(), title, url, location=place or text_of(card)[:300], job_id=url.split("/companies/")[1], scope="vcc")
            job.company_category = "VC funds"
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        jobs, note = {}, ""
        for path in ("/jobs",):
            for job in self.parse(company, (await ctx.http.get(self.ROOT + path)).text):
                jobs[job.url] = job
        return FetchResult(list(jobs.values()), False, note="listing page only; location pages are challenge-protected")


@register
class CFAInstitute(Adapter):
    """careers.cfainstitute.org (YM Careers). Its robots.txt asks for one request an hour, so a run reads one page: the India search."""

    name = "cfa"
    URL = "https://careers.cfainstitute.org/jobs/?location=India"
    MIN_SECONDS = 3600

    def parse(self, board: Company, page: str) -> list[Job]:
        out = []
        for card in soup_of(page).select(".job-card[data-job-id]"):
            ident = card["data-job-id"]
            head = card.select_one(".job-title")
            title = clean_text(head.get("title") or text_of(head)) if head else ""
            button = card.select_one("[data-job-descriptor]")
            rest = re.sub(r",\s*result \d+$", "", clean_text(button["data-job-descriptor"])) if button else ""
            rest = rest[len(title):] if rest.startswith(title) else rest
            employer = rest.removeprefix(" at ").strip().split(", ")[0]
            slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            if title:
                out.append(on_board(self, board, employer, title, f"https://careers.cfainstitute.org/job/{slug}/{ident}/",
                                    location=text_of(card.select_one(".meta-location")), job_id=ident, scope="cfa"))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        return FetchResult(self.parse(company, (await ctx.http.get(self.URL)).text), False, note="first page of the India search")
