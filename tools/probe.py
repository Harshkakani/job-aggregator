"""Ad-hoc probe using the polite client: python -m tools.probe URL [URL...] ; POST with url::json."""
import asyncio
import sys

from core.http import Http


async def main(items):
    async with Http(retries=0) as http:
        async def one(item):
            url, _, body = item.partition("::")
            try:
                if body:
                    import json
                    r = await http.request("POST", url, json=json.loads(body), headers={"Accept": "application/json"})
                else:
                    r = await http.get(url)
                return f"[{r.status}] {r.url} len={len(r.text)} type={r.headers.get('content-type')}\n{r.text[:LIMIT]}"
            except Exception as exc:
                return f"[ERR] {item[:150]} {type(exc).__name__}: {exc}"
        for out in await asyncio.gather(*(one(i) for i in items)):
            print(out.encode("ascii", "replace").decode(), "\n" + "-" * 60)


LIMIT = 600
args = sys.argv[1:]
if args and args[0].isdigit():
    LIMIT = int(args.pop(0))
asyncio.run(main(args))
