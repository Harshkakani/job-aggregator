"""Finance job aggregator. Usage:
  python main.py                 full run: fetch, dedupe, write to the Google Sheet
  python main.py --dry-run       fetch and dedupe only; writes out/jobs.csv and out/report.json, never touches the Sheet
  python main.py --only "KPMG"   limit to companies whose name contains the text (repeatable)
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import logging
import os
import sys
import time
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

from adapters import REGISTRY, Context
from adapters.gmail_alerts import enabled as gmail_enabled
from config import CLOSE_GRACE_HOURS, FETCH_BUDGET, load_boards, load_companies
from core.browser import Browser
from core.health import attention_rows, check_rows, company_rows
from core.http import Http
from core.models import Company
from core.pipeline import FAILED, OK, Plan, enrich, fetch_all, split_by_experience
from dedupe import merge_jobs, url_key
from normalize import NOT_STATED
from normalize.text import IST
from sheets.state import HEADERS, diff, from_serial, index_rows, new_row, to_serial

log = logging.getLogger("main")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="do not read or write the Google Sheet")
    ap.add_argument("--only", action="append", default=[], help="company name filter")
    ap.add_argument("--ats", action="append", default=[], help="ATS filter")
    ap.add_argument("--full", action="store_true", help="read every board completely, ignoring the hourly rotation")
    ap.add_argument("--budget", type=float, default=FETCH_BUDGET, help="seconds allowed for fetching")
    ap.add_argument("--detail-budget", type=float, default=None, help="seconds allowed for reading job descriptions")
    ap.add_argument("--no-browser", action="store_true")
    return ap.parse_args(argv)


def merge_sheet_companies(companies: list[Company], table: list[dict]) -> list[Company]:
    """Honour Active = N from the Companies tab and pick up companies the user added there."""
    by_name = {c.name.lower(): c for c in companies}
    for row in table:
        name = str(row["Company"]).strip()
        active = str(row["Active (Y/N)"]).strip().upper() != "N"
        known = by_name.get(name.lower())
        if known:
            if known.ats != "gmail":  # that one is switched by the GMAIL_ENABLED setting
                known.active = known.active and active
        elif name and str(row["Careers URL"]).startswith("http"):
            extra = Company(name, str(row["Category"]) or "Added by you", str(row["Careers URL"]), str(row["Detected ATS"]).replace("unknown", ""),
                            str(row["ATS board URL"]), "IN", active, origin="sheet")
            companies.append(extra)
            by_name[name.lower()] = extra
    return companies


async def run(args) -> int:
    began, now = time.monotonic(), datetime.now(IST).replace(microsecond=0)
    companies = load_companies() + load_boards()
    for c in companies:
        if c.ats == "gmail":
            c.active, c.note = gmail_enabled(), "off until the README's Gmail steps are done"
    store, rows, table, old_attention, filtered = None, [], [], [], []
    if not args.dry_run:
        from sheets import SheetStore
        store = SheetStore(os.environ["GOOGLE_SHEET_ID"])
        store.ensure_tabs()
        rows, table, old_attention = store.read_jobs(), store.read_table("Companies"), store.read_table("Needs Attention")
        filtered = store.read_table("Filtered Out")
        companies = merge_sheet_companies(companies, table)
    previous = {str(r["Company"]): {"adapter": r["Adapter used"], "last_ok": from_serial(r["Last OK (IST)"]),
                                  "empty": r["Adapter used"] == "playwright" or not r["All postings seen"]} for r in table}
    for r in table:
        if r["Detected ATS"] in REGISTRY and r["Detected ATS"] != "generic" and r["Adapter used"] in ("playwright", "html") and not r["All postings seen"]:
            previous[str(r["Company"])].update(last_ok=None, adapter="")  # only a fallback answered, with nothing: its real system is still unread
    old_url = {str(r["Company"]): str(r["ATS board URL"]) for r in table}
    for c in companies:
        if c.name in previous and c.ats_url and c.ats_url != old_url[c.name]:
            previous[c.name].update(last_ok=None, adapter="")  # its careers address was corrected since the last read
    chosen = [c for c in companies if c.active and (not args.only or any(o.lower() in c.name.lower() for o in args.only))
              and (not args.ats or c.ats in args.ats)]
    plan = Plan(now, args.full, previous)
    log.info("run started: %d active sources", len(chosen))

    async with Http() as http:
        browser = None if args.no_browser else Browser(http)
        ctx = Context(http, browser, today=now.date())
        try:
            outcomes = await fetch_all(ctx, chosen, plan, args.budget)
            extra = {} if args.detail_budget is None else {"budget": args.detail_budget}
            known = {str(r["Key"]): str(r["Experience (as posted)"]) for r in filtered}
            known |= {key: str(row["Experience (as posted)"]) for key, row in index_rows(rows).items()}
            read = await enrich(ctx, outcomes, known, **extra)
        finally:
            if browser:
                await browser.close()
        requests = http.requests
    jobs = [j for o in outcomes for j in o.relevant]
    found = merge_jobs(jobs)
    records, dropped, waiting = split_by_experience(found)
    checked = {o.label: o.structured for o in outcomes if o.state == OK and o.complete}
    alive = {url_key(u) for o in outcomes for u in o.alive}
    raw = sum(o.raw for o in outcomes)
    failed = [o for o in outcomes if o.state == FAILED]
    log.info("fetched %d postings with %d requests; %d relevant, %d after dedupe, %d descriptions read; %d sources failed",
             raw, requests, len(jobs), len(found), read, len(failed))
    log.info("experience filter: %d kept (%d not stated), %d outside the range, %d waiting for their description", len(records),
             sum(r.experience == NOT_STATED for r in records), len(dropped), len(waiting))

    if store is None:
        write_dry_run(records, outcomes, now)
    else:
        # Sources with zero postings now but some before are suspicious, unless a structured feed says so explicitly.
        suspicious = {o.label for o in outcomes if o.state == OK and not o.structured and o.raw == 0}
        changes = diff(rows, records, {k: v for k, v in checked.items() if k not in suspicious}, now, timedelta(hours=CLOSE_GRACE_HOURS), alive,
                       read={o.label for o in outcomes if o.state == OK and o.raw})
        store.write_job_changes(changes.updated)
        store.append_jobs(changes.new)
        today = store.write_today(now)
        latest = {str(r["Company"]): r for r in store.read_table("Companies")}  # re-read: the user may have edited it meanwhile
        overview = company_rows(companies, outcomes, latest, now)
        store.write_companies(overview)
        store.write_check(check_rows(overview, now))
        store.write_filtered(filtered_rows(filtered, dropped, now))
        store.write_attention(attention_rows(companies, outcomes, latest, old_attention, now))
        errors = Counter(o.reason.split(" - ")[0][:40] for o in failed)
        store.append_runlog([to_serial(now), round(time.monotonic() - began), raw, len(changes.new), len(changes.closed), len(failed), len(records),
                             sum(o.state == OK for o in outcomes), len(failed), os.environ.get("RUN_TRIGGER", "local"),
                             f"{len(changes.reopened)} reopened; {today} in Today; failures: " + ", ".join(f"{k} {v}" for k, v in errors.most_common(6))])
        log.info("sheet updated: %d new, %d closed, %d reopened, %d in Today", len(changes.new), len(changes.closed), len(changes.reopened), today)
    log.info("done in %.0fs", time.monotonic() - began)
    return 0 if any(o.state == OK for o in outcomes) else 1


def filtered_rows(old: list[dict], dropped, now: datetime, keep_days: int = 30) -> list[list]:
    """Remember what was filtered out and why, so that its description is not read again every hour."""
    stamp, table = to_serial(now), {}
    for r in old:
        if isinstance(r["Last seen (IST)"], (int, float)) and stamp - r["Last seen (IST)"] <= keep_days:
            table[str(r["Key"])] = [r["Key"], r["Company"], r["Title"], r["Experience (as posted)"], r["Last seen (IST)"]]
    for rec in dropped:
        for job in rec.jobs:
            table[job.uid] = [job.uid, rec.company, rec.title, rec.experience, stamp]
    return list(table.values())


def write_dry_run(records, outcomes, now) -> None:
    out = Path("out")
    out.mkdir(exist_ok=True)
    with open(out / "jobs.csv", "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(HEADERS[:14])
        for rec in records:
            row = new_row(rec, now)
            row[0] = row[12] = now.strftime("%Y-%m-%d %H:%M")
            row[6] = rec.posted.isoformat() if rec.posted else ""
            writer.writerow(row)
    report = [dict(company=o.company.name, category=o.company.category, ats=o.company.ats, adapter=o.adapter, state=o.state, raw=o.raw,
                   relevant=len(o.relevant), complete=o.complete, seconds=round(o.seconds, 1), reason=o.reason, tried=o.tried) for o in outcomes]
    (out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    log.info("dry run: wrote out/jobs.csv and out/report.json; the Google Sheet was not touched")


def main(argv=None) -> int:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", stream=sys.stdout)
    for noisy in ("httpx", "httpcore", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
