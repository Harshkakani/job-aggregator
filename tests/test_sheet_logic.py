from datetime import date, datetime, timedelta

from core.models import Job
from dedupe import merge_jobs, url_key
from sheets.state import HEADERS, OWNED, Row, diff, from_serial, to_serial
from sheets.store import SheetStore

NOW = datetime(2026, 12, 30, 9, 0)


def job(title="Equity Research Analyst", company="Acme Capital", city="Mumbai", ident="1", source="Acme Capital", url=None, **kw):
    return Job(company, title, url or f"https://acme.test/jobs/{ident}", city, ident, ats="greenhouse", scope="acme", source=source, city=city, category="Equity Research", **kw)


def rows_from(result, start=2):
    return [Row(i, list(v)) for i, v in enumerate(result.new, start=start)]


def test_same_id_and_same_fuzzy_key_collapse_with_all_links():
    board = job(ident="x9", source="Board: Q", url="https://board.test/jobs/x9", company="Acme Capital Pvt Ltd", title="Equity Research Analyst - Mumbai")
    records = merge_jobs([job(), job(), board, job(ident="2", title="Valuation Analyst")])
    assert len(records) == 2
    first = records[0]
    assert first.company == "Acme Capital" and {u for _, u in first.sources} == {"https://acme.test/jobs/1", "https://board.test/jobs/x9"}


def test_other_city_is_another_job():
    assert len(merge_jobs([job(), job(ident="2", city="Pune")])) == 2


def test_new_then_seen_then_closed_then_reopened():
    first = diff([], merge_jobs([job()]), {"Acme Capital": True}, NOW)
    assert len(first.new) == 1 and len(first.new[0]) == OWNED
    rows = rows_from(first)
    again = diff(rows, merge_jobs([job()]), {"Acme Capital": True}, NOW + timedelta(hours=1))
    assert not again.new and rows[0]["Status"] == "Open"
    gone = diff(rows, [], {"Acme Capital": True}, NOW + timedelta(hours=2))
    assert len(gone.closed) == 1 and rows[0]["Status"] == "Closed" and from_serial(rows[0]["Closed on"]) is not None
    back = diff(rows, merge_jobs([job()]), {"Acme Capital": True}, NOW + timedelta(hours=3))
    assert len(back.reopened) == 1 and rows[0]["Status"] == "Open" and rows[0]["Closed on"] == ""


def test_failed_or_partial_source_never_closes():
    rows = rows_from(diff([], merge_jobs([job()]), {}, NOW))
    assert not diff(rows, [], {}, NOW + timedelta(days=9)).closed
    assert not diff(rows, [], {"Someone else": True}, NOW + timedelta(days=9)).closed


def test_scraped_page_waits_for_grace_period():
    rows = rows_from(diff([], merge_jobs([job()]), {}, NOW))
    assert not diff(rows, [], {"Acme Capital": False}, NOW + timedelta(hours=5)).closed
    assert diff(rows, [], {"Acme Capital": False}, NOW + timedelta(hours=49)).closed


def test_job_with_two_sources_closes_only_when_both_were_checked():
    both = merge_jobs([job(), job(ident="x", source="Board: Q", url="https://board.test/x")])
    rows = rows_from(diff([], both, {}, NOW))
    assert not diff(rows, [], {"Acme Capital": True}, NOW).closed
    assert diff(rows, [], {"Acme Capital": True, "Board: Q": True}, NOW).closed


def test_alive_url_keeps_job_open():
    rows = rows_from(diff([], merge_jobs([job()]), {}, NOW))
    assert not diff(rows, [], {"Acme Capital": True}, NOW, alive={url_key("https://acme.test/jobs/1")}).closed


def test_url_key_ignores_tracking():
    assert url_key("https://www.x.com/j/1/?utm_source=a&gh_src=b") == url_key("https://x.com/j/1")
    assert url_key("https://x.com/j?gh_jid=1") != url_key("https://x.com/j?gh_jid=2")


def test_dates_round_trip():
    assert from_serial(to_serial(NOW)) - NOW < timedelta(seconds=1)
    assert to_serial(date(2026, 12, 30)) == int(to_serial(NOW))


class FakeSheet:
    """Records writes to All Jobs."""

    row_count = 1000

    def __init__(self, ids):
        self.ids, self.writes = ids, []

    def col_values(self, col, **kw):
        assert col == HEADERS.index("Job ID") + 1
        return ["Job ID"] + self.ids

    def batch_update(self, ranges, **kw):
        assert kw["value_input_option"] == "RAW"
        self.writes += ranges


def test_updates_follow_a_user_sort_and_never_touch_user_columns():
    rows = rows_from(diff([], merge_jobs([job(), job(ident="2", title="Valuation Analyst")]), {}, NOW))
    store = SheetStore.__new__(SheetStore)
    sheet = FakeSheet([rows[1]["Job ID"], rows[0]["Job ID"]])  # the user reversed the order after we read it
    store.tabs = {"All Jobs": sheet}
    rows[0].set("Status", "Closed")
    rows[0].changed |= {14, 15}  # even if something marked the user's columns, they must not be written
    store.write_job_changes(rows)
    assert [w["range"] for w in sheet.writes] == ["L3:L3"]


def test_unseen_for_two_weeks_closes_only_if_the_source_answered():
    rows = rows_from(diff([], merge_jobs([job()]), {}, NOW))
    assert not diff(rows, [], {}, NOW + timedelta(days=90)).closed
    assert not diff(rows, [], {}, NOW + timedelta(days=13), read={"Acme Capital"}).closed
    assert diff(rows, [], {}, NOW + timedelta(days=15), read={"Acme Capital"}).closed


def test_reopened_job_gets_its_new_link():
    rows = rows_from(diff([], merge_jobs([job()]), {}, NOW))
    diff(rows, [], {"Acme Capital": True}, NOW)
    diff(rows, merge_jobs([job(ident="77")]), {"Acme Capital": True}, NOW + timedelta(days=1))
    assert rows[0]["Status"] == "Open" and rows[0]["Apply link"].endswith("/77") and rows[0]["Job ID"].endswith(":1")
