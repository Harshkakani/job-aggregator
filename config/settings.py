"""Run settings and the company/board lists."""
from __future__ import annotations

import csv
from pathlib import Path

from core.models import Company

HERE = Path(__file__).parent
FETCH_BUDGET = 8 * 60          # seconds for all fetching; anything unfinished is picked up by the next run
SOURCE_TIMEOUT = 300           # seconds for one company
LANE_WIDTH = 3                 # companies fetched at once on a shared ATS domain (requests stay at 1/second)
DETAIL_BUDGET = 75             # seconds for reading descriptions of new jobs
FULL_SCAN_EVERY = 6            # very large boards are read completely every N hours, and newest-first in between
BROWSER_EVERY = 6              # companies that need the headless browser are read every N hours
BROWSER_WORKERS = 8
BROWSER_TIMEOUT = 80           # seconds for one page, including the 1 request/second waits
EXPERIENCE_YEARS = (1, 5)      # keep a job only if its experience range contains one of these years
CLOSE_GRACE_HOURS = 48         # HTML-scraped jobs close after this long without a sighting

COMPANY_FIELDS = ["company", "category", "careers_url", "ats", "ats_url", "region", "active", "note"]


def load_companies(path: Path = HERE / "companies.csv") -> list[Company]:
    with open(path, encoding="utf-8", newline="") as fh:
        return [Company(r["company"].strip(), r["category"], r["careers_url"], r["ats"], r["ats_url"], r["region"] or "IN",
                        r["active"].strip().upper() != "N", r["note"]) for r in csv.DictReader(fh)]


def load_boards(path: Path = HERE / "boards.csv") -> list[Company]:
    with open(path, encoding="utf-8", newline="") as fh:
        return [Company(r["name"], "Job boards", r["url"], r["adapter"], r["url"], "GL", r["active"].upper() != "N", origin="board") for r in csv.DictReader(fh)]


def save_companies(companies: list[Company], path: Path = HERE / "companies.csv") -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        out = csv.writer(fh, lineterminator="\n")
        out.writerow(COMPANY_FIELDS)
        for c in companies:
            out.writerow([c.name, c.category, c.careers_url, c.ats, c.ats_url, c.region, "Y" if c.active else "N", c.note])
