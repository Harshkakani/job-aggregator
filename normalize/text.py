"""Text, company, title and date normalisation."""
from __future__ import annotations

import html
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from dateutil import parser as dateparser

IST = ZoneInfo("Asia/Kolkata")


def clean_text(value) -> str:
    return " ".join(html.unescape(str(value or "")).replace("\u200b", "").split())


def strip_html(value: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html.unescape(value or ""))
    text = re.sub(r"(?i)<(br|/p|/li|/div|/h\d)[^>]*>", "\n", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"[ \t\xa0]+", " ", text).strip()


_LEGAL = re.compile(
    r"\b(private|pvt|limited|ltd|llp|llc|inc|incorporated|plc|corp|corporation|co|company|group|holdings?|the|gmbh|ag|sa|nv|pte|india|"
    r"services|careers?)\b")
_ALIASES = {
    "jpmorgan": "jpmorgan chase", "jpmorganchase": "jpmorgan chase", "jp morgan": "jpmorgan chase", "j p morgan": "jpmorgan chase",
    "jp morgan chase": "jpmorgan chase", "jpmorgan chase bank": "jpmorgan chase", "ernst young": "ey", "ernst and young": "ey",
    "pricewaterhousecoopers": "pwc", "crisil": "crisil", "bny mellon": "bny", "bank of new york mellon": "bny",
    "citigroup": "citi", "citibank": "citi", "acuity knowledge": "acuity knowledge partners", "s p": "s p global",
    "sequoia capital": "peak xv partners", "peak xv": "peak xv partners", "deloitte usi": "deloitte", "alvarez marsal": "alvarez marsal",
}


def company_key(name: str) -> str:
    text = clean_text(name).lower().replace("&", " ")
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"[^a-z0-9]+", " ", text).strip()
    short = " ".join(_LEGAL.sub(" ", text).split()) or text
    return _ALIASES.get(short, short)


_ABBR = {"sr": "senior", "jr": "junior", "assoc": "associate", "vp": "vice president", "avp": "assistant vice president",
         "svp": "senior vice president", "mgr": "manager", "asst": "assistant", "mgmt": "management", "ib": "investment banking",
         "pe": "private equity", "vc": "venture capital", "eq": "equity", "exec": "executive"}


def title_key(title: str) -> str:
    text = clean_text(title).lower().replace("&", " and ")
    text = re.sub(r"\b(m\s?/\s?f\s?/\s?[dx]|f/m/d|all genders?)\b", " ", text)
    text = re.sub(r"\b(?:jr|req|r|job)?[-_ #]?\d{4,}\b", " ", text)
    words = [_ABBR.get(w, w) for w in re.findall(r"[a-z0-9+]+", text)]
    from .locations import CITY_WORDS
    words = [w for w in words if w not in CITY_WORDS and w not in {"india", "singapore", "dubai", "uae", "the", "a", "of", "and", "for", "in"}]
    return " ".join(words)


_REL = re.compile(r"(\d+)\+?\s*(minute|hour|day|week|month|year)s?\s*ago", re.I)


def parse_date(value, today: date | None = None) -> date | None:
    """Accept ISO strings, epoch seconds/ms, 'Posted 3 Days Ago', '12 Dec 2026' and similar."""
    if value in (None, "", 0):
        return None
    today = today or datetime.now(IST).date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, (int, float)) or (isinstance(value, str) and re.fullmatch(r"\d{10}|\d{13}", value.strip())):
        number = float(value)
        if number > 1e11:
            number /= 1000
        if number < 1e8:
            return None
        return datetime.fromtimestamp(number, tz=timezone.utc).astimezone(IST).date()
    text = clean_text(value)
    low = text.lower()
    if "yesterday" in low:
        return today - timedelta(days=1)
    if "today" in low or "just now" in low or "just posted" in low:
        return today
    m = _REL.search(low)
    if m:
        days = {"minute": 0, "hour": 0, "day": 1, "week": 7, "month": 30, "year": 365}[m.group(2)]
        return today - timedelta(days=int(m.group(1)) * days)
    text = re.sub(r"(?i)^(posted|published|date)( on)?:?\s*", "", text)
    if not re.search(r"\d", text):
        return None
    try:
        iso = re.match(r"\d{4}-\d{2}-\d{2}", text)
        parsed = dateparser.parse(iso.group(0) if iso else text, dayfirst=not iso, fuzzy=False).date()
    except (ValueError, OverflowError, TypeError):
        return None
    return parsed if date(2005, 1, 1) <= parsed <= today + timedelta(days=2) else None
