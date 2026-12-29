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
