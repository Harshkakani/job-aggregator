"""Polite async HTTP client: robots.txt, 1 request/second/domain, retries, typed errors."""
from __future__ import annotations

import asyncio
import json as jsonlib
import logging
import re
import ssl
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import certifi
import httpx
import tldextract
from protego import Protego

log = logging.getLogger("http")

# Deliberately generic: identifies the client as a bot without publishing personal details.
BOT_TOKEN = "FinanceJobsBot"
USER_AGENT = f"{BOT_TOKEN}/1.0 (automated job-listing reader; max 1 request/second; respects robots.txt)"
MIN_INTERVAL = 1.05
DOMAIN_INTERVAL = {"myworkdayjobs.com": 3.0, "myworkdaysite.com": 3.0}  # 429s at 1 request/second from GitHub's servers
QUIET = 75.0      # seconds of silence after a first 429
MAX_WAIT = 75.0   # give up instead of queueing longer than this for a slot (sites with very long Crawl-delay)

_extract = tldextract.TLDExtract(suffix_list_urls=(), cache_dir=None)


class FetchError(Exception):
    """Base class. `kind` is the short reason shown in Needs Attention."""

    kind = "error"


class RobotsDisallowed(FetchError):
    kind = "robots.txt disallows"


class Blocked(FetchError):
    kind = "blocked by site"


class HttpStatus(FetchError):
    kind = "http error"

    def __init__(self, status: int, url: str):
        super().__init__(f"HTTP {status} at {url}")
        self.status = status


class CrawlDelay(FetchError):
    kind = "crawl-delay not elapsed"


class RateLimited(CrawlDelay):
    """The domain said "too many requests" twice, so nothing more is sent to it in this run."""

    kind = "rate limited"


class NetworkError(FetchError):
    kind = "network error"


def registrable_domain(url: str) -> str:
    host = (urlsplit(url).hostname or url).lower()
    parts = _extract(host)
    return f"{parts.domain}.{parts.suffix}" if parts.suffix else host


# Project rule: these sites are never fetched, whatever their robots.txt says. Their job-alert emails are the only route.
NEVER = {"linkedin.com", "naukri.com", "iimjobs.com", "hirist.com", "hirist.tech"}


class DomainLimiter:
    """Spaces request starts per registrable domain (all subdomains share one budget)."""

    def __init__(self, interval: float = MIN_INTERVAL):
        self.interval = interval
        self._next: dict[str, float] = {}
        self.delays: dict[str, float] = {}
        self._slowed: dict[str, float] = {}
        self.closed: set[str] = set()
        self.sent: dict[str, int] = {}

    def _check(self, domain: str) -> None:
        if domain in self.closed:
            raise RateLimited(f"{domain} answered HTTP 429 twice; no more requests to it in this run")

    async def wait(self, url: str) -> None:
        domain = registrable_domain(url)
        self._check(domain)
        now = time.monotonic()
        slot = max(now, self._next.get(domain, 0.0))
        delay = self.delays.get(domain, 0.0)
        if delay > MAX_WAIT / 2 and slot - now > MAX_WAIT:
            raise CrawlDelay(f"{domain} asks for {delay:.0f}s between requests")
        self._next[domain] = slot + max(self.interval, delay, DOMAIN_INTERVAL.get(domain, 0.0) if self.interval >= 1 else 0.0)
        if slot > now:
            await asyncio.sleep(slot - now)
            self._check(domain)
            if time.monotonic() < self._slowed.get(domain, 0.0) - 0.05:  # a 429 arrived while this request was queued
                return await self.wait(url)
        self.sent[domain] = self.sent.get(domain, 0) + 1

    def slow_down(self, url: str, pause: float) -> None:
        """First 429: the whole domain goes quiet, then continues at half the speed. Another one after that: stop for this run."""
        domain, now = registrable_domain(url), time.monotonic()
        if domain in self._slowed and now >= self._slowed[domain]:
            self.closed.add(domain)
            log.warning("%s: second HTTP 429 after %d requests; stopping for this run", domain, self.sent.get(domain, 0))
            return
        if domain not in self._slowed:
            log.warning("%s: HTTP 429 after %d requests; quiet for %.0fs", domain, self.sent.get(domain, 0), pause)
        if now >= self._slowed.get(domain, 0.0):  # several replies to one burst count once
            self.delays[domain] = min(max(self.interval, self.delays.get(domain, 0.0)) * 2, max(6.0, self.delays.get(domain, 0.0)))
            self._slowed[domain] = now + pause
        self._next[domain] = max(self._next.get(domain, 0.0), now + pause)


CHALLENGE = re.compile(
    r"<title>\s*(just a moment|attention required|access denied|security check|pardon our interruption"
    r"|request rejected|are you a robot)|cf-chl-|/cdn-cgi/challenge-platform/h/[a-z]/orchestrate/|px-captcha|_Incapsula_Resource"
    r"|geo\.captcha-delivery\.com",
    re.I,
)


@dataclass
class Response:
    url: str
    status: int
    text: str
    headers: dict = field(default_factory=dict)

    def json(self):
        try:
            return jsonlib.loads(self.text)
        except ValueError as exc:
            raise FetchError(f"expected JSON at {self.url}, got: {self.text[:80]!r}") from exc


def tls_context() -> ssl.SSLContext:
    """Normal verification, plus intermediates that some sites forget to send (they must still chain to a trusted root)."""
    context = ssl.create_default_context(cafile=certifi.where())
    context.load_verify_locations(cafile=str(Path(__file__).parent.parent / "config" / "intermediates.pem"))
    return context


class Http:
    def __init__(self, timeout: float = 25.0, retries: int = 2, limiter: DomainLimiter | None = None):
        self.limiter = limiter or DomainLimiter()
        self.retries = retries
        self.requests = 0
        self._robots: dict[str, Protego | None] = {}
        self._robots_locks: dict[str, asyncio.Lock] = {}
        self.client = httpx.AsyncClient(
            http2=False,
            verify=tls_context(),
            follow_redirects=False,
            timeout=httpx.Timeout(timeout, connect=12.0),
            limits=httpx.Limits(max_connections=200, max_keepalive_connections=60),
            headers={"User-Agent": USER_AGENT, "Accept-Language": "en-GB,en;q=0.9"},
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.client.aclose()

    # -- robots -----------------------------------------------------------------
    async def _load_robots(self, origin: str) -> Protego | None:
        """None means 'everything allowed'. RFC 9309: 4xx = allow, 5xx/unreachable = disallow."""
        url = origin + "/robots.txt"
        last: Exception | None = None
        for attempt in range(2):
            try:
                target = url
                for _ in range(5):
                    await self.limiter.wait(target)
                    self.requests += 1
                    resp = await self.client.get(target)
                    if resp.is_redirect:
                        target = urljoin(target, resp.headers.get("location", ""))
                        continue
                    break
                if resp.status_code >= 500:
                    last = HttpStatus(resp.status_code, url)
                    await asyncio.sleep(2)
                    continue
                if resp.status_code >= 300:
                    return None
                body = resp.text
                if "<html" in body[:2000].lower() or "disallow" not in body.lower():
                    return None
                return Protego.parse(body)
            except httpx.HTTPError as exc:
                last = exc
                await asyncio.sleep(1)
        if isinstance(last, HttpStatus):
            return Protego.parse("User-agent: *\nDisallow: /")
        raise NetworkError(f"{type(last).__name__} for {origin}: {last}")

    async def robots_for(self, url: str) -> Protego | None:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        lock = self._robots_locks.setdefault(origin, asyncio.Lock())
        async with lock:
            if origin not in self._robots:
                rules = await self._load_robots(origin)
                self._robots[origin] = rules
                delay = rules.crawl_delay(BOT_TOKEN) if rules else None
                if delay:
                    domain = registrable_domain(url)
                    self.limiter.delays[domain] = max(self.limiter.delays.get(domain, 0.0), float(delay))
            return self._robots[origin]

    async def allowed(self, url: str) -> bool:
        rules = await self.robots_for(url)
        return rules is None or rules.can_fetch(url, BOT_TOKEN)

    # -- requests ---------------------------------------------------------------
    async def request(self, method: str, url: str, *, check_challenge: bool = True, **kw) -> Response:
        attempt = 0
        redirects = 0
        while True:
            if registrable_domain(url) in NEVER:
                raise RobotsDisallowed(f"{registrable_domain(url)} is never read directly (project rule)")
            if not await self.allowed(url):
                raise RobotsDisallowed(f"robots.txt disallows {url}")
            await self.limiter.wait(url)
            self.requests += 1
            try:
                resp = await self.client.request(method, url, **kw)
            except (httpx.HTTPError, httpx.InvalidURL, UnicodeError) as exc:
                if attempt >= self.retries or "CERTIFICATE" in str(exc) or "getaddrinfo" in str(exc):
                    raise NetworkError(f"{type(exc).__name__} at {url}: {str(exc)[:120]}") from exc
                attempt += 1
                await asyncio.sleep(1.5 * attempt)
                continue
            if resp.is_redirect and resp.headers.get("location"):
                redirects += 1
                if redirects > 8:
                    raise FetchError(f"too many redirects at {url}")
                url = urljoin(url, resp.headers["location"])
                kw.pop("params", None)
                if resp.status_code in (301, 302, 303) and method != "HEAD":
                    method = "GET"
                    for key in ("json", "data", "content"):
                        kw.pop(key, None)
                continue
            if resp.status_code == 429 or resp.status_code in (500, 502, 503, 504):
                if attempt < self.retries:
                    attempt += 1
                    try:
                        pause = float(resp.headers.get("retry-after", ""))
                    except ValueError:
                        pause = 3.0 * attempt
                    if resp.status_code == 429 and pause > 90:
                        raise Blocked(f"HTTP 429 (rate limited, asks to wait {pause:.0f}s) at {url}")
                    if resp.status_code == 429:
                        log.info("429 at %s, Retry-After: %s", url, resp.headers.get("retry-after"))
                        self.limiter.slow_down(url, max(pause, QUIET))
                        if registrable_domain(url) in self.limiter.closed:
                            raise Blocked(f"HTTP 429 (rate limited) at {url}")
                    else:
                        await asyncio.sleep(min(pause, 20.0))
                    continue
                if resp.status_code == 429:
                    raise Blocked(f"HTTP 429 (rate limited) at {url}")
            text = resp.text
            if check_challenge and CHALLENGE.search(text[:6000]):
                raise Blocked(f"bot challenge page (HTTP {resp.status_code}) at {url}")
            if resp.status_code in (401, 403, 406, 451):
                raise Blocked(f"HTTP {resp.status_code} at {url}")
            if resp.status_code >= 400:
                raise HttpStatus(resp.status_code, url)
            return Response(str(resp.url), resp.status_code, text, dict(resp.headers))

    async def get(self, url: str, **kw) -> Response:
        return await self.request("GET", url, **kw)

    async def get_json(self, url: str, **kw):
        headers = {"Accept": "application/json", **kw.pop("headers", {})}
        return (await self.request("GET", url, headers=headers, **kw)).json()

    async def post_json(self, url: str, payload, **kw):
        headers = {"Accept": "application/json", **kw.pop("headers", {})}
        return (await self.request("POST", url, json=payload, headers=headers, **kw)).json()
