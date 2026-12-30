"""Every adapter against saved real responses (tools/record_fixtures.py)."""
from datetime import date

import pytest

from adapters import REGISTRY, Context
from adapters.workday import location_facets
from core.http import HttpStatus
from core.models import Company
from tests.conftest import FIXTURES, ReplayHttp, load

NAMES = sorted(p.name.split(".")[0] for p in FIXTURES.glob("*.json.gz"))


def test_there_are_fixtures():
    assert len(NAMES) >= 25


@pytest.mark.parametrize("name", NAMES)
async def test_adapter_reads_real_response(name, monkeypatch):
    data = load(name)
    adapter, seen = REGISTRY[name], []
    # Recordings stop after a few requests, so collect whatever each parse() call produced.
    original = type(adapter).job

    def spy(self, *args, **kw):
        job = original(self, *args, **kw)
        seen.append(job)
        return job
    monkeypatch.setattr(type(adapter), "job", spy)
    company = Company("Sample", "", data["url"], name, data["url"], data["region"], origin="board")
    try:
        result = await adapter.fetch(Context(ReplayHttp(data["exchanges"]), None, today=date.fromisoformat(data["recorded"])), company)
        assert result.jobs
    except HttpStatus:
        pass  # ran past the end of the recording
    assert seen, "no jobs parsed"
    for job in seen:
        assert job.title and job.title == " ".join(job.title.split())
        assert job.url.startswith("http")
        assert job.ats == name
    assert sum(bool(j.job_id) for j in seen) == len(seen)
    assert len({j.uid for j in seen}) >= min(3, len(seen))
    if name != "vccareers":
        assert sum(bool(j.location) for j in seen) >= len(seen) * 0.5 or name == "quintedge"


def test_workday_uses_country_facet_only():
    facets = [{"facetParameter": "locationMainGroup", "values": [
        {"facetParameter": "locationCountry", "descriptor": "Country", "values": [{"descriptor": "India", "id": "in", "count": 4}, {"descriptor": "France", "id": "fr", "count": 1}]},
        {"facetParameter": "locations", "descriptor": "Locations", "values": [{"descriptor": "Mumbai", "id": "mum", "count": 4}]}]}]
    assert location_facets(facets) == ({"locationCountry": ["in"]}, True)
    assert location_facets([{"facetParameter": "locations", "values": [{"descriptor": "Paris", "id": "p"}]}]) == ({}, True)
    assert location_facets([]) == ({}, False)


def test_zoho_reads_the_description_from_a_job_page():
    from adapters.html_boards import zoho_field
    page = r"a\x22,\x22Job_Description\x22:\x22<b>Credit Analyst \\u2013 Mortgages<\/b> needs 3\-5 years of experience\x22,\x22Work_Experience\x22:\x222\-4 years\x22,\x22Job_Type\x22:"
    assert zoho_field(page, "Job_Description") == "<b>Credit Analyst – Mortgages</b> needs 3-5 years of experience"
    assert zoho_field(page, "Work_Experience") == "2-4 years" and zoho_field(page, "Missing") == ""


def test_mynexthire_uses_the_stated_range():
    data = {"reqDetailsBOList": [{"reqId": 1, "reqTitle": "Research Analyst", "expMin": 2.0, "expMax": 4.0, "location": "Mumbai"}]}
    job = REGISTRY["mynexthire"].parse(Company("Sample"), data, "sample.mynexthire.com")[0]
    assert (job.title, job.experience, job.uid) == ("Research Analyst", "2-4 years", "mynexthire:sample:1")
