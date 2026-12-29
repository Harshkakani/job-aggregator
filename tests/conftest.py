import gzip
import json
from pathlib import Path

from core.http import Blocked, HttpStatus, Response

FIXTURES = Path(__file__).parent / "fixtures"


class ReplayHttp:
    """Serves saved responses in place of the network; anything not saved is a 404."""

    def __init__(self, exchanges):
        self.exchanges, self.requests = list(exchanges), 0

    async def request(self, method, url, **kw):
        body = kw.get("json", kw.get("data"))
        for x in self.exchanges:
            if x["method"] == method and x["url"] == url and x.get("params") == kw.get("params") and x.get("body") == body:
                self.requests += 1
                if x["status"] == 403:
                    raise Blocked(url)
                return Response(x["final"], x["status"], x["text"])
        raise HttpStatus(404, url)

    async def get(self, url, **kw):
        return await self.request("GET", url, **{k: v for k, v in kw.items() if k != "headers"})

    async def get_json(self, url, **kw):
        return (await self.get(url, **kw)).json()

    async def post_json(self, url, payload, **kw):
        return (await self.request("POST", url, json=payload)).json()

    async def robots_for(self, url):
        return None


def load(name):
    return json.loads(gzip.decompress((FIXTURES / f"{name}.json.gz").read_bytes()))
