"""Adapter interface and registry."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from core.browser import Browser
from core.http import Http
from core.models import Company, FetchResult, Job
from normalize import clean_text, locate, parse_date

REGISTRY: dict[str, "Adapter"] = {}


def register(cls):
    REGISTRY[cls.name] = cls()
    return cls


@dataclass
class Context:
    http: Http
    browser: Browser | None = None
    incremental: bool = False      # True: read only the newest pages of very large boards
    today: date | None = None
    state: dict = field(default_factory=dict)


class Adapter:
    """One source system.

    fetch() lists postings in our locations. detail() is optional: called once for each new relevant job, to fill in
    `description` (used to read the experience requirement), a fuller location and the posted date.
    """

    name = ""
    structured = True     # False for HTML scraping, where a missing job is weaker evidence that it closed
    has_detail = False

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        raise NotImplementedError

    async def detail(self, ctx: Context, job: Job) -> None:
        return None

    def job(self, company: Company, title, url: str, *, location="", job_id="", posted=None, description="", scope="", **detail) -> Job:
        return Job(company=company.name, title=clean_text(title), url=url, location=clean_text(location), job_id=str(job_id or ""),
                   posted=parse_date(posted), description=description or "", ats=self.name, scope=scope, region=company.region,
                   company_category=company.category, detail=detail)


def wanted_place(text: str) -> bool:
    """True when a location facet names one of our places (blank or unclear facets do not count)."""
    loc = locate(text, "GL")
    return loc.keep and bool(loc.country) and loc.country != "Remote"


def join_places(items) -> str:
    seen = []
    for item in items:
        text = clean_text(item)
        if text and text not in seen:
            seen.append(text)
    return "; ".join(seen)
