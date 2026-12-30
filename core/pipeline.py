"""Fetch every source in parallel, then filter and enrich. No Google Sheets code here."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from adapters import REGISTRY, Context
from config import BROWSER_EVERY, BROWSER_TIMEOUT, BROWSER_WORKERS, DETAIL_BUDGET, EXPERIENCE_YEARS, FETCH_BUDGET, FULL_SCAN_EVERY, LANE_WIDTH, SOURCE_TIMEOUT
from core.browser import Browser
from core.http import Blocked, CrawlDelay, FetchError, Http, HttpStatus, NetworkError, RobotsDisallowed, registrable_domain
from core.models import Company, FetchResult, Job
from dedupe import Record, id_keys, url_key
from detect.crawl import detect
from normalize import NOT_STATED, categorise, experience_range, extract_experience, fits_experience, is_relevant, locate

log = logging.getLogger("pipeline")

OK, FAILED, SKIPPED = "ok", "failed", "skipped"


@dataclass
class Outcome:
    company: Company
    state: str = SKIPPED
    reason: str = ""
    tried: list[str] = field(default_factory=list)
    adapter: str = ""
    raw: int = 0
    relevant: list[Job] = field(default_factory=list)
    complete: bool = False
    structured: bool = True
    alive: list[str] = field(default_factory=list)
    note: str = ""
    seconds: float = 0.0
    needs_browser: str = ""
    ats_error: str = ""

    @property
    def label(self) -> str:
        return source_label(self.company)


def source_label(company: Company) -> str:
    return f"Board: {company.name}" if company.origin == "board" else company.name


def slot(name: str, every: int) -> int:
    """Spread periodic work evenly over the hours."""
    return int(hashlib.md5(name.encode()).hexdigest(), 16) % every


@dataclass
class Plan:
    """What the previous run knew about each source, used for scheduling."""

    now: datetime
    full: bool = False                               # force a complete read of everything
    previous: dict[str, dict] = field(default_factory=dict)  # company -> {"adapter": str, "last_ok": datetime|None}

    def skip_reason(self, company: Company) -> str:
        prev = self.previous.get(company.name) or {}
        last = prev.get("last_ok")
        adapter = REGISTRY.get(company.ats)
        gap = getattr(adapter, "MIN_SECONDS", 0)
        if gap and last and (self.now.replace(tzinfo=None) - last).total_seconds() < gap:
            return "crawl-delay: read less than an hour ago"
        if self.full:
            return ""
        if prev.get("adapter") in ("playwright", "html") and prev.get("empty") and last and self.now.hour % BROWSER_EVERY != slot(company.name, BROWSER_EVERY):
            if self.now.replace(tzinfo=None) - last < timedelta(hours=BROWSER_EVERY + 1):
                return f"browser source: read every {BROWSER_EVERY} hours"
        return ""

    def incremental(self, company: Company) -> bool:
        return not self.full and self.now.hour % FULL_SCAN_EVERY != slot(company.name, FULL_SCAN_EVERY)


async def fetch_one(ctx: Context, company: Company) -> tuple[FetchResult, str]:
    """Known ATS adapter first, then the generic fallbacks on the careers page."""
    tried: list[str] = []
    error: Exception | None = None
    if company.ats and company.ats != "generic":
        adapter = REGISTRY.get(company.ats)
        if adapter is None:
            tried.append(f"{company.ats}: no adapter")
        else:
            try:
                result = await adapter.fetch(ctx, company)
                result.adapter = result.adapter or company.ats
                return result, company.ats
            except (FetchError, KeyError, TypeError, ValueError, AttributeError, IndexError) as exc:
                if isinstance(exc, CrawlDelay):
                    raise SourceFailed(exc, tried)
                error = exc
                tried.append(f"{company.ats}: {describe(exc)}")
        if company.origin == "board" or not company.careers_url or company.careers_url == company.ats_url:
            raise SourceFailed(error or FetchError(f"no adapter for {company.ats}"), tried)
        if registrable_domain(company.careers_url) == registrable_domain(company.ats_url or company.careers_url) and isinstance(error, (Blocked, RobotsDisallowed)):
            raise SourceFailed(error, tried)  # same site: a block is final
    if not company.careers_url:
        raise SourceFailed(error or FetchError("no careers page found"), tried)
    page = Company(**{**company.__dict__, "ats": "generic", "ats_url": company.ats_url if company.ats == "generic" else ""})
    try:
        result = await REGISTRY["generic"].fetch(ctx, page)
    except (FetchError, KeyError, TypeError, ValueError, AttributeError) as exc:
        raise SourceFailed(error or exc, tried + [f"careers page: {describe(exc)}"]) from exc
    result.tried = tried + result.tried
    if error is not None and not result.jobs and not result.needs_browser:
        raise SourceFailed(error, result.tried)
    if error is not None:  # a fallback never proves that a job has gone
        result.ats_error, result.complete = describe(error), False
    return result, "generic"


class SourceFailed(Exception):
    def __init__(self, cause: Exception, tried: list[str]):
        super().__init__(describe(cause))
        self.cause, self.tried = cause, tried


def describe(exc: Exception | None) -> str:
    if isinstance(exc, FetchError):
        return f"{exc.kind} - {str(exc)[:220]}"
    return f"unexpected page format ({type(exc).__name__}: {str(exc)[:120]})"


def select(company: Company, jobs: list[Job]) -> list[Job]:
    """Title and location filter; sets city, category and source label."""
    out = []
    for job in jobs:
        if not is_relevant(job.title, job.company_category):
            continue
        place = locate(job.location, job.region)
        if not place.keep and not job.detail.get("in_scope"):
            continue
        job.city, job.category, job.source = place.city, categorise(job.title, job.company_category), source_label(company)
        if not job.location and place.country:
            job.location = place.country
        out.append(job)
    return out


async def run_source(ctx: Context, company: Company, plan: Plan) -> Outcome:
    out, began = Outcome(company), time.monotonic()
    out.reason = plan.skip_reason(company)
    if out.reason:
        return out
    try:
        if not company.ats and company.origin == "sheet":
            found = await detect(ctx.http, company.careers_url)
            company.ats, company.ats_url = found.ats, found.ats_url
            company.careers_url = found.careers_url or company.careers_url
            out.tried += found.tried
        mine = Context(ctx.http, ctx.browser, plan.incremental(company), ctx.today, ctx.state)
        result, _ = await asyncio.wait_for(fetch_one(mine, company), SOURCE_TIMEOUT)
        out.state, out.adapter, out.raw, out.complete, out.note = OK, result.adapter, result.raw, result.complete, result.note
        out.structured = REGISTRY[company.ats].structured if company.ats in REGISTRY and result.adapter == company.ats else result.adapter == "json-ld"
        out.alive, out.tried, out.needs_browser = result.alive, out.tried + result.tried, result.needs_browser
        out.ats_error = result.ats_error
        out.relevant = select(company, result.jobs)
    except SourceFailed as exc:
        out.state, out.reason, out.tried = (SKIPPED if isinstance(exc.cause, CrawlDelay) else FAILED), str(exc), out.tried + exc.tried
    except FetchError as exc:
        out.state, out.reason = FAILED, describe(exc)
    except asyncio.TimeoutError:
        out.state, out.reason = FAILED, f"timed out after {SOURCE_TIMEOUT}s"
    except asyncio.CancelledError:
        out.state, out.reason = SKIPPED, "run time budget reached; will be read next run"
        out.seconds = time.monotonic() - began
        return out
    except Exception as exc:  # one bad site must never stop the run
        log.exception("unexpected failure in %s", company.name)
        out.state, out.reason = FAILED, describe(exc)
    out.seconds = time.monotonic() - began
    return out


async def run_browser(ctx: Context, out: Outcome) -> None:
    """Last fallback for one source whose page needs JavaScript."""
    began = time.monotonic()
    try:
        page = Company(**{**out.company.__dict__, "ats": "generic"})
        result = await asyncio.wait_for(REGISTRY["generic"].fetch_browser(ctx, page, out.needs_browser, out.tried), BROWSER_TIMEOUT)
        out.adapter, out.raw, out.tried, out.structured, out.note = result.adapter, result.raw, result.tried, False, result.note
        out.relevant = select(out.company, result.jobs)
        if out.ats_error and not result.jobs:
            out.state, out.reason = FAILED, out.ats_error
    except (asyncio.TimeoutError, FetchError) as exc:
        reason = describe(exc) if isinstance(exc, FetchError) else f"timed out after {BROWSER_TIMEOUT}s"
        out.state, out.reason, out.adapter, out.tried = FAILED, f"browser: {reason}", "playwright", out.tried + [f"Playwright: {reason}"]
    except Exception as exc:
        out.state, out.reason, out.adapter, out.tried = FAILED, describe(exc), "playwright", out.tried + ["Playwright: error"]
    out.seconds += time.monotonic() - began


async def fetch_all(ctx: Context, companies: list[Company], plan: Plan, budget: float = FETCH_BUDGET) -> list[Outcome]:
    lanes: dict[str, list[Company]] = {}
    for company in companies:
        lanes.setdefault(registrable_domain(company.ats_url or company.careers_url or company.name), []).append(company)
    outcomes: list[Outcome] = []
    deadline = time.monotonic() + budget
    gate = asyncio.Semaphore(120)
    waiting: asyncio.Queue[Outcome | None] = asyncio.Queue()

    async def worker(queue: list[Company]) -> None:
        while queue:
            company = queue.pop(0)
            left = deadline - time.monotonic()
            if left <= 1:
                outcomes.append(Outcome(company, reason="run time budget reached; will be read next run"))
                report(outcomes[-1])
                continue
            async with gate:
                task = asyncio.ensure_future(run_source(ctx, company, plan))
                done, _ = await asyncio.wait({task}, timeout=left)
                if not done:
                    task.cancel()
                outcomes.append(await task)
            o = outcomes[-1]
            if o.needs_browser and ctx.browser is not None:
                waiting.put_nowait(o)
                continue
            report(o)

    def report(o: Outcome) -> None:
        log.info("%-7s %-34s %-14s raw=%-5d relevant=%-4d %5.1fs %s", o.state, o.company.name[:34], o.adapter or o.company.ats, o.raw, len(o.relevant), o.seconds, o.reason[:110])

    jobs = []
    for queue in lanes.values():
        # Sources that have waited longest go first, so a full lane still covers everyone over a few runs.
        queue.sort(key=lambda c: (plan.previous.get(c.name) or {}).get("last_ok") or datetime.min)
        jobs += [worker(queue) for _ in range(min(LANE_WIDTH, len(queue)))]

    async def browser_worker() -> None:
        while (o := await waiting.get()) is not None:
            if deadline - time.monotonic() > 15:
                await run_browser(ctx, o)
            else:
                o.state, o.reason = SKIPPED, "browser queue: run time budget reached; will be read in a later run"
            report(o)
    viewers = [asyncio.ensure_future(browser_worker()) for _ in range(BROWSER_WORKERS if ctx.browser else 0)]
    await asyncio.gather(*jobs)
    for _ in viewers:
        waiting.put_nowait(None)
    await asyncio.gather(*viewers)
    return outcomes


async def enrich(ctx: Context, outcomes: list[Outcome], known: dict[str, str], budget: float = DETAIL_BUDGET) -> int:
    """Read the description of jobs whose experience requirement is not known yet; it also gives the full location and date.
    `known` maps job keys to the experience found in earlier runs, so no description is read twice. Jobs that do not fit in
    the time budget stay `pending` and are read by a later run. Returns how many were read."""
    lanes: dict[str, list[tuple[Outcome, Job]]] = {}
    for out in outcomes:
        for job in out.relevant:
            stated = experience_range(job.experience) and job.experience
            earlier = next((known[k] for k in id_keys(job) if known.get(k)), "")
            job.experience = stated or extract_experience(job.title) or extract_experience(job.description) or earlier
            adapter = REGISTRY.get(job.ats)
            if job.experience:
                if not earlier and not job.location and adapter and adapter.has_detail and fits_experience(job.experience, job.title, *EXPERIENCE_YEARS):
                    lanes.setdefault(registrable_domain(job.url), []).append((out, job))
                continue
            if adapter and adapter.has_detail:  # a listing often carries only a short summary, so read the full text
                job.pending = True
                lanes.setdefault(registrable_domain(job.url), []).append((out, job))
            else:
                job.experience = NOT_STATED
    deadline, count = time.monotonic() + budget, 0

    async def lane(items) -> None:
        nonlocal count
        refused = False
        for out, job in items:
            left = deadline - time.monotonic()
            if left <= 0:
                return
            if not refused:
                try:
                    await asyncio.wait_for(REGISTRY[job.ats].detail(ctx, job), min(left + 1, 45))
                    count += 1
                except (FetchError, asyncio.TimeoutError, KeyError, TypeError, ValueError, AttributeError) as exc:
                    log.debug("detail failed for %s: %s", job.url, exc)
                    if isinstance(exc, CrawlDelay) or isinstance(exc, asyncio.TimeoutError):
                        continue
                    refused = isinstance(exc, (Blocked, RobotsDisallowed))
            stated = experience_range(job.experience) and job.experience  # the listing or page data may give it directly
            job.experience, job.pending = stated or extract_experience(job.description) or NOT_STATED, False
    await asyncio.gather(*(lane(items) for items in lanes.values()))
    for out in outcomes:
        out.relevant = select(out.company, out.relevant)  # a fuller location or title can change the verdict
    return count


def split_by_experience(records: list[Record]) -> tuple[list[Record], list[Record], list[Record]]:
    """(wanted, outside the experience range, still waiting for their description)"""
    keep, drop, wait = [], [], []
    for rec in records:
        (wait if rec.pending else keep if fits_experience(rec.experience, rec.title, *EXPERIENCE_YEARS) else drop).append(rec)
    return keep, drop, wait
