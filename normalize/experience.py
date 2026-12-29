"""Pull the experience requirement out of a posting, as worded."""
from __future__ import annotations

import re

from .text import strip_html

_N = r"(?:\d{1,2}(?:\.\d)?|one|two|three|four|five|six|seven|eight|nine|ten|twelve|fifteen)"
_YEARS = r"(?:years?|yrs?\.?)"
_PATTERNS = [
    rf"(?:minimum|min\.?|at least|over|more than|around|about|approximately|up to)?\s*(?:of\s+)?{_N}\s*\+?\s*(?:-|–|—|to|or)\s*{_N}\s*\+?\s*{_YEARS}",
    rf"(?:minimum|min\.?|at least|over|more than|around|about|approximately|up to)\s*(?:of\s+)?{_N}\s*(?:\(\d+\)\s*)?\+?\s*{_YEARS}",
    rf"{_N}\s*(?:\(\d+\)\s*)?\+?\s*(?:plus\s+)?{_YEARS}",
]
_RX = [re.compile(p, re.I) for p in _PATTERNS]
_FRESHER = re.compile(r"\b(freshers?|no prior experience|entry[- ]level|recent graduates?|0 years?)\b", re.I)


def extract_experience(description: str) -> str:
    text = " ".join(strip_html(description).split())
    if not text:
        return ""
    best = None
    for rank, rx in enumerate(_RX):
        for m in rx.finditer(text):
            window = text[max(0, m.start() - 90): m.end() + 90].lower()
            near = "experience" in window or "exp" in window
            if re.search(r"(history|founded|heritage|for over|years of age|years old|legacy|anniversary)", window) and "experience" not in text[m.end(): m.end() + 60].lower():
                continue
            first = re.match(r"\D*(\d+)", m.group(0))
            if first and int(first.group(1)) > 20:
                continue  # "more than 30 years of experience" describes the firm, not the candidate
            score = (0 if near else 1, rank, m.start())
            if near and (best is None or score < best[0]):
                best = (score, " ".join(m.group(0).split()))
    if best:
        return best[1][:60]
    m = _FRESHER.search(text)
    return m.group(0) if m else ""
