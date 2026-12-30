from datetime import datetime

from core.health import attention_rows, company_rows
from core.http import Blocked, CrawlDelay
from core.models import Company, FetchResult, Job
from core.pipeline import FAILED, OK, SKIPPED, Outcome, Plan, run_source, select
from adapters import REGISTRY, Context
from main import merge_sheet_companies
from sheets.store import ATTENTION_HEADERS, COMPANY_HEADERS

NOW = datetime(2026, 12, 30, 9, 0)


def make(name="Acme", ats="greenhouse", **kw):
    return Company(name, "PE funds active in India", "https://acme.test/careers", ats, "https://boards.greenhouse.io/acme", **kw)


def test_select_filters_title_and_place():
    def job(title, place):
        return Job("Acme", title, "https://x.test/1", place, "1", ats="greenhouse", region="GL")
    kept = select(make(), [job("Valuation Analyst", "Mumbai"), job("Valuation Analyst", "London"), job("Sales Manager", "Mumbai")])
    assert [(j.title, j.city) for j in kept] == [("Valuation Analyst", "Mumbai")]


async def test_blocked_source_does_not_escalate_to_fallbacks(monkeypatch):
    async def blocked(ctx, company):
        raise Blocked("https://acme.test")

    async def never(ctx, company):
        raise AssertionError("fallback was tried after a block")
    company = make()
    company.careers_url, company.ats_url = "https://www.acme.com/careers", "https://jobs.acme.com"
    monkeypatch.setattr(REGISTRY["greenhouse"], "fetch", blocked)
    monkeypatch.setattr(REGISTRY["generic"], "fetch", never)
    out = await run_source(Context(None), company, Plan(NOW))
    assert out.state == FAILED and "blocked" in out.reason


async def test_crawl_delay_is_a_skip_not_a_failure(monkeypatch):
    async def wait(ctx, company):
        raise CrawlDelay("asks for 3600s")
    company = make(origin="board")
    monkeypatch.setattr(REGISTRY["greenhouse"], "fetch", wait)
    assert (await run_source(Context(None), company, Plan(NOW))).state == SKIPPED


async def test_unexpected_error_is_contained(monkeypatch):
    async def boom(ctx, company):
        raise RuntimeError("boom")
    monkeypatch.setattr(REGISTRY["greenhouse"], "fetch", boom)
    assert (await run_source(Context(None), make(), Plan(NOW))).state == FAILED


def test_health_check_flags_zero_after_nonzero_and_keeps_active_flag():
    company = make()
    out = Outcome(company, OK, adapter="greenhouse", raw=0)
    latest = {"Acme": dict.fromkeys(COMPANY_HEADERS, "") | {"Active (Y/N)": "Y", "Last non-zero count": 12}}
    kinds = {r[1] for r in attention_rows([company], [out], latest, [], NOW)}
    assert kinds == {"Zero jobs (had some before)", "Adapter returned nothing"}
    row = dict(zip(COMPANY_HEADERS, company_rows([company], [out], latest, NOW)[0]))
    assert row["Last non-zero count"] == 12 and row["Active (Y/N)"] == "Y"


def test_attention_keeps_first_flagged_and_unread_sources():
    company, other = make(), make("Other")
    old = [dict(zip(ATTENTION_HEADERS, ["Acme", "Failed", "x", "", "", 100, 100])), dict(zip(ATTENTION_HEADERS, ["Other", "Failed", "y", "", "", 90, 90]))]
    rows = attention_rows([company, other], [Outcome(company, FAILED, "http error - HTTP 500")], {}, old, NOW)
    assert {r[0]: r[5] for r in rows} == {"Acme": 100, "Other": 90}


def test_sheet_rows_can_switch_off_and_add_companies():
    def row(name, active, url=""):
        return dict.fromkeys(COMPANY_HEADERS, "") | {"Company": name, "Active (Y/N)": active, "Careers URL": url, "Detected ATS": "unknown"}
    merged = {c.name: c for c in merge_sheet_companies([make()], [row("Acme", "n"), row("Mine", "", "https://mine.test/careers"), row("No link", "Y")])}
    assert not merged["Acme"].active and "No link" not in merged
    assert merged["Mine"].active and merged["Mine"].origin == "sheet" and merged["Mine"].ats == ""


def test_result_counts_default_to_jobs():
    assert FetchResult([Job("A", "B", "u")]).raw == 1


async def test_fallback_after_ats_failure_never_counts_as_a_complete_read(monkeypatch):
    async def blocked(ctx, company):
        raise Blocked("HTTP 429")

    async def page(ctx, company):
        return FetchResult([Job("Acme", "Valuation Analyst", "https://acme.test/1", "Mumbai")], adapter="html")
    monkeypatch.setattr(REGISTRY["greenhouse"], "fetch", blocked)
    monkeypatch.setattr(REGISTRY["generic"], "fetch", page)
    out = await run_source(Context(None), make(), Plan(NOW))
    assert out.state == OK and out.raw == 1 and not out.complete and "blocked" in out.ats_error


async def test_closed_domain_leaves_the_rest_for_a_later_run(monkeypatch):
    from core.health import attention_rows, company_rows
    from core.http import RateLimited
    from core.pipeline import SKIPPED, fetch_all

    async def closed(ctx, company):
        raise RateLimited("greenhouse.io answered HTTP 429 twice")
    monkeypatch.setattr(REGISTRY["greenhouse"], "fetch", closed)
    company = make()
    company.ats_url = "https://boards.greenhouse.io/acme"
    out = await fetch_all(Context(None), [company], Plan(NOW), budget=100)
    assert [o.state for o in out] == [SKIPPED]
    rows = attention_rows([company], out, {}, [], NOW)
    assert rows[0][:2] == ["Domain: greenhouse.io", "Rate limited"] and "Acme" in rows[0][3]
    assert "rate limited" in company_rows([company], out, {"Acme": {"Last status": "OK"}}, NOW)[0][5]


async def test_experience_is_read_once_and_unread_jobs_wait(monkeypatch):
    from core.pipeline import enrich, split_by_experience
    from dedupe import merge_jobs
    calls = []

    async def detail(ctx, job):
        calls.append(job.title)
        job.description = "Requires 8-10 years of experience"
    monkeypatch.setattr(REGISTRY["generic"], "detail", detail)

    def outcome():
        job = Job("Acme", "Valuation Analyst", "https://acme.test/jobs/1", "Mumbai", "1", ats="generic", scope="acme")
        return Outcome(make(ats="generic"), OK, relevant=[job])
    out = outcome()
    await enrich(Context(None), [out], {}, budget=0)
    assert not calls and [len(x) for x in split_by_experience(merge_jobs(out.relevant))] == [0, 0, 1]
    out = outcome()
    await enrich(Context(None), [out], {}, budget=9)
    assert len(calls) == 1 and [len(x) for x in split_by_experience(merge_jobs(out.relevant))] == [0, 1, 0]
    out = outcome()
    await enrich(Context(None), [out], {"generic:acme:1": "8-10 years"}, budget=9)
    assert len(calls) == 1 and [len(x) for x in split_by_experience(merge_jobs(out.relevant))] == [0, 1, 0]


def test_check_list_shows_unread_and_empty_companies_only():
    from core.health import check_rows
    companies = [make("Bad", ats=""), make("Empty", ats="generic"), make("Good")]
    outcomes = [Outcome(companies[0], FAILED, "http error"), Outcome(companies[1], OK, adapter="html"), Outcome(companies[2], OK, adapter="greenhouse")]
    assert [(r[0], r[3]) for r in check_rows(company_rows(companies, outcomes, {}, NOW), NOW)] == [("Bad", "Could not read"), ("Empty", "No openings seen")]
