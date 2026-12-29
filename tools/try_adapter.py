"""Run one adapter live and print a compact summary: python -m tools.try_adapter ATS URL [GL|IN] ..."""
import asyncio
import sys
import time
from datetime import date

from adapters import REGISTRY, Context
from core.browser import Browser
from core.http import Http
from core.models import Company
from normalize import is_relevant, locate


async def one(http, br, ats, url, region):
    ctx = Context(http, br, today=date.today())
    adapter = REGISTRY[ats]
    t = time.time()
    try:
        r = await asyncio.wait_for(adapter.fetch(ctx, Company("Test", ats=ats, ats_url=url, careers_url=url, region=region)), 200)
    except Exception as exc:
        return f"!! {ats} {url[:80]} {type(exc).__name__}: {str(exc)[:200]}"
    here = [j for j in r.jobs if locate(j.location, region).keep]
    rel = [j for j in here if is_relevant(j.title)]
    lines = [f"== {ats} {url[:80]} raw={r.raw} jobs={len(r.jobs)} place={len(here)} relevant={len(rel)} complete={r.complete} {time.time() - t:.0f}s {r.note}"]
    if adapter.has_detail and (rel or here):
        try:
            await adapter.detail(ctx, (rel or here)[0])
        except Exception as exc:
            lines.append(f"   detail failed: {type(exc).__name__} {str(exc)[:150]}")
    for j in (rel or r.jobs)[:3]:
        lines.append(f"   {j.title[:70]} | {j.location[:60]} | {j.posted} | {j.job_id} | desc={len(j.description)} exp={j.experience} | {j.url[:110]}")
    return "\n".join(lines)


async def main(args):
    async with Http(retries=1) as http:
        br = Browser(http)
        todo = [a.split("=", 1) for a in args]
        for f in asyncio.as_completed([one(http, br, a, u.removeprefix("IN:"), "IN" if u.startswith("IN:") else "GL") for a, u in todo]):
            print((await f).encode("ascii", "replace").decode(), flush=True)
        await br.close()

asyncio.run(main(sys.argv[1:]))
