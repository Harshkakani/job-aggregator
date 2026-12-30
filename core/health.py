"""Build the Companies and Needs Attention tabs, including the "used to return jobs, now returns none" check."""
from __future__ import annotations

from datetime import datetime

from core.http import registrable_domain
from core.models import Company
from core.pipeline import FAILED, OK, SKIPPED, Outcome
from sheets.state import to_serial


def _number(value) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def company_rows(companies: list[Company], outcomes: list[Outcome], latest: dict[str, dict], now: datetime) -> list[list]:
    """Columns follow sheets.store.COMPANY_HEADERS."""
    done = {o.company.name: o for o in outcomes}
    rows = []
    for c in companies:
        old, o = latest.get(c.name, {}), done.get(c.name)
        # c.active already combines the config file with the user's choice; re-check in case the user edited it during the run.
        active = "Y" if c.active and str(old.get("Active (Y/N)", "")).strip().upper() != "N" else "N"
        if c.ats == "gmail":
            active = "Y" if c.active else "N"
        adapter, status = old.get("Adapter used", ""), old.get("Last status", "")
        found, raw, last_ok, best = old.get("Jobs found", ""), old.get("All postings seen", ""), old.get("Last OK (IST)", ""), old.get("Last non-zero count", "")
        if active == "N":
            status = "Inactive" + (f": {c.note}" if c.note else "")
        elif o is None:
            status = status or "Not run yet"
        elif o.state == OK:
            adapter, found, raw, last_ok = o.adapter, len(o.relevant), o.raw, to_serial(now)
            status = "OK" + (f" ({o.note})" if o.note else "" if o.raw else " (no openings listed)")
            best = o.raw or best
        elif o.state == FAILED:
            status = "FAILED: " + o.reason[:200]
        elif not status or status == "Not run yet" or "rate limited" in o.reason or status.startswith(("Waiting", "FAILED: blocked by site - HTTP 429")):
            status = "Waiting: " + o.reason
        rows.append([c.name, c.category, c.careers_url, c.ats or "unknown", adapter, status, found, active, raw, last_ok, best, c.ats_url])
    return rows


def check_rows(company_table: list[list], now: datetime, fresh_days: int = 3) -> list[list]:
    """Sources that gave no usable listing lately, for the user to look at by hand. Built from company_rows() output."""
    today, rows = to_serial(now), []
    for name, category, careers, _, adapter, status, _, active, raw, last_ok, _, ats_url in company_table:
        if active != "Y":
            continue
        link = ats_url if str(careers).rstrip("/").count("/") <= 2 and ats_url else careers or ats_url
        if not isinstance(last_ok, (int, float)) or today - last_ok > fresh_days:
            rows.append([name, category, link, "No careers page" if "no careers page" in str(status) else "Could not read"])
        elif not _number(raw) and (adapter in ("playwright", "html", "generic") or str(status).startswith("FAILED")):
            rows.append([name, category, link, "No openings seen"])
    return sorted(rows, key=lambda r: (r[3], r[1], r[0].lower()))


def attention_rows(companies: list[Company], outcomes: list[Outcome], latest: dict[str, dict], old_rows: list[dict], now: datetime) -> list[list]:
    """Columns follow sheets.store.ATTENTION_HEADERS. Sources not read in this run keep their earlier entry."""
    first = {(str(r["Company / source"]), str(r["Type"])): r for r in old_rows}
    rows, stamp = [], to_serial(now)

    def add(name: str, kind: str, reason: str, tried: str, url: str) -> None:
        old = first.get((name, kind))
        rows.append([name, kind, reason[:500], tried[:900], url, old["First flagged (IST)"] if old else stamp, stamp])
    by_adapter: dict[str, list[int]] = {}
    for o in outcomes:
        c, before = o.company, _number(latest.get(o.company.name, {}).get("Last non-zero count"))
        if o.state == FAILED:
            add(c.name, "Failed", o.reason, "; ".join(o.tried) or c.ats, c.careers_url or c.ats_url)
        elif o.state == OK and o.raw == 0:
            if before:
                add(c.name, "Zero jobs (had some before)", f"Returned 0 postings; it last returned {before}. The site may have changed.", o.adapter, c.careers_url or c.ats_url)
            elif not o.structured:
                add(c.name, "No openings found", "The careers page loads but no job titles were recognised. It may simply have no openings.", "; ".join(o.tried), c.careers_url)
        if o.state == OK:
            stats = by_adapter.setdefault(o.adapter, [0, 0])
            stats[0] += o.raw
            stats[1] += before
    for adapter, (current, before) in by_adapter.items():
        if current == 0 and before > 0:
            add(f"Adapter: {adapter}", "Adapter returned nothing", f"Every {adapter} source returned 0 postings; before it was {before}. The adapter probably needs fixing.", adapter, "")
    limited: dict[str, list[str]] = {}
    for o in outcomes:
        if o.state == SKIPPED and o.reason.startswith("rate limited"):
            limited.setdefault(registrable_domain(o.company.ats_url or o.company.careers_url), []).append(o.company.name)
    for domain, names in limited.items():
        add(f"Domain: {domain}", "Rate limited", f"HTTP 429: the site limited this run, so {len(names)} sources on it were not read. "
            "They go first in later runs.", "slower pace, one pause, then stopped. Waiting: " + ", ".join(sorted(names)), f"https://{domain}")
    handled = {o.company.name for o in outcomes if o.state != SKIPPED}
    active = {c.name for c in companies if c.active}
    for (name, kind), old in first.items():
        if name in active and name not in handled:
            rows.append([old[k] for k in ("Company / source", "Type", "Reason", "What was tried", "URL", "First flagged (IST)", "Last checked (IST)")])
    order = {"Adapter returned nothing": 0, "Zero jobs (had some before)": 1, "Rate limited": 2, "Failed": 2}
    return sorted(rows, key=lambda r: (order.get(r[1], 3), str(r[0]).lower()))
