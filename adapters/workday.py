from __future__ import annotations

import re

from core.http import FetchError
from core.models import Company, FetchResult, Job
from normalize import parse_date
from .base import Adapter, Context, join_places, register, wanted_place

PAGE = 20
MAX_PAGES = 60


def endpoints(ats_url: str) -> tuple[str, str, str]:
    """(api base, public base, scope) for either Workday URL style."""
    # "host/tenant/site": a few employers use a host name that differs from their tenant name.
    m = re.match(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/([a-z]+)/([\w-]+)$", ats_url)
    if m:
        name, dc, tenant, site = m.groups()
        host = f"https://{name}.{dc}.myworkdayjobs.com"
        return f"{host}/wday/cxs/{tenant}/{site}", f"{host}/{site}", f"{tenant}/{site}"
    m = re.match(r"https://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/([\w-]+)", ats_url)
    if m:
        tenant, dc, site = m.groups()
        host = f"https://{tenant}.{dc}.myworkdayjobs.com"
        return f"{host}/wday/cxs/{tenant}/{site}", f"{host}/{site}", f"{tenant}/{site}"
    m = re.match(r"https://(wd\d+)\.myworkdaysite\.com/recruiting/([\w-]+)/([\w-]+)", ats_url)
    if m:
        dc, tenant, site = m.groups()
        host = f"https://{dc}.myworkdaysite.com"
        return f"{host}/wday/cxs/{tenant}/{site}", f"{host}/recruiting/{tenant}/{site}", f"{tenant}/{site}"
    raise FetchError(f"not a Workday URL: {ats_url}")


def location_facets(facets: list) -> tuple[dict[str, list[str]], bool]:
    """Pick facet values for our locations. Returns (appliedFacets, saw_any_location_facet)."""
    found: dict[str, list[str]] = {}
    saw = False

    def walk(node, param):
        nonlocal saw
        param = node.get("facetParameter") or param
        for value in node.get("values") or []:
            if value.get("values"):
                walk(value, param)
            elif value.get("id") and re.search(r"location|country|region|city", param or "", re.I):
                saw = True
                if wanted_place(value.get("descriptor", "")):
                    found.setdefault(param, []).append(value["id"])
    for facet in facets or []:
        walk(facet, facet.get("facetParameter"))
    # Different parameters are ANDed by Workday, so use just one: the country level when there is one.
    for param in sorted(found, key=lambda p: (not re.search("country", p, re.I), -len(found[p]))):
        return {param: found[param]}, True
    return {}, saw


@register
class Workday(Adapter):
    name = "workday"
    has_detail = True

    def parse(self, company: Company, data: dict, public: str, scope: str) -> list[Job]:
        jobs = []
        for item in data.get("jobPostings") or []:
            path = item.get("externalPath")
            if not path or not item.get("title"):
                continue
            place = item.get("locationsText") or ""
            if not place or re.fullmatch(r"\d+ Locations?", place):
                # "3 Locations": the URL carries the primary one; the detail request gets the rest.
                parts = path.split("/")
                place = parts[2].replace("---", ", ").replace("-", " ") if len(parts) > 3 else place
            req = path.rsplit("_", 1)[-1] if "_" in path else path.rsplit("/", 1)[-1]
            req = re.sub(r"-\d{1,2}$", "", req)  # "-1" suffixes are reposts of the same requisition
            jobs.append(self.job(company, item["title"], public + path, location=place, job_id=req,
                                 posted=item.get("postedOn"), scope=scope, path=path, in_scope=False))
        return jobs

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        api, public, scope = endpoints(company.ats_url)
        query = {"appliedFacets": {}, "limit": PAGE, "offset": 0, "searchText": ""}
        data = await ctx.http.post_json(f"{api}/jobs", query)
        everything = data.get("total", 0)
        applied, saw = location_facets(data.get("facets"))
        if applied:
            query["appliedFacets"] = applied
            data = await ctx.http.post_json(f"{api}/jobs", query)
        elif saw and company.region != "IN":
            return FetchResult([], True, everything, note="no postings in our locations")
        total = data.get("total", 0)
        jobs = self.parse(company, data, public, scope)
        complete = True
        for page in range(1, MAX_PAGES):
            if page * PAGE >= total:
                break
            if ctx.incremental and total > 100 and jobs and jobs[-1].posted and ctx.today and (ctx.today - jobs[-1].posted).days > 2:
                complete = False
                break
            query["offset"] = page * PAGE
            data = await ctx.http.post_json(f"{api}/jobs", query)
            batch = self.parse(company, data, public, scope)
            if not batch:
                break
            jobs += batch
        else:
            complete = False
        for job in jobs:
            job.detail["in_scope"] = bool(applied)
        return FetchResult(jobs, complete, everything)

    async def detail(self, ctx: Context, job: Job) -> None:
        api, _, _ = endpoints(job.url)
        info = (await ctx.http.get_json(api + job.detail["path"])).get("jobPostingInfo") or {}
        job.description = info.get("jobDescription") or ""
        places = join_places([info.get("location")] + (info.get("additionalLocations") or []))
        job.location = places or job.location
        job.posted = parse_date(info.get("startDate")) or job.posted
