from datetime import date

import pytest

from normalize import categorise, company_key, extract_experience, fits_experience, is_relevant, locate, parse_date, title_key

KEEP = ["Equity Research Associate", "Research Analyst - BFSI", "Associate, Investment Banking", "Valuation Analyst", "M&A Analyst", "Financial Due Diligence - Manager",
        "Private Equity Associate", "Investment Analyst", "Portfolio Analyst", "Credit Research Analyst", "Fund Analyst", "Family Office - Investment Manager",
        "ECM Vice President", "DCM Associate", "Transaction Advisory Services - Senior", "Deal Advisory Consultant", "Venture Capital Intern", "Corporate Finance Advisory Manager",
        "Investment Associate", "Business Valuations - Assistant Manager", "Deals - M&A Tax Associate", "Quantitative Research Analyst", "Credit Analyst", "Vice President - Investments", "Equity Research Associate - Technology", "Research Analyst - IT Services", "Macro Strategist", "Investment Strategist", "Equity Research Analyst (Medical Devices)"]
DROP = ["Software Engineer, Investment Banking", "Relationship Manager", "Equity Sales Manager", "HR Associate", "Operations Analyst - Investment Banking", "Statutory Audit Associate",
        "Direct Tax Manager", "Accounts Payable Analyst", "Customer Service Executive", "Data Scientist", "Market Research Analyst", "Clinical Research Associate", "Java Developer",
        "Equity Dealer", "Fund Accountant", "Talent Acquisition Analyst", "Research Engineer", "Marketing Manager", "Land Acquisition Manager", "Sales Trader", "Branch Manager", "Deployment Strategist", "Creative Strategist", "AI Research Intern", "Dark Web Researcher"]


@pytest.mark.parametrize("title", KEEP)
def test_keep(title):
    assert is_relevant(title)


@pytest.mark.parametrize("title", DROP)
def test_drop(title):
    assert not is_relevant(title)


def test_generic_titles_only_at_investment_firms():
    assert is_relevant("Analyst", "VC funds")
    assert is_relevant("Associate - Mumbai", "PE funds active in India")
    assert not is_relevant("Analyst", "Research KPOs, ratings & data")


@pytest.mark.parametrize("raw,region,keep,city", [
    ("Mumbai, Maharashtra, India", "GL", True, "Mumbai"), ("Bangalore", "GL", True, "Bengaluru"), ("Dubai, UAE", "GL", True, "Dubai"),
    ("Singapore", "GL", True, "Singapore"), ("London, United Kingdom", "GL", False, ""), ("Indianapolis, IN", "GL", False, ""),
    ("Remote", "GL", True, "Remote"), ("Remote - United States", "GL", False, ""), ("Remote, APAC", "GL", True, "Remote"),
    ("", "IN", True, ""), ("Head Office", "IN", True, ""), ("Hyderabad, Pakistan", "GL", False, ""), ("Gurgaon, HR, IN", "GL", True, "Gurugram"),
    ("New York, NY; Mumbai", "GL", True, "Mumbai"), ("Boston, MA", "IN", False, "")])
def test_locate(raw, region, keep, city):
    loc = locate(raw, region)
    assert (loc.keep, loc.city) == (keep, city)


def test_keys():
    assert title_key("Sr. Analyst - Equity Research (Mumbai)") == title_key("Senior Analyst, Equity Research")
    assert title_key("VP, M&A - R012345") == title_key("Vice President M&A")
    assert company_key("Avendus Capital Private Limited") == "avendus capital"
    assert company_key("JPMorganChase") == company_key("J.P. Morgan")


def test_dates():
    today = date(2026, 12, 30)
    assert parse_date("Posted 3 Days Ago", today) == date(2026, 12, 27)
    assert parse_date("Posted Today", today) == today
    assert parse_date("2026-12-01T10:00:00Z", today) == date(2026, 12, 1)
    assert parse_date("05/12/2026", today) == date(2026, 12, 5)
    assert parse_date(1798416000, today) == date(2026, 12, 28)
    assert parse_date("Competitive", today) is None


def test_experience():
    assert extract_experience("<p>Requires 3-5 years of experience in equity research</p>") == "3-5 years"
    assert extract_experience("Minimum of 2 years experience") == "Minimum of 2 years"
    assert extract_experience("We have a 25 years history of excellence") == ""


def test_category():
    assert categorise("Equity Research Associate") == "Equity Research"
    assert categorise("Associate, Investment Banking M&A") == "IB"
    assert categorise("Valuation Manager") == "Valuation & Advisory"
    assert categorise("Analyst", "VC funds") == "VC"
    assert categorise("Private Equity Associate") == "PE"
    assert categorise("Credit Research Analyst") == "Other finance"


def test_country_codes():
    assert locate("SG, 238891").country == "Singapore" and locate("Dubai, AE").country == "UAE" and locate("AE").country == "UAE"
    assert not locate("Sioux Falls, SD, US").keep


def test_noise_seen_in_the_first_live_run():
    for title in ("RPMG:Cluster Portfolio Manager - Business Loan - Field", "Portfolio Manager - Credit Cards", "Bharat Banking: Area Portfolio Manager- Microfinance",
                  "New Private Markets Global Awards", "Investor Charter for Investment Advisor", "Assistant Vice President, Financial Crime Investigations, Group Wholesale Banking",
                  "Investment - ExodusPoint Jobs Page", "ED Technical Delivery & Development Head, Digital Wholesale Banking"):
        assert not is_relevant(title), title
    for title in ("Credit Analyst - Commercial Banking", "Portfolio Manager", "Opening For Senior Rating Analyst", "Director / VP - Family office", "Associate - Investments"):
        assert is_relevant(title), title


@pytest.mark.parametrize("text, keep", [("2-5 years", True), ("4 to 7 years", True), ("5+ years", True), ("0-1 year", True), ("3+ years", True), ("up to 3 years", True), ("Minimum of 5 years", True),
                                        ("5-8 years", True), ("two to four years", True), ("6+ years", False), ("8–12 years", False), ("At least 6 years", False), ("10 years", False), ("6 or more years", False)])
def test_experience_filter_keeps_ranges_touching_one_to_five(text, keep):
    assert fits_experience(text, "Analyst") is keep


@pytest.mark.parametrize("title, keep", [("Investment Analyst", True), ("Associate Vice President", True), ("Manager - Valuations", True), ("Vice President - M&A", False),
                                         ("Associate Director", False), ("Head of Research", False), ("Summer Analyst 2027", False)])
def test_title_decides_when_experience_is_not_stated(title, keep):
    assert fits_experience("Not stated", title) is keep


def test_first_requirement_wins_and_company_history_is_ignored():
    assert extract_experience("10+ years of experience including 3-5 years in M&A") == "10+ years"
    assert extract_experience("Our firm has over 15 years of experience. You need 2 years of relevant experience") == "2 years"
    assert extract_experience("Experience required - 3-6 yrs") == "3-6 yrs"
