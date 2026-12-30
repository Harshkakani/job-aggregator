"""ATS products whose public listing is an HTML page (sometimes with JSON embedded in it)."""
from __future__ import annotations

import asyncio
import html
import json
import re
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from core.http import FetchError
from core.models import Company, FetchResult, Job
from normalize import clean_text, is_relevant, locate, parse_date
from .base import Adapter, Context, join_places, register
from .json_boards import host_of, slug_of


def soup_of(text: str) -> BeautifulSoup:
    return BeautifulSoup(text, "lxml")


def text_of(node) -> str:
    return clean_text(node.get_text(" ")) if node else ""


def next_data(page: str) -> dict:
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise FetchError("embedded page data not found")
    return json.loads(m.group(1))


class DetailFromPage(Adapter):
    """Detail step shared by HTML boards: read JobPosting JSON-LD, else the page text."""

    has_detail = True

    async def detail(self, ctx: Context, job: Job) -> None:
        from .generic import job_postings
        page = (await ctx.http.get(job.url)).text
        for item in job_postings(page):
            job.description = item.get("description") or ""
            job.posted = parse_date(item.get("datePosted")) or job.posted
            break
        if not job.description:
            soup = soup_of(page)
            for tag in soup(["script", "style", "nav", "header", "footer"]):
                tag.decompose()
            job.description = soup.get_text(" ")[:20000]


@register
class Darwinbox(Adapter):
    name = "darwinbox"
    has_detail = True

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in (data.get("message") or {}).get("jobs") or []:
            places = item.get("tool_tip_locations") or [item.get("officelocation_show_arr") or item.get("officelocation_arr")]
            job = self.job(company, item.get("title") or item.get("designation_display_name"), f"https://{host}/ms/candidate/careers/{item['id']}",
                           location=join_places(places), job_id=item["id"], posted=item.get("job_posting_on") or item.get("created_on"), scope=host.split(".")[0])
            low, high = str(item.get("experience_from_num") or ""), str(item.get("experience_to_num") or "")
            if low or high:
                job.experience = f"{low}-{high} years" if low and high else f"{low or high}+ years"
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host, jobs, page = host_of(company.ats_url), [], 1
        while True:
            data = await ctx.http.get_json(f"https://{host}/ms/candidateapi/job?page={page}&limit=100")
            if not isinstance(data.get("message"), dict):
                raise FetchError(f"Darwinbox answered: {str(data)[:100]}")
            batch = self.parse(company, data, host)
            jobs += batch
            total = int(data["message"].get("jobscount") or 0)
            page += 1
            if not batch or len(jobs) >= total or page > 40:
                return FetchResult(jobs, len(jobs) >= total, total)

    async def detail(self, ctx: Context, job: Job) -> None:
        data = await ctx.http.get_json(f"https://{host_of(job.url)}/ms/candidateapi/job/{job.job_id}")
        items = (data.get("message") or {}).get("job") or []
        if items:
            job.description = html.unescape(items[0].get("jd") or "")
            job.experience = job.experience or clean_text(items[0].get("experience"))


@register
class RippleHire(Adapter):
    name = "ripplehire"

    def parse(self, company: Company, data: dict, host: str, token: str, source: str) -> list[Job]:
        out = []
        for item in data.get("jobVoList") or []:
            ident = item.get("jobSeq") or item.get("jobId")
            url = f"https://{host}/candidate/?token={token}&source={source}#detail/job/{ident}"
            job = self.job(company, item.get("jobTitle"), url, location=join_places(str(item.get("locations") or item.get("jobLocation") or "").split(",")),
                           job_id=ident, posted=item.get("jobPostDate") or item.get("postedDate") or item.get("createdDate"),
                           description=item.get("jobDesc") or item.get("jobDescription") or "", scope=host.split(".")[0])
            job.experience = clean_text(item.get("jobReqExp") or item.get("experience") or "")
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host, query = host_of(company.ats_url), parse_qs(urlsplit(company.ats_url).query)
        token, source = query.get("token", [""])[0], query.get("source", ["CAREERSITE"])[0]
        if not token:
            raise FetchError("RippleHire link has no careers-site token")
        jobs, page = [], 0
        while True:
            params = {"page": page, "search": "*:*", "token": token, "source": source, "pagesize": 100}
            data = (await ctx.http.request("POST", f"https://{host}/candidate/candidatejobsearch", headers={"Accept": "application/json"},
                                           data={"careerSiteUrlParams": json.dumps(params), "lang": "en"})).json()
            batch = self.parse(company, data, host, token, source)
            jobs += batch
            total = data.get("totalJobCount") or 0
            page += 1
            if not batch or len(jobs) >= total or page > 30:
                return FetchResult(jobs, len(jobs) >= total, total)


@register
class Zoho(Adapter):
    name = "zoho"
    has_detail = True

    async def detail(self, ctx: Context, job: Job) -> None:
        if not job.description:  # some boards leave it out of the list
            page = (await ctx.http.get(job.url)).text
            job.description = zoho_field(page, "Job_Description")
            job.experience = job.experience or clean_text(zoho_field(page, "Work_Experience"))

    def parse(self, company: Company, page: str, host: str, site: str) -> list[Job]:
        m = re.search(r'<input[^>]*value="([^"]*)"[^>]*id="jobs"', page) or re.search(r'<input[^>]*id="jobs"[^>]*value="([^"]*)"', page)
        if not m:
            raise FetchError("Zoho Recruit job data not found on page")
        out = []
        for item in json.loads(html.unescape(m.group(1))):
            if item.get("Publish") is False:
                continue
            title = item.get("Posting_Title") or item.get("Job_Opening_Name")
            place = ", ".join(filter(None, [item.get("City"), item.get("State"), item.get("Country")]))
            if item.get("Remote_Job"):
                place = f"Remote ({place})" if place else "Remote"
            job = self.job(company, title, f"https://{host}/jobs/{site}/{item['id']}/{quote(re.sub(r'[^A-Za-z0-9]+', '-', title or 'job').strip('-'))}?source=CareerSite",
                           location=place, job_id=item["id"], posted=item.get("Date_Opened"), description=item.get("Job_Description") or "", scope=host.split(".")[0])
            job.experience = clean_text(item.get("Work_Experience"))
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        path = [p for p in urlsplit(company.ats_url).path.split("/") if p]
        site = path[1] if len(path) > 1 and path[0] == "jobs" else "Careers"
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://{host}/jobs/{site}")).text, host, site))


def zoho_field(page: str, name: str) -> str:
    """One value from the escaped job record inside a Zoho job page."""
    m = re.search(rf'{name}\\x22:\\x22(.*?)(?<!\\)\\x22,\\x22', page, re.S)
    text = m.group(1) if m else ""
    for _ in range(3):
        text = re.sub(r"\\+x([0-9a-fA-F]{2})|\\+u([0-9a-fA-F]{4})", lambda k: chr(int(k[1] or k[2], 16)), text)
    return re.sub(r"\\+(.)", r"\1", text)


@register
class SuccessFactors(DetailFromPage):
    """SAP SuccessFactors career sites (the "Recruiting Marketing" front end on the employer's own domain)."""

    name = "successfactors"
    PAGE = 25

    def parse(self, company: Company, page: str, base: str) -> tuple[list[Job], int]:
        soup, out, seen = soup_of(page), [], set()
        for row in soup.select("tr.data-row, li.job-tile, div.job-tile"):
            link = row.select_one("a.jobTitle-link") or row.select_one("a[href*='/job/']")
            if not link or not text_of(link):
                continue
            url = urljoin(base, link["href"])
            if url in seen:
                continue
            seen.add(url)
            place = row.select_one(".jobLocation, [id*='location-value'], .section-field.location div")
            when = row.select_one(".jobDate, [id*='date-value']")
            m = re.search(r"/(\d{5,})/?$", urlsplit(url).path)
            out.append(self.job(company, text_of(link), url, location=text_of(place), job_id=m.group(1) if m else "", posted=text_of(when),
                                scope=urlsplit(base).hostname))
        m = re.search(r"(?:Results|results|Ergebnisse)\s*(?:<[^>]+>\s*)*[\d,.]+\s*(?:–|-|to)\s*[\d,.]+\s*(?:<[^>]+>\s*)*of\s*(?:<[^>]+>\s*)*([\d,.]+)", page)
        return out, int(re.sub(r"\D", "", m.group(1))) if m else 0

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        parts = urlsplit(company.ats_url)
        if re.search(r"successfactors|sapsf", parts.hostname or ""):
            raise FetchError("only a legacy SuccessFactors page is available, and its robots.txt disallows crawling")
        m = re.match(r"(.*?)/(?:search|go|content|job)\b", parts.path)
        root = f"{parts.scheme}://{parts.netloc}{m.group(1) if m else parts.path.rstrip('/')}"
        jobs, complete, everything = {}, True, 0
        for place in ("India", "Singapore", "United Arab Emirates"):
            start, ahead = 0, {}

            def read(offset: int) -> asyncio.Task:
                return asyncio.ensure_future(ctx.http.get(
                    f"{root}/search/?q=&locationsearch={quote(place)}&sortColumn=referencedate&sortDirection=desc&startrow={offset}"))
            while True:
                try:
                    page = await ahead.pop(start, None) if start in ahead else await read(start)
                except BaseException:
                    for task in ahead.values():
                        task.cancel()
                    raise
                batch, total = self.parse(company, page.text, page.url)
                if start == 0:
                    everything += total or len(batch)
                    if not batch and "searchResultsUnify" in page.text:
                        return await self._from_sitemap(ctx, company, root)
                fresh = [j for j in batch if j.url not in jobs]
                jobs.update({j.url: j for j in fresh})
                start += self.PAGE
                if not fresh or start >= total:
                    break
                if not ctx.incremental:  # these pages answer slowly; ask for the next few while waiting (still 1 request/second)
                    for offset in range(start, min(total, start + 5 * self.PAGE), self.PAGE):
                        ahead.setdefault(offset, None)
                        if ahead[offset] is None:
                            ahead[offset] = read(offset)
                old = batch[-1].posted and ctx.today and (ctx.today - batch[-1].posted).days > 2
                if start >= 3500 or (ctx.incremental and total > 100 and (old or (start >= 250 and not batch[-1].posted))):
                    complete = False
                    break
            for task in ahead.values():
                task.cancel()
        return FetchResult(list(jobs.values()), complete, everything)

    async def _from_sitemap(self, ctx: Context, company: Company, root: str) -> FetchResult:
        """Newer sites load results from an address robots.txt disallows. Their sitemap lists every job, so use that."""
        from .generic import sitemap_jobs
        return await sitemap_jobs(ctx, company, root + "/sitemap.xml", self.name)


@register
class Avature(DetailFromPage):
    name = "avature"

    def parse(self, company: Company, page: str, base: str) -> tuple[list[Job], int]:
        soup, out, seen = soup_of(page), [], set()
        for link in soup.select("a[href*='JobDetail']"):
            url, title = urljoin(base, link["href"]), text_of(link)
            numbered = re.search(r"[?&]jobId=(\d+)", url)
            url = url.split("?")[0] + (f"?jobId={numbered[1]}" if numbered else "")
            if url in seen or not title or re.match(r"(?i)(apply|view|read more|learn more|details)", title):
                continue
            seen.add(url)
            row = link.find_parent(["article", "li", "tr"]) or link.parent.parent
            place = row.select_one(".list-item-location, [class*='location'], [class*='Location']") or row.select_one("[class*='subtitle']")
            pin = row.select_one("img[alt*='Location']")
            place = place or (pin.parent if pin else None)
            m = numbered or re.search(r"/(\d+)/?$", url)
            out.append(self.job(company, title, url, location=text_of(place), job_id=m.group(1) if m else "", scope=urlsplit(base).hostname))
        m = re.search(r"\bof\s+([\d,]+)\b", text_of(soup.select_one("[class*='pagination'], [class*='results'] [class*='legend'], .list-controls__text")))
        return out, int(m.group(1).replace(",", "")) if m else 0

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        base = re.sub(r"/(SearchJobs|JobDetail|Home|Login).*", "", company.ats_url.split("?")[0].rstrip("/"))
        jobs, total = {}, 0
        for _ in range(80):
            page = await ctx.http.get(f"{base}/SearchJobs/?jobRecordsPerPage=50&jobOffset={len(jobs)}")
            batch, count = self.parse(company, page.text, page.url)
            total = count or total
            fresh = [j for j in batch if j.url not in jobs]
            jobs.update({j.url: j for j in fresh})
            if not fresh or (total and len(jobs) >= total):
                break
        else:
            return FetchResult(list(jobs.values()), False, total)
        return FetchResult(list(jobs.values()), True, total or len(jobs))


@register
class Phenom(Adapter):
    name = "phenom"

    def parse(self, company: Company, page: str, root: str) -> tuple[list[Job], int]:
        i = page.find('"eagerLoadRefineSearch":')
        if i < 0:
            raise FetchError("Phenom search data not found on page")
        block, _ = json.JSONDecoder().raw_decode(page, i + len('"eagerLoadRefineSearch":'))
        out = []
        for item in (block.get("data") or {}).get("jobs") or []:
            places = item.get("multi_location") or [item.get("cityStateCountry") or item.get("location") or item.get("country")]
            ident = item.get("jobSeqNo") or item.get("jobId") or item.get("reqId")
            out.append(self.job(company, item.get("title"), f"{root}/job/{ident}/", location=join_places(places), job_id=item.get("reqId") or ident,
                                posted=item.get("postedDate") or item.get("dateCreated"), description=item.get("description") or item.get("descriptionTeaser") or "",
                                scope=urlsplit(root).hostname))
        return out, block.get("totalHits") or 0

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        root = re.sub(r"/(search-results|home|job|c)\b.*", "", company.ats_url.split("?")[0].rstrip("/"))
        parts = urlsplit(root)
        bits = [p for p in parts.path.split("/") if p]
        country, lang = (bits + ["global", "en"])[:2] if bits else ("global", "en")
        jobs, start, total = {}, 0, 0
        while True:
            # The same call the search page makes when a visitor ticks a country filter.
            body = {"lang": f"{lang}_{country}", "deviceType": "desktop", "country": country, "pageName": "search-results", "ddoKey": "refineSearch",
                    "sortBy": "Most recent", "subsearch": "", "from": start, "jobs": True, "counts": True, "all_fields": ["country", "city", "category"],
                    "size": 100, "clearAll": False, "jdsource": "facets", "isSliderEnable": False, "pageId": "page1", "siteType": "external",
                    "keywords": "", "global": True, "selected_fields": {"country": ["India", "Singapore", "United Arab Emirates"]}}
            data = await ctx.http.post_json(f"{parts.scheme}://{parts.netloc}/widgets", body)
            batch, total = self.parse(company, '"eagerLoadRefineSearch":' + json.dumps(data.get("refineSearch") or {}), root)
            jobs.update({j.url: j for j in batch})
            start += 100
            if not batch or start >= total or start >= 3000:
                return FetchResult(list(jobs.values()), start >= total or not batch, total)


@register
class ICIMS(DetailFromPage):
    name = "icims"

    def parse(self, company: Company, page: str, base: str) -> list[Job]:
        soup, out = soup_of(page), []
        for link in soup.select("a.iCIMS_Anchor[href*='/jobs/'], .iCIMS_JobsTable a[href*='/jobs/']"):
            m = re.search(r"/jobs/(\d+)/", link["href"])
            if not m or any(j.job_id == m.group(1) for j in out):
                continue
            heading = link.find(["h2", "h3"])
            row = link.find_parent(class_=re.compile("row|iCIMS_JobCardItem")) or link.parent
            place = ""
            for label in row.find_all(string=re.compile("Location", re.I)):
                place = text_of(label.find_parent(["div", "dt", "span"]).find_next(["dd", "span"])) or place
            title = text_of(heading) or re.sub(r"^(Requisition |Job )?Title\s*", "", text_of(link))
            out.append(self.job(company, title, urljoin(base, link["href"]).split("?")[0], location=place, job_id=m.group(1), scope=host_of(base).split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host, jobs = host_of(company.ats_url), {}
        for number in range(40):
            page = await ctx.http.get(f"https://{host}/jobs/search?ss=1&in_iframe=1&pr={number}")
            fresh = [j for j in self.parse(company, page.text, page.url) if j.job_id not in jobs]
            if not fresh:
                return FetchResult(list(jobs.values()))
            jobs.update({j.job_id: j for j in fresh})
        return FetchResult(list(jobs.values()), False)


@register
class Jobvite(DetailFromPage):
    name = "jobvite"

    def parse(self, company: Company, page: str, slug: str) -> list[Job]:
        out = []
        for row in soup_of(page).select("table.jv-job-list tr, ul.jv-job-list li"):
            link = row.select_one("a[href*='/job/']")
            if link:
                url = urljoin("https://jobs.jobvite.com", link["href"])
                out.append(self.job(company, text_of(row.select_one(".jv-job-list-name")) or text_of(link), url, location=text_of(row.select_one(".jv-job-list-location")),
                                    job_id=url.rstrip("/").rsplit("/", 1)[-1], scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://jobs.jobvite.com/{slug}/jobs/viewall")).text, slug))


@register
class JazzHR(DetailFromPage):
    name = "jazzhr"

    def parse(self, company: Company, page: str, host: str) -> list[Job]:
        out = []
        for row in soup_of(page).select("li.list-group-item"):
            link = row.select_one(".list-group-item-heading a[href*='/apply/']")
            if link:
                pin = row.select_one(".fa-map-marker")
                url = urljoin(f"https://{host}/", link["href"])
                out.append(self.job(company, text_of(link), url, location=text_of(pin.parent) if pin else "", job_id=url.split("/apply/")[1].split("/")[0],
                                    scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://{host}/apply")).text, host))


@register
class Freshteam(DetailFromPage):
    name = "freshteam"

    def parse(self, company: Company, page: str, host: str) -> list[Job]:
        out = []
        for link in soup_of(page).select("a[href*='/jobs/']"):
            m = re.search(r"/jobs/([\w-]{6,})", link["href"])
            title = text_of(link.select_one(".job-title")) or text_of(link)
            if m and title:
                place = link.select_one(".location-info, .job-location") or (link.parent.select_one(".location-info, .job-location"))
                out.append(self.job(company, title, urljoin(f"https://{host}", link["href"]).split("?")[0], job_id=m.group(1), scope=host.split(".")[0],
                                    location=re.sub(r"\s*(Full Time|Part Time|Contract|Internship|Intern|Temporary|Freelance)$", "", text_of(place), flags=re.I)))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://{host}/jobs")).text, host))


@register
class Kula(DetailFromPage):
    name = "kula"

    def parse(self, company: Company, page: str, slug: str) -> list[Job]:
        soup, out = soup_of(page), []
        for tag in soup("style"):
            tag.decompose()
        for link in soup.select(f"a[href^='/{slug}/']"):
            m = re.match(rf"/{re.escape(slug)}/(\d+)", link["href"])
            card = link
            while m and card.parent is not None and len(card.parent.select(f"a[href^='/{slug}/']")) == 1:
                card = card.parent
            lines = [text_of(p) for p in card.select("p")] if m else []
            if lines:
                out.append(self.job(company, lines[0], f"https://careers.kula.ai{link['href']}", location=lines[1] if len(lines) > 1 else "",
                                    job_id=m.group(1), scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://careers.kula.ai/{slug}")).text, slug))


@register
class SmartRecruiters(DetailFromPage):
    """Uses the public careers page; the JSON API is disallowed by robots.txt."""

    name = "smartrecruiters"

    def parse(self, company: Company, page: str, slug: str) -> list[Job]:
        out = []
        for link in soup_of(page).select("a[href*='jobs.smartrecruiters.com/']"):
            m = re.search(r"smartrecruiters\.com/[^/]+/(\d{6,})", link["href"])
            title = text_of(link.select_one(".job-title, h4")) or text_of(link)
            if not m or not title or any(j.job_id == m.group(1) for j in out):
                continue
            section = link.find_parent("section") or link.find_parent("li")
            place = link.select_one(".job-location") or (section.select_one("h3") if section else None)
            out.append(self.job(company, title, link["href"].split("?")[0], location=text_of(place), job_id=m.group(1), scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug, jobs = slug_of(company.ats_url), {}
        for number in range(1, 40):
            suffix = f"?page={number}" if number > 1 else ""
            page = await ctx.http.get(f"https://careers.smartrecruiters.com/{slug}{suffix}")
            fresh = [j for j in self.parse(company, page.text, slug) if j.job_id not in jobs]
            jobs.update({j.job_id: j for j in fresh})
            if not fresh:
                break
        return FetchResult(list(jobs.values()))


@register
class Taleo(Adapter):
    name = "taleo"

    def parse(self, company: Company, data: dict, host: str, section: str) -> tuple[list[Job], int]:
        out = []
        for item in data.get("requisitionList") or []:
            cols = item.get("column") or []
            places = []
            for col in cols[1:]:
                if str(col).startswith("["):
                    places = [p.replace("-", ", ") for p in json.loads(col)]
                    break
            when = next((c for c in reversed(cols) if parse_date(c)), None)
            out.append(self.job(company, cols[0] if cols else "", f"https://{host}/careersection/{section}/jobdetail.ftl?job={item.get('contestNo')}",
                                location=join_places(places), job_id=item.get("contestNo"), posted=when, scope=f"{host.split('.')[0]}/{section}"))
        return out, (data.get("pagingData") or {}).get("totalCount") or 0

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        m = re.match(r"https://([^/]+)/careersection/([^/]+)", company.ats_url)
        host, section = m.groups()
        page = (await ctx.http.get(f"https://{host}/careersection/{section}/jobsearch.ftl?lang=en", headers={"Accept-Encoding": "identity"})).text
        portal = re.search(r"portal(?:No|=|\W{1,12})\D{0,12}(\d{6,})", page)
        if not portal:
            raise FetchError("Taleo portal number not found")
        jobs, number = [], 1
        while True:
            body = {"multilineEnabled": False, "sortingSelection": {"sortBySelectionParam": "3", "ascendingSortingOrder": "false"},
                    "fieldData": {"fields": {"KEYWORD": "", "LOCATION": ""}, "valid": True},
                    "filterSelectionParam": {"searchFilterSelections": [{"id": k, "selectedValues": []} for k in ("POSTING_DATE", "LOCATION", "JOB_FIELD")]},
                    "advancedSearchFiltersSelectionParam": {"searchFilterSelections": []}, "pageNo": number}
            data = await ctx.http.post_json(f"https://{host}/careersection/rest/jobboard/searchjobs?lang=en&portal={portal.group(1)}", body,
                                            headers={"tz": "GMT+05:30", "Accept-Encoding": "identity"})
            batch, total = self.parse(company, data, host, section)
            jobs += batch
            number += 1
            if not batch or len(jobs) >= total or number > 60:
                return FetchResult(jobs, len(jobs) >= total, total)


@register
class Radancy(DetailFromPage):
    """Radancy (TalentBrew) career sites. Their search pages are often closed to robots, but the sitemap lists every job
    as /job/<city>/<title>/<organisation>/<id>, which is all we need in one request."""

    name = "radancy"

    def parse(self, company: Company, xml: str) -> list[Job]:
        from .generic import sitemap_entries  # generic.py imports this module
        out = []
        for url, _ in sitemap_entries(xml)[0]:  # lastmod changes daily, so it is not a posting date
            m = re.search(r"/job/([^/]+)/([^/]+)/\d+/(\d+)/?$", urlsplit(url).path)
            if m:
                out.append(self.job(company, unquote(m[2]).replace("-", " ").title(), url, location=unquote(m[1]).replace("-", " ").title(),
                                    job_id=m[3], scope=urlsplit(url).hostname))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        parts = urlsplit(company.ats_url)
        jobs = self.parse(company, (await ctx.http.get(f"{parts.scheme}://{parts.netloc}/sitemap.xml")).text)
        if not jobs:
            raise FetchError("no jobs in the Radancy sitemap")
        return FetchResult(jobs)
