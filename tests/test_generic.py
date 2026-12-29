from datetime import date

from adapters import REGISTRY, Context
from adapters.generic import city_in_path, html_jobs, job_postings, sitemap_entries
from core.models import Company
from tests.conftest import ReplayHttp

FIRM = Company("Sample", "Domestic brokers & institutional equities", "https://sample.com/careers")


def page(url, text, status=200):
    return dict(method="GET", url=url, params=None, body=None, final=url, status=status, text=text)


async def fetch(*pages):
    return await REGISTRY["generic"].fetch(Context(ReplayHttp(pages), None, today=date(2026, 12, 30)), FIRM)


def titles(text):
    return [j.title for j in html_jobs(REGISTRY["generic"], FIRM, text, FIRM.careers_url)]


async def test_json_ld_comes_first():
    html = """<script type="application/ld+json">{"@type":"JobPosting","title":"Valuation Analyst","url":"https://sample.com/jobs/1",
      "datePosted":"2026-12-01","jobLocation":{"address":{"addressLocality":"Mumbai","addressCountry":"IN"}}}</script>"""
    result = await fetch(page(FIRM.careers_url, html))
    assert result.adapter == "json-ld" and result.jobs[0].title == "Valuation Analyst" and "Mumbai" in result.jobs[0].location
    assert job_postings("<script type='application/ld+json'>not json</script>") == []


async def test_follows_link_to_openings_page():
    result = await fetch(page(FIRM.careers_url, '<a href="/current-openings">Current openings</a>'),
                         page("https://sample.com/current-openings", '<div><h3>Equity Research Analyst</h3><p>Location: Mumbai</p></div>'))
    assert [j.title for j in result.jobs] == ["Equity Research Analyst"] and result.jobs[0].location == "Mumbai"


async def test_empty_page_asks_for_the_browser():
    result = await fetch(page(FIRM.careers_url, "<div id=root></div>"))
    assert not result.jobs and result.needs_browser == FIRM.careers_url


async def test_dead_link_finds_current_careers_page():
    result = await fetch(page("https://sample.com/", '<a href="/join">Careers</a>'), page("https://sample.com/join", "<h4>Investment Banking Associate</h4>"))
    assert [j.title for j in result.jobs] == ["Investment Banking Associate"]


def test_html_layouts():
    assert titles('<table><tbody><tr><th scope="row">Research Associate</th><td>Mumbai</td></tr></tbody></table>') == ["Research Associate"]
    assert titles('<a href="/a/JD-x.pdf">JD – Research Associate – Forensic Research</a>') == ["Research Associate – Forensic Research"]
    assert titles('<p class="opening-head">Research Associate - Equity</p>') == ["Research Associate - Equity"]
    assert titles("<h2>Why our research analysts love it here</h2><h3>Mr. Shah, Investment Analyst</h3>") == []


def test_large_sitemap_is_fast_and_paths_carry_cities():
    xml = "<urlset>" + "<url><loc>https://x.com/jobs/a</loc><lastmod>2026-12-01</lastmod></url>" * 40000 + "</urlset>"
    assert len(sitemap_entries(xml)[0]) == 40000
    assert city_in_path("https://careers.x.com/en/job/new-york/valuation-analyst/21014765") == "New York"
    assert city_in_path("https://x.com/jobs/valuation-analyst") == ""
