"""Pure logic: compare what is in the All Jobs tab with what this run fetched."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from dedupe import Record, fuzzy_key, url_key
from normalize import locate

HEADERS = ["First seen (IST)", "Company", "Title", "Category", "Location", "Experience (as posted)", "Posted date", "Source", "ATS",
           "Apply link", "Job ID", "Status", "Last seen", "Closed on", "My status", "Notes"]
OWNED = 14  # columns A..N are ours; O and P (My status, Notes) belong to the user and are never written
EPOCH = datetime(1899, 12, 30)


def to_serial(value) -> float | int | str:
    if not value:
        return ""
    if isinstance(value, datetime):
        delta = value.replace(tzinfo=None) - EPOCH
        return round(delta.days + delta.seconds / 86400, 6)
    return (datetime(value.year, value.month, value.day) - EPOCH).days


def from_serial(value) -> datetime | None:
    return EPOCH + timedelta(days=float(value)) if isinstance(value, (int, float)) and value else None


def source_cell(sources: list[tuple[str, str]]) -> str:
    return "\n".join(f"{label} | {url}" for label, url in sources[:15])


def parse_sources(cell: str) -> list[tuple[str, str]]:
    out = []
    for line in str(cell or "").splitlines():
        label, sep, url = line.rpartition(" | ")
        if sep:
            out.append((label.strip(), url.strip()))
    return out


@dataclass
class Row:
    """One existing All Jobs row (owned columns only)."""

    number: int
    values: list
    changed: set[int] = field(default_factory=set)  # indexes of owned columns to rewrite

    def __getitem__(self, name: str):
        return self.values[HEADERS.index(name)]

    def set(self, name: str, value) -> None:
        i = HEADERS.index(name)
        if self.values[i] != value:
            self.values[i] = value
            self.changed.add(i)

    @property
    def sources(self) -> list[tuple[str, str]]:
        return parse_sources(self["Source"])


@dataclass
class Diff:
    new: list[list] = field(default_factory=list)
    new_records: list[Record] = field(default_factory=list)
    updated: list[Row] = field(default_factory=list)
    closed: list[Row] = field(default_factory=list)
    reopened: list[Row] = field(default_factory=list)


def _row_keys(row: Row) -> list[str]:
    keys = [str(row["Job ID"])]
    urls = [url for _, url in row.sources] + [str(row["Apply link"])]
    keys += ["url:" + url_key(u) for u in urls if u]
    return keys


def index_rows(rows: list[Row]) -> dict[str, Row]:
    index: dict[str, Row] = {}
    for row in rows:
        if not row["Company"] and not row["Job ID"]:
            continue
        for key in _row_keys(row):
            index.setdefault(key, row)
    for row in rows:
        if row["Company"]:
            city = locate(str(row["Location"])).city
            index.setdefault("fz:" + fuzzy_key(str(row["Company"]), str(row["Title"]), city), row)
    return index


def match(record: Record, index: dict[str, Row]) -> Row | None:
    for key in sorted(record.uids, key=lambda k: k.startswith("url:")):
        if key in index:
            return index[key]
    return index.get("fz:" + fuzzy_key(record.company, record.title, record.city))


def new_row(rec: Record, now: datetime) -> list:
    return [to_serial(now), rec.company, rec.title, rec.category, rec.location, rec.experience, to_serial(rec.posted),
            source_cell(rec.sources), ", ".join(rec.ats), rec.apply_link, rec.job_id, "Open", to_serial(now), ""]


def diff(rows: list[Row], records: list[Record], checked: dict[str, bool], now: datetime,
         grace: timedelta = timedelta(hours=48), alive: set[str] = frozenset(), stale: timedelta = timedelta(days=14),
         read: set[str] = frozenset()) -> Diff:
    """`checked` maps a source label to True (structured listing) or False (HTML scrape) for every source that was
    fetched completely in this run. Labels not present were not (fully) fetched, so their jobs are left alone.
    `alive` holds url_keys known to be open although their details were not listed.
    A job missing from a structured source closes at once; from an HTML scrape only after `grace` without a sighting.
    `read` holds the labels that answered at all in this run, even if only partly. A job unseen for `stale` closes too when
    all its sources are in `read`, so partly read boards do not leave old rows open forever. A source that cannot be
    read says nothing about its jobs, so they stay open however long that lasts."""
    out = Diff()
    index = index_rows(rows)
    seen: set[int] = set()
    for rec in records:
        row = match(rec, index)
        if row is None:
            out.new.append(new_row(rec, now))
            out.new_records.append(rec)
            continue
        if row.number in seen:
            _merge_sources(row, rec)
            continue
        seen.add(row.number)
        if row["Status"] == "Closed":
            row.set("Status", "Open")
            row.set("Closed on", "")
            if rec.sources and url_key(row["Apply link"]) not in {url_key(u) for _, u in rec.sources}:
                row.set("Apply link", rec.sources[0][1])  # reposted under a new link; Job ID stays, it locates the row
            out.reopened.append(row)
        row.set("Last seen", to_serial(now))
        _merge_sources(row, rec)
        for name, value in (("Experience (as posted)", rec.experience), ("Posted date", to_serial(rec.posted)), ("Location", rec.location)):
            if value and not row[name]:
                row.set(name, value)
    for row in rows:
        if row.number in seen or row["Status"] != "Open":
            continue
        if alive and any(url_key(url) in alive for _, url in row.sources):
            row.set("Last seen", to_serial(now))
            continue
        labels = {label for label, _ in row.sources}
        last = from_serial(row["Last seen"])
        expired = bool(labels) and labels.issubset(read) and last is not None and now.replace(tzinfo=None) - last >= stale
        if not expired and (not labels or not labels.issubset(checked)):
            continue
        if expired or all(checked[label] for label in labels) or last is None or now.replace(tzinfo=None) - last >= grace:
            row.set("Status", "Closed")
            row.set("Closed on", to_serial(now))
            out.closed.append(row)
    out.updated = [r for r in rows if r.changed]
    return out


def _merge_sources(row: Row, rec: Record) -> None:
    current = row.sources
    known = {url_key(url) for _, url in current}
    extra = [(label, url) for label, url in rec.sources if url_key(url) not in known]
    if extra:
        # One row can hold several requisitions with the same title and city. Keep old links and add new ones.
        row.set("Source", source_cell(current + extra))
        names = [a for a in str(row["ATS"]).split(", ") if a]
        row.set("ATS", ", ".join(names + [a for a in rec.ats if a not in names]))


def safe_label(text: str) -> str:
    return re.sub(r"\s*\|\s*", "/", text)
