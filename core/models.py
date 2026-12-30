"""Shared data types."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Company:
    name: str
    category: str = ""
    careers_url: str = ""
    ats: str = ""            # detected system, e.g. "workday"; "" = unknown, use fallbacks
    ats_url: str = ""        # canonical board URL the adapter reads
    region: str = "IN"       # IN = India based (blank location means India), GL = global
    active: bool = True
    note: str = ""
    origin: str = "config"   # config | sheet | board


@dataclass
class Job:
    company: str
    title: str
    url: str
    location: str = ""
    job_id: str = ""         # the source's own identifier
    posted: date | None = None
    experience: str = ""
    description: str = ""    # used for experience extraction only, never stored
    ats: str = ""
    source: str = ""         # label shown in the Source column
    scope: str = ""          # tenant/board the job_id is unique within
    company_category: str = ""
    region: str = "GL"
    category: str = ""
    city: str = ""
    pending: bool = False    # the description still has to be read, so the experience is not known yet
    detail: dict = field(default_factory=dict)  # adapter data for the optional detail request

    @property
    def uid(self) -> str:
        """Globally unique, stable ID stored in the Job ID column."""
        return f"{self.ats}:{self.scope}:{self.job_id}" if self.job_id else f"url:{self.url}"


@dataclass
class FetchResult:
    jobs: list[Job] = field(default_factory=list)
    complete: bool = True    # False = partial listing, so absent jobs must not be closed
    raw_count: int | None = None  # postings the source reports, before our filters
    adapter: str = ""
    tried: list[str] = field(default_factory=list)
    note: str = ""
    needs_browser: str = ""  # page to open in the headless browser when plain HTTP found nothing
    ats_error: str = ""  # the known careers system failed and a fallback was used instead
    alive: list[str] = field(default_factory=list)  # URLs known to be open even if not listed in `jobs`

    @property
    def raw(self) -> int:
        return self.raw_count if self.raw_count is not None else len(self.jobs)
