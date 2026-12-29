"""Detect the careers page + ATS for every seed. Results are cached in .cache/detect.json.
   python -m tools.detect_all [--only substring] [--retry-failed]"""
import argparse
import asyncio
import hashlib
import json
from collections import Counter
from pathlib import Path

from core.http import Http
from detect.crawl import detect

CACHE = Path(".cache/detect.json")
PAGES = Path(".cache/pages")


def seeds():
    category = ""
    for line in Path("config/seeds.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            category = line.strip("[]")
            continue
        name, url, region = [p.strip() for p in line.split("|")]
        yield name, category, url, region


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only")
    ap.add_argument("--retry-failed", action="store_true")
    args = ap.parse_args()
    CACHE.parent.mkdir(exist_ok=True)
    PAGES.mkdir(exist_ok=True)
    cache = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    todo = []
    for name, category, url, region in seeds():
        old = cache.get(name)
        if args.only and args.only.lower() not in name.lower():
            continue
        if old and old["seed"] == url and not (args.only or (args.retry_failed and not old["ats"])):
            continue
        todo.append((name, category, url, region))
    sem = asyncio.Semaphore(60)
    async with Http(retries=1) as http:
        async def one(name, category, url, region):
            async with sem:
                try:
                    d = await asyncio.wait_for(detect(http, url), 150)
                except Exception as exc:
                    cache[name] = dict(seed=url, category=category, region=region, careers_url="", ats="", ats_url="",
                                       candidates=[], tried=[], error=f"{type(exc).__name__}: {exc}", pages=[])
                    return
                files = []
                for page_url, text in d.pages.items():
                    fn = hashlib.md5(page_url.encode()).hexdigest()[:12] + ".html"
                    (PAGES / fn).write_text(text, encoding="utf-8")
                    files.append([page_url, fn, len(text)])
                cache[name] = dict(seed=url, category=category, region=region, careers_url=d.careers_url, ats=d.ats,
                                   ats_url=d.ats_url, candidates=d.candidates[:8], tried=d.tried, error=d.error, pages=files)
        await asyncio.gather(*(one(*t) for t in todo))
    CACHE.write_text(json.dumps(cache, indent=1, ensure_ascii=False), encoding="utf-8")
    print(Counter(v["ats"] or ("unknown" if v["careers_url"] else "no careers page") for v in cache.values()).most_common())


if __name__ == "__main__":
    asyncio.run(main())
