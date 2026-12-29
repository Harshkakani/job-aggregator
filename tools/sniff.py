"""Render pages and list the job-related JSON calls they make: python -m tools.sniff [-r REGEX] URL..."""
import asyncio
import json
import re
import sys

from core.browser import Browser
from core.http import Http


async def main(urls, pattern):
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
                if q["method"] == "OPTIONS" or not re.search(pattern, q["url"], re.I) or re.search(r"\.(js|css|svg|properties)(\?|$)|i18n|localiz|/config", q["url"]):
                    continue
                lines.append(f"{q['method']} {q['status']} {q['url'][:260]} body={str(q['body'])[:400]}")
                if q["url"] in data:
                    lines.append("    " + json.dumps(data[q["url"]])[:900])
            return "\n".join(lines[:24])
        for t in asyncio.as_completed([one(u) for u in urls]):
            print((await t).encode("ascii", "replace").decode(), "\n")
        await br.close()

args = sys.argv[1:]
rx = r"job|career|requis|opening|position|vacanc|search|posting"
if args and args[0] == "-r":
    rx = args[1]
    args = args[2:]
if __name__ == "__main__":
    asyncio.run(main(args, rx))
