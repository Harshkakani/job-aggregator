"""The sample emails are written by hand in the layout these alerts use; no real mailbox was read."""
from email import message_from_bytes, policy
from pathlib import Path

import pytest

from adapters import REGISTRY, Context
from adapters.gmail_alerts import parse_email
from core.http import FetchError
from core.models import Company


def read(name):
    return parse_email(message_from_bytes((Path(__file__).parent / "emails" / f"{name}.eml").read_bytes(), policy=policy.default))


def test_linkedin():
    first, second = read("linkedin")
    assert (first["title"], first["company"], first["location"]) == ("Equity Research Associate", "Example Capital", "Mumbai, Maharashtra, India")
    assert first["url"] == "https://www.linkedin.com/jobs/view/4300000001/" and second["job_id"] == "4300000002"


def test_naukri():
    first, second = read("naukri")
    assert (first["title"], first["company"], first["experience"], first["location"]) == ("Valuation Analyst", "Sample Valuers LLP", "2-5 Yrs", "Mumbai, Pune")
    assert second["job_id"] == "291226000002" and "track." not in second["url"] and second["company"] == "Example Ratings"


def test_iimjobs():
    first, second = read("iimjobs")
    assert (first["company"], first["title"], first["experience"]) == ("Example Partners", "Associate - Private Equity", "3-6 yrs")
    assert second["title"] == "Manager - M&A Advisory" and second["location"] == "Delhi NCR"


async def test_disabled_by_default(monkeypatch):
    monkeypatch.delenv("GMAIL_ENABLED", raising=False)
    with pytest.raises(FetchError):
        await REGISTRY["gmail"].fetch(Context(None), Company("Gmail"))
