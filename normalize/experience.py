"""Pull the experience requirement out of a posting, as worded, and decide whether it fits the wanted range."""
from __future__ import annotations

import re

from .text import strip_html

NOT_STATED = "Not stated"
_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen".split())}
_N = r"(?:\d{1,2}(?:\.\d+)?|" + "|".join(_WORDS) + ")"
_YEARS = r"(?:years?|yrs?\.?)\b"
_LEAD = r"(?:minimum|min\.?|at\s+least|over|more\s+than|around|about|approximately|up\s*to|upto|less\s+than|under|maximum|max\.?)"
_MENTION = re.compile(
    rf"(?:{_LEAD}\s*(?:of\s+)?)?(?<![\d.,$]){_N}\s*(?:\(\w+\)\s*)?\+?\s*(?:{_YEARS}\s*)?(?:(?:-|–|—|to|or)\s*{_N}\s*(?:\(\w+\)\s*)?\+?\s*)?(?:plus\s+|or\s+(?:more|above)\s+)?{_YEARS}(?:\s+(?:or\s+(?:more|above)|and\s+above)\b)?", re.I)
_LABELLED = re.compile(rf"\b(?:experience|exp)\b\s*(?:required|level|range|\(?in years\)?|\(?years?\)?)?\s*[:\-–]\s*({_N}\s*\+?\s*(?:(?:-|–|—|to)\s*{_N})?\+?)(?!\s*(?:lpa|lakh|%|months))", re.I)
_NEAR = re.compile(r"experience|\bexp\b|expertise|track record|background|\bpqe\b|post[- ]qualif|relevant|worked|working (in|as|with)", re.I)
_NOT_CANDIDATE = re.compile(r"history|founded|heritage|years of age|years old|legacy|anniversary|established|for over|\b(our|we|firm|company|group|team) (has|have|with|bring)|combined|bond|contract (period|duration)|tenure of", re.I)
_FRESHER = re.compile(r"\b(freshers?|no prior experience|entry[- ]level|recent graduates?)\b", re.I)


def extract_experience(description: str) -> str:
    """The first requirement in the text, e.g. "3-5 years". Later mentions are usually sub-requirements."""
    text = " ".join(strip_html(description).split())
    if not text:
        return ""
    for m in _MENTION.finditer(text):
        before, after = text[max(0, m.start() - 70): m.start()], text[m.end(): m.end() + 90]
        if not _NEAR.search(before + " | " + after):
            continue
        if _NOT_CANDIDATE.search(before[-45:]) or _NOT_CANDIDATE.search(after[:25]):
            continue
        span = experience_range(m.group(0))
        if span and span[0] <= 20:  # "more than 30 years of experience" describes the firm
            return " ".join(m.group(0).split())[:60]
    m = _LABELLED.search(text)
    if m and experience_range(m.group(1) + " years"):
        return " ".join(m.group(1).split()) + " years"
    m = _FRESHER.search(text)
    return m.group(0) if m else ""


def experience_range(text: str) -> tuple[float, float] | None:
    """(lowest, highest) years in a requirement; highest is infinite for "3+" or "minimum 3". None when nothing usable is stated."""
    text = str(text or "").lower()
    if _FRESHER.search(text):
        return 0, 1
    scale = 1 / 12 if "month" in text and "year" not in text else 1
    numbers = [(float(_WORDS[t]) if t in _WORDS else float(t)) * scale for t in re.findall(rf"(?<![\w.]){_N}(?![\w.]*\d)", re.sub(r"\(\w+\)", " ", text))]
    if not numbers or numbers[:2] in ([0.0], [0.0, 0.0]):
        return None  # employers' systems use 0 for "not filled in"
    low, high = numbers[0], numbers[1] if len(numbers) > 1 else None
    if high is not None and high >= low:
        return low, float("inf") if re.search(r"\+\s*(years?|yrs?)?\s*$", text) else high
    if re.search(r"up\s*to|less than|under|max", text):
        return 0, low
    if "+" in text or re.search(r"min|at\s+least|over|more|plus|above", text):
        return low, float("inf")
    return low, low


_ENTRY = re.compile(r"\b(intern(ship)?s?|summer (analyst|associate|program\w*)|off[- ]?cycle|campus|apprentice\w*|graduate (program\w*|analyst|scheme|trainee)|industrial (trainee|placement)|articleship|working student)\b", re.I)
_SENIOR = re.compile(r"\b(managing director|executive director|director|md|ed|senior vice president|svp|vice president|vp|head|partner|principal|chief|cio|cfo|president|senior manager|sr\.? manager|general manager)\b", re.I)
_JUNIOR = re.compile(r"\b((assistant|associate|asst\.?) (vice president|vp)|avp|analyst|associate(?! (director|partner|principal|vice))|executive(?! director)|trainee|assistant manager)\b", re.I)


def fits_experience(experience: str, title: str, low: float = 1, high: float = 5) -> bool:
    """True when the posting's range contains any year from `low` to `high`. If nothing is stated, only the title can rule it out."""
    span = experience_range(experience)
    if span:
        return span[0] <= high and span[1] >= low
    return not _ENTRY.search(title) and (not _SENIOR.search(title) or bool(_JUNIOR.search(title)))
