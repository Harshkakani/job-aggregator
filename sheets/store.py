"""Google Sheets reader/writer. All values are sent RAW, so scraped text can never become a formula."""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime

import gspread
from gspread.utils import rowcol_to_a1

from .state import HEADERS, OWNED, Row, to_serial

log = logging.getLogger("sheets")

TODAY_HEADERS = HEADERS[:13]
COMPANY_HEADERS = ["Company", "Category", "Careers URL", "Detected ATS", "Adapter used", "Last status", "Jobs found", "Active (Y/N)",
                   "All postings seen", "Last OK (IST)", "Last non-zero count", "ATS board URL"]
ATTENTION_HEADERS = ["Company / source", "Type", "Reason", "What was tried", "URL", "First flagged (IST)", "Last checked (IST)"]
CHECK_HEADERS = ["Company", "Category", "Careers page", "What happened"]
SEEN_HEADERS = ["Key", "Company", "Title", "Experience (as posted)", "Last seen (IST)"]
RUNLOG_HEADERS = ["Run time (IST)", "Duration (s)", "Jobs fetched", "New jobs", "Closed jobs", "Errors", "Relevant jobs", "Companies OK",
                  "Companies failed", "Trigger", "Notes"]
DATETIME = {"type": "DATE_TIME", "pattern": "dd mmm yyyy hh:mm"}
DATE = {"type": "DATE", "pattern": "dd mmm yyyy"}
TABS = {  # title: (headers, {column index: format}, {column index: width})
    "Today": (TODAY_HEADERS, {0: DATETIME, 6: DATE, 12: DATETIME}, {0: 130, 1: 170, 2: 330, 3: 140, 4: 200, 5: 130, 7: 260, 9: 260, 10: 160}),
    "All Jobs": (HEADERS, {0: DATETIME, 6: DATE, 12: DATETIME, 13: DATETIME},
                 {0: 130, 1: 170, 2: 330, 3: 140, 4: 200, 5: 130, 7: 260, 9: 260, 10: 160, 14: 130, 15: 260}),
    "Check Manually": (CHECK_HEADERS, {}, {0: 240, 1: 300, 2: 420, 3: 200}),
    "Companies": (COMPANY_HEADERS, {9: DATETIME}, {0: 200, 1: 220, 2: 300, 5: 260, 11: 300}),
    "Needs Attention": (ATTENTION_HEADERS, {5: DATETIME, 6: DATETIME}, {0: 200, 1: 130, 2: 380, 3: 480, 4: 300}),
    "Run Log": (RUNLOG_HEADERS, {0: DATETIME}, {0: 130, 10: 400}),
    "Filtered Out": (SEEN_HEADERS, {4: DATETIME}, {0: 260, 1: 200, 2: 330, 3: 160}),
}
HIDDEN = {"Needs Attention", "Filtered Out"}  # working data for the program; right-click any tab > Unhide to see them


def open_client() -> gspread.Client:
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    client = gspread.service_account_from_dict(json.loads(raw)) if raw else gspread.service_account("service_account.json")
    client.set_timeout(90)
    return client


class SheetStore:
    def __init__(self, sheet_id: str, client: gspread.Client | None = None):
        self.client = client or gspread.Client(auth=open_client().http_client.auth, http_client=gspread.BackOffHTTPClient)
        self.client.set_timeout(90)
        self.book = self.client.open_by_key(sheet_id)
        self.tabs: dict[str, gspread.Worksheet] = {}

    # -- setup --------------------------------------------------------------------
    def ensure_tabs(self) -> None:
        meta = self.book.fetch_sheet_metadata({"fields": "sheets(properties(sheetId,title),basicFilter)"})
        existing = {s["properties"]["title"]: s for s in meta["sheets"]}
        requests = [{"addSheet": {"properties": {"title": t, "index": i, "gridProperties": {
            "rowCount": 1000, "columnCount": len(TABS[t][0]), "frozenRowCount": 1}}}}
            for i, t in enumerate(TABS) if t not in existing]
        if requests:
            self.book.batch_update({"requests": requests})
        self.tabs = {ws.title: ws for ws in self.book.worksheets()}
        fresh = [t for t in TABS if t not in existing]
        fmt = []
        for title in fresh:
            headers, formats, widths = TABS[title]
            ws = self.tabs[title]
            ws.update([headers], "A1", value_input_option="RAW")
            sid = ws.id
            fmt.append({"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 0, "endRowIndex": 1}, "cell": {"userEnteredFormat": {
                "textFormat": {"bold": True}, "backgroundColor": {"red": 0.88, "green": 0.92, "blue": 0.97}, "verticalAlignment": "MIDDLE"}},
                "fields": "userEnteredFormat(textFormat,backgroundColor,verticalAlignment)"}})
            fmt.append({"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 1}, "cell": {"userEnteredFormat": {
                "wrapStrategy": "CLIP", "verticalAlignment": "TOP"}}, "fields": "userEnteredFormat(wrapStrategy,verticalAlignment)"}})
            for col, number_format in formats.items():
                fmt.append({"repeatCell": {"range": {"sheetId": sid, "startRowIndex": 1, "startColumnIndex": col, "endColumnIndex": col + 1},
                                           "cell": {"userEnteredFormat": {"numberFormat": number_format, "horizontalAlignment": "LEFT"}},
                                           "fields": "userEnteredFormat(numberFormat,horizontalAlignment)"}})
            for col, width in widths.items():
                fmt.append({"updateDimensionProperties": {"range": {"sheetId": sid, "dimension": "COLUMNS", "startIndex": col, "endIndex": col + 1},
                                                          "properties": {"pixelSize": width}, "fields": "pixelSize"}})
        for title, (headers, _, _) in TABS.items():
            # Never replace a filter the user has set up; only add one where there is none.
            if title in fresh or not existing.get(title, {}).get("basicFilter"):
                fmt.append({"setBasicFilter": {"filter": {"range": {"sheetId": self.tabs[title].id, "startRowIndex": 0, "startColumnIndex": 0,
                                                                    "endColumnIndex": len(headers)}}}})
            if title in HIDDEN and title in fresh:
                fmt.append({"updateSheetProperties": {"properties": {"sheetId": self.tabs[title].id, "hidden": True}, "fields": "hidden"}})
        blank = self.tabs.get("Sheet1")
        if blank is not None and not any(any(r) for r in blank.get_all_values()):
            fmt.append({"deleteSheet": {"sheetId": blank.id}})
        if fmt:
            self.book.batch_update({"requests": fmt})

    # -- helpers ------------------------------------------------------------------
    def _read(self, title: str) -> list[list]:
        return self.tabs[title].get_all_values(value_render_option="UNFORMATTED_VALUE", date_time_render_option="SERIAL_NUMBER")

    def _ensure_rows(self, ws: gspread.Worksheet, rows: int) -> None:
        if ws.row_count < rows:
            ws.add_rows(rows - ws.row_count + 200)

    def _replace(self, title: str, rows: list[list]) -> None:
        """Rewrite a tab we fully own, writing first and clearing leftovers after, so it is never blank."""
        ws = self.tabs[title]
        width = len(TABS[title][0])
        before = len(ws.col_values(1))
        self._ensure_rows(ws, len(rows) + 1)
        for start in range(0, len(rows), 2000):
            ws.update(rows[start:start + 2000], f"A{start + 2}", value_input_option="RAW")
        if before > len(rows) + 1:
            ws.batch_clear([f"A{len(rows) + 2}:{rowcol_to_a1(before, width)}"])

    # -- All Jobs -----------------------------------------------------------------
    def read_jobs(self) -> list[Row]:
        data = self._read("All Jobs")
        if data and [str(h) for h in data[0][:OWNED]] != HEADERS[:OWNED]:
            raise RuntimeError("All Jobs header row was changed; refusing to write. Restore the original column order.")
        return [Row(i, (r + [""] * OWNED)[:OWNED]) for i, r in enumerate(data[1:], start=2)]

    def write_job_changes(self, updated: list[Row]) -> None:
        """Rewrite changed cells in columns A..N only. Rows are re-located by Job ID in case the user sorted the tab."""
        if not updated:
            return
        ws = self.tabs["All Jobs"]
        id_col = HEADERS.index("Job ID") + 1
        position: dict[str, int] = {}
        for number, value in enumerate(ws.col_values(id_col, value_render_option="UNFORMATTED_VALUE"), start=1):
            position.setdefault(str(value), number)
        cells: dict[int, dict[int, object]] = {}
        for row in updated:
            number = position.get(str(row["Job ID"]))
            if number is None:
                continue  # the user deleted the row meanwhile
            for col in row.changed:
                if col < OWNED:
                    cells.setdefault(col, {})[number] = row.values[col]
        ranges = []
        for col, values in cells.items():
            run: list[int] = []
            for number in sorted(values) + [None]:
                if run and (number is None or number != run[-1] + 1):
                    ranges.append({"range": f"{rowcol_to_a1(run[0], col + 1)}:{rowcol_to_a1(run[-1], col + 1)}", "values": [[values[n]] for n in run]})
                    run = []
                if number is not None:
                    run.append(number)
        for start in range(0, len(ranges), 5000):
            ws.batch_update(ranges[start:start + 5000], value_input_option="RAW")

    def append_jobs(self, rows: list[list]) -> None:
        if not rows:
            return
        ws = self.tabs["All Jobs"]
        end = len(ws.get_all_values())  # counts rows with anything in them, including the user's columns
        self._ensure_rows(ws, end + len(rows))
        for start in range(0, len(rows), 2000):
            ws.update(rows[start:start + 2000], f"A{end + 1 + start}", value_input_option="RAW")

    def write_today(self, now: datetime) -> int:
        midnight = int(to_serial(now.replace(hour=0, minute=0, second=0, microsecond=0)))
        rows = [r.values[:len(TODAY_HEADERS)] for r in self.read_jobs() if isinstance(r.values[0], (int, float)) and int(r.values[0]) == midnight]
        posted = TODAY_HEADERS.index("Posted date")
        rows.sort(key=lambda r: (r[0], r[posted] if isinstance(r[posted], (int, float)) else 0), reverse=True)
        self._replace("Today", rows)
        return len(rows)

    # -- other tabs ---------------------------------------------------------------
    def read_table(self, title: str) -> list[dict]:
        data = self._read(title)
        headers = TABS[title][0]
        return [dict(zip(headers, r + [""] * (len(headers) - len(r)))) for r in data[1:] if any(str(c).strip() for c in r)]

    def write_companies(self, rows: list[list]) -> None:
        self._replace("Companies", rows)

    def write_attention(self, rows: list[list]) -> None:
        self._replace("Needs Attention", rows)

    def write_check(self, rows: list[list]) -> None:
        self._replace("Check Manually", rows)

    def write_filtered(self, rows: list[list]) -> None:
        self._replace("Filtered Out", rows)

    def append_runlog(self, row: list) -> None:
        ws = self.tabs["Run Log"]
        end = len(ws.col_values(1))
        self._ensure_rows(ws, end + 1)
        ws.update([row], f"A{end + 1}", value_input_option="RAW")
