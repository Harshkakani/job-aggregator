"""Collapse duplicates: job ID / URL first, then company + normalised title + city."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from urllib.parse import parse_qsl, urlencode, urlsplit

from core.models import Job
from normalize import NOT_STATED, company_key, title_key

_TRACKING = re.compile(r"^(utm_\w+|gh_src|source|src|ref|referrer|lang|locale|iis|iisn|trk|fbclid|gclid|jobboard|codes|feedid)$", re.I)


def url_key(url: str) -> str:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    query = urlencode(sorted((k.lower(), v) for k, v in parse_qsl(parts.query) if not _TRACKING.match(k)))
    # Hash routes identify the job on single-page careers sites.
    frag = parts.fragment if "/" in parts.fragment or "=" in parts.fragment else ""
    return f"{host}{parts.path.rstrip('/')}" + (f"?{query}" if query else "") + (f"#{frag}" if frag else "")


def fuzzy_key(company: str, title: str, city: str) -> str:
    return f"{company_key(company)}|{title_key(title)}|{city.lower()}"


@dataclass
class Record:
    """One output row, possibly backed by several source postings."""

    company: str
    title: str
    category: str
    location: str
    city: str
    experience: str
    posted: date | None
    apply_link: str
    job_id: str
    ats: list[str] = field(default_factory=list)
    sources: list[tuple[str, str]] = field(default_factory=list)  # (label, url)
    uids: set[str] = field(default_factory=set)
    jobs: list[Job] = field(default_factory=list)
    pending: bool = False


def id_keys(job: Job) -> list[str]:
    return [job.uid, "url:" + url_key(job.url)] if job.url else [job.uid]


def merge_jobs(jobs: list[Job]) -> list[Record]:
    parent = list(range(len(jobs)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    seen: dict[str, int] = {}
    for i, job in enumerate(jobs):
        for key in id_keys(job) + ["fz:" + fuzzy_key(job.company, job.title, job.city)]:
            if key in seen:
                a, b = find(seen[key]), find(i)
                parent[max(a, b)] = min(a, b)
            else:
                seen[key] = i
    groups: dict[int, list[Job]] = {}
    for i, job in enumerate(jobs):
        groups.setdefault(find(i), []).append(job)
    return [_to_record(group) for group in groups.values()]


def _to_record(group: list[Job]) -> Record:
    # Employer pages beat boards; then prefer the entry with the most information.
    group = sorted(group, key=lambda j: (j.source.startswith("Board:"), not j.job_id, -len(j.location)))
    lead = group[0]
    rec = Record(lead.company, lead.title, lead.category, lead.location, lead.city, "", None, lead.url, lead.uid, jobs=group)
    for job in group:
        rec.uids.update(id_keys(job))
        if job.experience and rec.experience in ("", NOT_STATED):
            rec.experience = job.experience
        rec.location = rec.location or job.location
        if job.posted and (rec.posted is None or job.posted < rec.posted):
            rec.posted = job.posted
        if job.ats and job.ats not in rec.ats:
            rec.ats.append(job.ats)
        if (job.source, job.url) not in rec.sources:
            rec.sources.append((job.source, job.url))
    rec.pending = rec.experience in ("", NOT_STATED) and any(j.pending for j in group)
    return rec
