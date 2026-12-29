"""Headless Chromium that follows the same rules as the HTTP client: robots.txt and 1 request/second/domain."""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass, field

from .http import CHALLENGE, USER_AGENT, Blocked, FetchError, Http, NetworkError, RobotsDisallowed

_SKIP_TYPES = {"image", "media", "font", "stylesheet", "ping", "manifest", "websocket", "eventsource", "texttrack"}
_SKIP_HOSTS = re.compile(
    r"google-analytics|googletagmanager|doubleclick|googleadservices|facebook\.|hotjar|clarity\.ms|linkedin\.|licdn\.|segment\.|newrelic|nr-data"
    r"|sentry|intercom|zopim|zendesk|hubspot|hs-scripts|hs-analytics|cookielaw|onetrust|cookiebot|trustarc|youtube|vimeo|twitter|recaptcha|hcaptcha"
    r"|datadog|optimizely|mouseflow|fullstory|drift\.com|tawk\.to|moengage|clevertap|webengage|adobedtm|demdex|omtrdc|qualtrics|appdynamics|dynatrace", re.I)


@dataclass
class Rendered:
    url: str
    html: str
    json: list[tuple[str, object]] = field(default_factory=list)   # (url, payload) of JSON the page loaded
    requests: list[dict] = field(default_factory=list)             # method/url/body/headers of XHR calls


class Browser:
    def __init__(self, http: Http, concurrency: int = 6):
        self.http = http
        self.sem = asyncio.Semaphore(concurrency)
        self._pw = self._browser = None
        self._lock = asyncio.Lock()
        self._scripts: dict[str, tuple[int, dict, bytes]] = {}  # shared libraries, so each is downloaded once per run

    async def _start(self):
        async with self._lock:
            if self._browser is None:
                from playwright.async_api import async_playwright
                self._pw = await async_playwright().start()
                self._browser = await self._pw.chromium.launch(headless=True)

    async def close(self):
        if self._browser:
            await self._browser.close()
            await self._pw.stop()
            self._browser = self._pw = None

    async def render(self, url: str, timeout: float = 60.0, settle: float = 2.5) -> Rendered:
        if not await self.http.allowed(url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")
        await self._start()
        async with self.sem:
            context = await self._browser.new_context(user_agent=USER_AGENT, locale="en-GB", timezone_id="Asia/Kolkata",
                                                      viewport={"width": 1300, "height": 1800}, service_workers="block")
            page = await context.new_page()
            out = Rendered(url, "")
            pending: set = set()

            async def route(rt):
                req = rt.request
                try:
                    if req.resource_type in _SKIP_TYPES or _SKIP_HOSTS.search(req.url) or not req.url.startswith("http"):
                        return await rt.abort()
                    if not await self.http.allowed(req.url):
                        return await rt.abort()
                    if req.resource_type == "script" and req.url in self._scripts:
                        status, headers, body = self._scripts[req.url]
                        return await rt.fulfill(status=status, headers=headers, body=body)
                    await self.http.limiter.wait(req.url)
                    self.http.requests += 1
                    if req.resource_type == "script" and req.method == "GET":
                        got = await rt.fetch(timeout=20000)
                        body = await got.body()
                        keep = {k: v for k, v in got.headers.items() if k not in ("content-encoding", "content-length", "transfer-encoding")}
                        if got.ok and len(body) < 3_000_000 and len(self._scripts) < 600:
                            self._scripts[req.url] = (got.status, keep, body)
                        return await rt.fulfill(status=got.status, headers=keep, body=body)
                    await rt.continue_()
                except Exception:  # page closed while waiting for its slot
                    try:
                        await rt.abort()
                    except Exception:
                        pass

            async def read(resp):
                try:
                    kind = (resp.headers.get("content-type") or "").lower()
                    if resp.request.resource_type in ("xhr", "fetch"):
                        out.requests.append(dict(method=resp.request.method, url=resp.url, body=resp.request.post_data, status=resp.status,
                                                 headers=resp.request.headers))
                        if "json" in kind or "text/plain" in kind:
                            out.json.append((resp.url, json.loads(await resp.text())))
                except Exception:
                    pass

            def on_response(resp):
                task = asyncio.ensure_future(read(resp))
                pending.add(task)
                task.add_done_callback(pending.discard)

            page.on("response", on_response)
            try:
                await page.route("**/*", route)
                try:
                    resp = await page.goto(url, wait_until="commit", timeout=timeout * 1000)
                except Exception as exc:
                    raise NetworkError(f"browser could not open {url}: {str(exc).splitlines()[0][:120]}") from exc
                if resp is not None and resp.status in (401, 403, 429):
                    raise Blocked(f"HTTP {resp.status} in browser at {url}")
                for state, share in (("domcontentloaded", 700), ("networkidle", 500)):
                    try:
                        await page.wait_for_load_state(state, timeout=timeout * share)
                    except Exception:  # slow page: read whatever has loaded
                        pass
                await page.wait_for_timeout(int(settle * 1000))
                try:
                    out.html = await page.content()
                except Exception:  # still navigating
                    await page.wait_for_timeout(3000)
                    out.html = await page.content()
                for frame in page.frames[1:]:
                    try:
                        out.html += f"\n<!-- frame {frame.url} -->\n" + await frame.content()
                    except Exception:
                        pass
                out.url = page.url
                if pending:
                    await asyncio.wait(pending, timeout=3)
                if CHALLENGE.search(out.html[:6000]):
                    raise Blocked(f"bot challenge page in browser at {url}")
                return out
            except FetchError:
                raise
            except Exception as exc:
                raise NetworkError(f"browser error at {url}: {str(exc)[:120]}") from exc
            finally:
                await context.close()
