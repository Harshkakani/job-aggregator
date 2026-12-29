"""Keyword category tag. For sorting only; it is not a score."""
from __future__ import annotations

import re

RULES = [
    ("Equity Research", r"equity research|equities research|investment research|sell[- ]?side|buy[- ]?side|research (analyst|associate|intern|head|lead|manager)|sector (analyst|research)|thematic research|company research|^research\b|research$"),
    ("PE", r"private equity|\bpe\b|buy-?out|growth equity|private (credit|debt|markets?|capital)|fund of funds|secondaries"),
    ("VC", r"venture|\bvc\b|start-?up invest|entrepreneur in residence"),
    ("Valuation & Advisory", r"valuation|valuer|transaction (advisory|services(?!.*(bank|implementation))|support|diligence)|transactions|deals?\b|diligence|\bfdd\b|\btcf\b|restructuring|turnaround|insolvency|corporate finance|advisory|fairness"),
    ("IB", r"investment bank|\bibd?\b|i-?banking|m\s?&\s?a\b|merger|acquisitions|capital markets?|\becm\b|\bdcm\b|leveraged finance|lev\s?fin|coverage|syndicat|merchant bank"),
]
_RULES = [(name, re.compile(rx, re.I)) for name, rx in RULES]
_CREDIT = re.compile(r"credit research|economic|macro|quant|market research|fund research|fixed income research", re.I)


def categorise(title: str, company_category: str = "") -> str:
    for name, rx in _RULES:
        if rx.search(title):
            if name == "Equity Research" and _CREDIT.search(title) and "equity" not in title.lower():
                return "Other finance"
            return name
    firm = company_category.lower()
    if firm.startswith("vc funds"):
        return "VC"
    if firm.startswith("pe funds"):
        return "PE"
    if firm.startswith("ib boutiques"):
        return "IB"
    return "Other finance"
