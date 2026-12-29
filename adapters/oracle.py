from __future__ import annotations

import re

from core.http import FetchError
from core.models import Company, FetchResult, Job
from .base import Adapter, Context, join_places, register, wanted_place

PAGE = 100


def parts(url: str) -> tuple[str, str]:
    m = re.match(r"https://([^/]+)/hcmUI/CandidateExperience/[^/]+/sites?/([\w-]+)", url)
    if not m:
        raise FetchError(f"not an Oracle Recruiting URL: {url}")
    return m.group(1), m.group(2)


@register
class Oracle(Adapter):
    name = "oracle"
    has_detail = True

    def url(self, host: str, site: str, offset: int = 0, locations: list[str] | None = None, limit: int = PAGE) -> str:
        picked = f",selectedLocationsFacet={'%3B'.join(locations)}" if locations else ""
        return (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?onlyData=true"
                f"&expand=requisitionList.secondaryLocations,requisitionList.workLocation&finder=findReqs;siteNumber={site},facetsList=LOCATIONS%3BTITLES,"
                f"limit={limit},offset={offset},sortBy=POSTING_DATES_DESC{picked}")

    def parse(self, company: Company, data: dict, host: str, site: str) -> tuple[list[Job], int, list[dict]]:
        block = (data.get("items") or [{}])[0]
        jobs = []
        for item in block.get("requisitionList") or []:
            places = [item.get("PrimaryLocation")] + [s.get("Name") for s in item.get("secondaryLocations") or []]
            jobs.append(self.job(company, item.get("Title"), f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{item['Id']}",
                                 location=join_places(places), job_id=item["Id"], posted=item.get("PostedDate"),
                                 description=item.get("ShortDescriptionStr") or "", scope=f"{host.split('.')[0]}/{site}"))
        return jobs, block.get("TotalJobsCount") or 0, block.get("locationsFacet") or []

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        host, site = parts(company.ats_url)
        jobs, total, facets = self.parse(company, await ctx.http.get_json(self.url(host, site)), host, site)
        everything, picked = total, []
        if total > PAGE:
            picked = [str(f["Id"]) for f in facets if wanted_place(f.get("Name", ""))]
            # Facets nest (country > state > city); the country entries already cover the rest.
            countries = [str(f["Id"]) for f in facets if re.fullmatch(r"india|singapore|united arab emirates", (f.get("Name") or "").strip(), re.I)]
            picked = countries or picked[:20]
            if picked:
                jobs, total, _ = self.parse(company, await ctx.http.get_json(self.url(host, site, 0, picked)), host, site)
            elif facets and company.region != "IN":
                return FetchResult([], True, everything, note="no postings in our locations")
        complete, offset = True, len(jobs)
        while jobs and offset < total:
            if offset >= 4000:
                complete = False
                break
            if ctx.incremental and total > 300 and jobs[-1].posted and ctx.today and (ctx.today - jobs[-1].posted).days > 2:
                complete = False
                break
            batch, _, _ = self.parse(company, await ctx.http.get_json(self.url(host, site, offset, picked)), host, site)
            if not batch:
                break
            jobs += batch
            offset += len(batch)
        return FetchResult(jobs, complete, everything)

    async def detail(self, ctx: Context, job: Job) -> None:
        host, site = parts(job.url)
        data = await ctx.http.get_json(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                                       f"&finder=ById;Id=%22{job.job_id}%22,siteNumber={site}")
        item = (data.get("items") or [{}])[0]
        job.description = " ".join(str(item.get(k) or "") for k in (
            "ExternalDescriptionStr", "ExternalQualificationsStr", "ExternalResponsibilitiesStr", "ShortDescriptionStr"))
