"""Render pages and list the XHR/JSON calls they make: python -m tools.sniff URL..."""
import asyncio
import sys

from core.browser import Browser
from core.http import Http


async def main(urls):
    async with Http(retries=0) as http:
        br = Browser(http)

        async def one(u):
            try:
                r = await br.render(u)
            except Exception as exc:
                return f"## {u}\nERR {exc}"
            lines = [f"## {u} -> {r.url} html={len(r.html)}"]
            data = dict(r.json)
            for q in r.requests:
                if q["status"] == 204 or q["method"] == "OPTIONS":
                    continue
                lines.append(f"{q['method']} {q['status']} {q['url'][:230]} body={str(q['body'])[:260]}")
                if q["url"] in data:
                    lines.append("    " + str(data[q["url"]])[:330])
            return "\n".join(lines[:60])
        for t in asyncio.as_completed([one(u) for u in urls]):
            print((await t).encode("ascii", "replace").decode(), "\n")
        await br.close()

asyncio.run(main(sys.argv[1:]))
