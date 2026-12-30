import httpx
import pytest

from core import http as module
from core.http import Blocked, CrawlDelay, DomainLimiter, Http, RateLimited, RobotsDisallowed


def client(handler, **kw):
    http = Http(**kw)
    http.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return http


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]

    async def sleep(seconds):
        now[0] += seconds
    monkeypatch.setattr(module.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(module.asyncio, "sleep", sleep)
    return now


async def test_subdomains_share_one_request_per_second(clock):
    limiter, starts = DomainLimiter(), []
    for host in ("a", "b", "a"):
        await limiter.wait(f"https://{host}.example.com/")
        starts.append(clock[0])
    assert starts[1] - starts[0] >= 1 and starts[2] - starts[1] >= 1


async def test_long_crawl_delay_refuses_a_second_request(clock):
    limiter = DomainLimiter()
    limiter.delays["example.com"] = 3600
    await limiter.wait("https://example.com/1")
    with pytest.raises(CrawlDelay):
        await limiter.wait("https://example.com/2")


async def test_robots_disallow_stops_the_request(clock):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, text="User-agent: *\nDisallow: /private")
    with pytest.raises(RobotsDisallowed):
        await client(handler).get("https://example.com/private/jobs")
    assert seen == ["/robots.txt"]


async def test_429_pauses_and_slows_the_whole_domain(clock):
    replies = [httpx.Response(429), httpx.Response(200, text="ok")]

    def handler(request):
        return httpx.Response(404) if request.url.path == "/robots.txt" else replies.pop(0)
    http = client(handler)
    began = clock[0]
    assert (await http.get("https://example.com/jobs")).text == "ok"
    assert clock[0] - began >= 10 and http.limiter.delays["example.com"] >= 2


async def test_second_429_closes_the_domain_for_this_run(clock):
    seen = []

    def handler(request):
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        seen.append(clock[0])
        return httpx.Response(429)
    http = client(handler)
    with pytest.raises(Blocked):
        await http.get("https://a.example.com/jobs")
    with pytest.raises(RateLimited):
        await http.get("https://b.example.com/jobs")
    assert len(seen) == 2 and seen[1] - seen[0] >= module.QUIET


async def test_workday_is_read_more_slowly(clock):
    limiter, began = DomainLimiter(), clock[0]
    for tenant in "abc":
        await limiter.wait(f"https://{tenant}.wd1.myworkdayjobs.com/")
    assert clock[0] - began >= 6


async def test_challenge_page_is_a_block(clock):
    def handler(request):
        return httpx.Response(404) if request.url.path == "/robots.txt" else httpx.Response(200, text="<title>Just a moment...</title>")
    with pytest.raises(Blocked):
        await client(handler).get("https://example.com/jobs")
