"""Hosted ATS products with a simple public JSON (or XML) listing."""
from __future__ import annotations

import re
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

from core.http import Blocked, FetchError
from core.models import Company, FetchResult, Job
from .base import Adapter, Context, join_places, register


def slug_of(url: str) -> str:
    return urlsplit(url).path.strip("/").split("/")[0]


def host_of(url: str) -> str:
    return urlsplit(url).hostname or ""


@register
class Greenhouse(Adapter):
    name = "greenhouse"

    def parse(self, company: Company, data: dict, slug: str) -> list[Job]:
        out = []
        for item in data.get("jobs") or []:
            place = (item.get("location") or {}).get("name") or join_places(o.get("name") for o in item.get("offices") or [])
            out.append(self.job(company, item["title"], item["absolute_url"], location=place, job_id=item["id"],
                                posted=item.get("first_published") or item.get("updated_at"), description=item.get("content") or "", scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"), slug))


@register
class Lever(Adapter):
    name = "lever"

    def parse(self, company: Company, data: list, slug: str) -> list[Job]:
        out = []
        for item in data:
            cats = item.get("categories") or {}
            text = " ".join([item.get("descriptionPlain") or ""] + [x.get("content", "") for x in item.get("lists") or []])
            out.append(self.job(company, item["text"], item["hostedUrl"], location=join_places(cats.get("allLocations") or [cats.get("location")]),
                                job_id=item["id"], posted=item.get("createdAt"), description=text, scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        api = "https://api.eu.lever.co" if ".eu." in company.ats_url else "https://api.lever.co"
        return FetchResult(self.parse(company, await ctx.http.get_json(f"{api}/v0/postings/{slug}?mode=json"), slug))


@register
class Ashby(Adapter):
    name = "ashby"

    def parse(self, company: Company, data: dict, slug: str) -> list[Job]:
        out = []
        for item in data.get("jobs") or []:
            places = [item.get("location")] + [s.get("location") for s in item.get("secondaryLocations") or []]
            if item.get("isRemote"):
                places.append("Remote" if not item.get("location") else f"Remote ({item['location']})")
            out.append(self.job(company, item["title"], item["jobUrl"], location=join_places(places), job_id=item["id"],
                                posted=item.get("publishedAt"), description=item.get("descriptionPlain") or "", scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}"), slug))


@register
class Workable(Adapter):
    name = "workable"

    def parse(self, company: Company, data: dict, slug: str) -> list[Job]:
        out = []
        for item in data.get("jobs") or []:
            places = [", ".join(filter(None, [p.get("city"), p.get("region"), p.get("country")])) for p in item.get("locations") or []]
            places = places or [", ".join(filter(None, [item.get("city"), item.get("state"), item.get("country")]))]
            if item.get("telecommuting"):
                places.append(f"Remote ({item.get('country') or 'unspecified'})")
            out.append(self.job(company, item["title"], item.get("url") or item.get("shortlink"), location=join_places(places), job_id=item["shortcode"],
                                posted=item.get("published_on") or item.get("created_at"), description=item.get("description") or "", scope=slug))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"), slug))


@register
class Recruitee(Adapter):
    name = "recruitee"

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("offers") or []:
            places = [", ".join(filter(None, [p.get("city"), p.get("country")])) for p in item.get("locations") or []] or [item.get("location")]
            if item.get("remote"):
                places.append(f"Remote ({item.get('country') or 'unspecified'})")
            out.append(self.job(company, item["title"], item["careers_url"], location=join_places(places), job_id=item["id"], posted=item.get("published_at"),
                                description=(item.get("description") or "") + (item.get("requirements") or ""), scope=host))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://{host}/api/offers/"), host))


@register
class BambooHR(Adapter):
    name = "bamboohr"
    has_detail = True

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("result") or []:
            loc, ats = item.get("location") or {}, item.get("atsLocation") or {}
            place = ", ".join(filter(None, [loc.get("city") or ats.get("city"), loc.get("state") or ats.get("state"), ats.get("country")]))
            if item.get("isRemote"):
                place = f"Remote ({place})" if place else "Remote"
            out.append(self.job(company, item["jobOpeningName"], f"https://{host}/careers/{item['id']}", location=place, job_id=item["id"], scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://{host}/careers/list"), host))

    async def detail(self, ctx: Context, job: Job) -> None:
        from normalize import parse_date
        data = await ctx.http.get_json(f"{job.url}/detail")
        info = (data.get("result") or {}).get("jobOpening") or {}
        job.description = info.get("description") or ""
        job.posted = parse_date(info.get("datePosted")) or job.posted


@register
class MyNextHire(Adapter):
    name = "mynexthire"

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("reqDetailsBOList") or []:
            job = self.job(company, item.get("reqTitle"), f"https://{host}/employer/jobs?src=careers&reqId={item['reqId']}", location=item.get("location") or item.get("locationAddress"),
                           job_id=item["reqId"], description=item.get("jdDisplay") or "", scope=host.split(".")[0])
            low, high = item.get("expMin"), item.get("expMax")
            if high:
                job.experience = f"{low or 0:g}-{high:g} years"
            elif low:
                job.experience = f"{low:g}+ years"
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        data = await ctx.http.post_json(f"https://{host}/employer/careers/reqlist/get", {"source": "careers", "code": "", "filterByBuId": -1})
        return FetchResult(self.parse(company, data, host))


@register
class Keka(Adapter):
    name = "keka"

    def parse(self, company: Company, data: list, host: str) -> list[Job]:
        out = []
        for item in data:
            places = [", ".join(filter(None, [p.get("city") or p.get("name"), p.get("state"), p.get("countryName")])) for p in item.get("jobLocations") or []]
            exp = item.get("experience")
            job = self.job(company, item["title"], f"https://{host}/careers/jobdetails/{item['id']}", location=join_places(places), job_id=item["id"],
                           posted=item.get("publishedOn") or item.get("createdOn"), description=item.get("description") or "", scope=host.split(".")[0])
            if exp:
                job.experience = str(exp) if re.search(r"[a-z]", str(exp), re.I) else f"{exp} years"
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        page = (await ctx.http.get(f"https://{host}/careers")).text
        m = re.search(r"/ats/documents/([0-9a-f-]{36})/", page) or re.search(r"embedjobs/[\w/]*?([0-9a-f-]{36})", page)
        if not m:
            raise FetchError("Keka portal id not found on careers page")
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://{host}/careers/api/embedjobs/default/active/{m.group(1)}"), host))


@register
class HiBob(Adapter):
    name = "hibob"

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("jobAdDetails") or []:
            out.append(self.job(company, item["title"], f"https://{host}/jobs/{item['id']}", location=join_places([item.get("site"), item.get("country")]),
                                job_id=item["id"], posted=item.get("publishedAt"),
                                description=" ".join(str(item.get(k) or "") for k in ("description", "requirements", "responsibilities")), scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        # The public careers page sends its own tenant name in this header.
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://{host}/api/job-ad", headers={"companyIdentifier": host.split(".")[0]}), host))


@register
class PeopleStrong(Adapter):
    name = "peoplestrong"

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("response") or []:
            place = (item.get("locationHierarchyComplete") or item.get("location") or "").split(">")
            job = self.job(company, item.get("jobTitle") or item.get("designation"), item.get("jobDetailUrl") or f"https://{host}/job/joblist",
                           location=", ".join(p for p in place[2:] if p and p != "NA") or " ".join(place), job_id=item.get("requisitionId") or item.get("jobCode"),
                           posted=item.get("jobPostedDate"), description=item.get("jobDescription") or "", scope=host.split(".")[0])
            low, high = item.get("minExperience"), item.get("maxExperience")
            if low not in (None, "") and high not in (None, ""):
                job.experience = f"{low}-{high} years"
            out.append(job)
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host, jobs, size, complete = host_of(company.ats_url), [], 200, True
        while True:
            data = await ctx.http.post_json(f"https://{host}/api/cp/rest/altone/cp/jobs/v1?offset={len(jobs)}&limit={size}", {})
            batch = self.parse(company, data, host)
            jobs += batch
            total = data.get("totalRecords") or 0
            if not batch or len(jobs) >= total:
                break
            if len(jobs) >= 6000:
                complete = False
                break
        return FetchResult(jobs, complete, total)


@register
class Teamtailor(Adapter):
    name = "teamtailor"

    def parse(self, company: Company, xml: str, host: str) -> list[Job]:
        out, tt = [], "{https://teamtailor.com/locations}"
        for item in ElementTree.fromstring(xml.encode()).iter("item"):
            places = [", ".join(filter(None, [loc.findtext(f"{tt}city"), loc.findtext(f"{tt}country")])) for loc in item.iter(f"{tt}location")]
            if (item.findtext("remoteStatus") or "").lower() in ("fully", "remote"):
                places.append("Remote")
            link = item.findtext("link") or ""
            m = re.search(r"/jobs/(\d+)", link)
            out.append(self.job(company, item.findtext("title"), link, location=join_places(places), job_id=m.group(1) if m else "",
                                posted=(item.findtext("pubDate") or "")[5:16], description=item.findtext("description") or "", scope=host))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://{host}/jobs.rss")).text, host))


@register
class Personio(Adapter):
    name = "personio"

    def parse(self, company: Company, xml: str, host: str) -> list[Job]:
        out = []
        for item in ElementTree.fromstring(xml.encode()).iter("position"):
            places = [item.findtext("office")] + [o.text for o in item.iterfind("additionalOffices/office")]
            text = " ".join(v.text or "" for v in item.iter("value"))
            ident = item.findtext("id")
            out.append(self.job(company, item.findtext("name"), f"https://{host}/job/{ident}", location=join_places(places), job_id=ident,
                                posted=item.findtext("createdAt"), description=text, scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, (await ctx.http.get(f"https://{host}/xml?language=en")).text, host))


@register
class Pinpoint(Adapter):
    name = "pinpoint"

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        for item in data.get("data") or []:
            loc = item.get("location") or {}
            out.append(self.job(company, item["title"], item["url"], location=join_places([", ".join(filter(None, [loc.get("name"), loc.get("city"), loc.get("province")]))]),
                                job_id=item["id"], posted=item.get("published_at"),
                                description=(item.get("description") or "") + (item.get("skills_knowledge_expertise") or ""), scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://{host}/postings.json"), host))


@register
class Breezy(Adapter):
    name = "breezy"

    def parse(self, company: Company, data: list, host: str) -> list[Job]:
        out = []
        for item in data:
            loc = item.get("location") or {}
            place = loc.get("name") or ", ".join(filter(None, [loc.get("city"), (loc.get("country") or {}).get("name")]))
            if loc.get("is_remote"):
                place = f"Remote ({place})" if place else "Remote"
            out.append(self.job(company, item["name"], item["url"], location=place, job_id=item["id"], posted=item.get("published_date"),
                                description=item.get("description") or "", scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://{host}/json"), host))


@register
class Rippling(Adapter):
    name = "rippling"

    def parse(self, company: Company, data: list, slug: str) -> list[Job]:
        merged: dict[str, Job] = {}
        for item in data:
            place = (item.get("workLocation") or {}).get("label") or ""
            if item["uuid"] in merged:
                merged[item["uuid"]].location = join_places([merged[item["uuid"]].location, place])
            else:
                merged[item["uuid"]] = self.job(company, item["name"], item["url"], location=place, job_id=item["uuid"], scope=slug)
        return list(merged.values())

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        slug = slug_of(company.ats_url)
        return FetchResult(self.parse(company, await ctx.http.get_json(f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs"), slug))


@register
class Cornerstone(Adapter):
    """Cornerstone OnDemand. The careers page issues itself an anonymous token which its own search call uses."""

    name = "cornerstone"

    def parse(self, company: Company, data: dict, host: str, site: str) -> list[Job]:
        out = []
        for item in (data.get("data") or {}).get("requisitions") or []:
            names = {"IN": "India", "AE": "United Arab Emirates", "SG": "Singapore"}
            places = [", ".join(filter(None, [p.get("city"), names.get(p.get("country"), f"country {p.get('country')}" if p.get("country") else "")]))
                      for p in item.get("locations") or []]
            ident = item["requisitionId"]
            out.append(self.job(company, item["displayJobTitle"], f"https://{host}/ux/ats/careersite/{site}/home/requisition/{ident}?c={host.split('.')[0]}",
                                location=join_places(places), job_id=ident, posted=item.get("postingEffectiveDate"),
                                description=item.get("externalDescription") or "", scope=host.split(".")[0]))
        return out

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        m = re.match(r"https://([^/]+)/ux/ats/careersite/(\d+)", company.ats_url)
        host, site = m.groups()
        page = (await ctx.http.get(company.ats_url)).text
        token = re.search(r'"token"\s*:\s*"([^"]+)"', page)
        cloud = re.search(r'"cloud"\s*:\s*"(https:[^"]+)"', page)
        if not token or not cloud:
            raise FetchError("Cornerstone page did not expose its public search settings")
        jobs, number = [], 1
        while True:
            body = {"careerSiteId": int(site), "careerSitePageId": int(site), "pageNumber": number, "pageSize": 100, "cultureId": 1, "searchText": "",
                    "cultureName": "en-US", "states": [], "countryCodes": [], "cities": [], "placeID": "", "radius": None, "postingsWithinDays": None,
                    "customFieldCheckboxKeys": [], "customFieldDropdowns": [], "customFieldRadios": []}
            data = await ctx.http.post_json(cloud.group(1).rstrip("/") + "/rec-job-search/external/jobs", body, headers={"Authorization": f"Bearer {token.group(1)}"})
            batch = self.parse(company, data, host, site)
            jobs += batch
            total = (data.get("data") or {}).get("totalCount") or 0
            number += 1
            if not batch or len(jobs) >= total or number > 20:
                return FetchResult(jobs, len(jobs) >= total, total)


@register
class Eightfold(Adapter):
    name = "eightfold"
    has_detail = True

    def parse(self, company: Company, data: dict, host: str) -> list[Job]:
        out = []
        block = data.get("data") or data
        for item in block.get("positions") or []:
            url = item.get("canonicalPositionUrl") or f"https://{host}/careers/job/{item['id']}"
            out.append(self.job(company, item.get("name"), url, location=join_places(item.get("locations") or [item.get("location")]), job_id=item["id"],
                                posted=item.get("postedTs") or item.get("t_create") or item.get("creationTs"),
                                description=item.get("job_description") or "", scope=host.split(".")[0], host=host))
        return out

    async def _domain(self, ctx: Context, url: str) -> str:
        m = re.search(r"[?&]domain=([\w.-]+)", url)
        if m:
            return m.group(1)
        page = (await ctx.http.get(url)).text
        m = re.search(r'"domain"\s*:\s*"([\w.-]+)"|domain=([\w.-]+\.\w+)', page.replace("&#34;", '"').replace("&quot;", '"'))
        if not m:
            raise FetchError("Eightfold domain not found on careers page")
        return m.group(1) or m.group(2)

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host = host_of(company.ats_url)
        domain = await self._domain(ctx, company.ats_url)
        ctx.state[f"eightfold:{host}"] = domain
        jobs, everything, complete = {}, 0, True
        classic = False  # some tenants only have the older public API switched on
        for place in ("India", "Singapore", "United Arab Emirates"):
            start = 0
            while True:
                if not classic:
                    try:
                        data = await ctx.http.get_json(f"https://{host}/api/pcsx/search?domain={domain}&query=&location={quote(place)}&start={start}&sort_by=timestamp")
                    except Blocked:
                        classic = True
                if classic:
                    data = await ctx.http.get_json(f"https://{host}/api/apply/v2/jobs?domain={domain}&start={start}&num=10&location={quote(place)}&sort_by=timestamp")
                batch = self.parse(company, data, host)
                total = (data.get("data") or data).get("count") or 0
                if start == 0:
                    everything += total
                for job in batch:
                    jobs[job.job_id] = job
                start += len(batch)
                if not batch or start >= total:
                    break
                if start >= 800 or (ctx.incremental and total > 100 and batch[-1].posted and ctx.today and (ctx.today - batch[-1].posted).days > 2):
                    complete = False
                    break
        return FetchResult(list(jobs.values()), complete, everything)

    async def detail(self, ctx: Context, job: Job) -> None:
        host = job.detail["host"]
        if job.description:
            return
        data = await ctx.http.get_json(f"https://{host}/api/pcsx/position_details?position_id={job.job_id}&domain={ctx.state.get(f'eightfold:{host}', '')}&hl=en")
        job.description = (data.get("data") or {}).get("jobDescription") or ""
