"""Save real responses for the adapter tests: python -m tools.record_fixtures [adapter ...]
Each fixture holds the exchanges of one live fetch (the first few requests), gzipped, with session tokens removed."""
import asyncio
import copy
import gzip
import json
import re
import sys
from datetime import date
from pathlib import Path

from adapters import REGISTRY, Context
from core.http import Blocked, Http
from core.models import Company

OUT = Path("tests/fixtures")
MAX_REQUESTS = 6
SAMPLES = {
    "workday": ("https://abglobal.wd1.myworkdayjobs.com/alliancebernsteincareers", "GL"),
    "oracle": ("https://fa-ewji-saasfaprod1.fa.ocs.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1", "IN"),
    "greenhouse": ("https://boards.greenhouse.io/worldquant", "GL"),
    "lever": ("https://jobs.lever.co/cred", "IN"),
    "ashby": ("https://jobs.ashbyhq.com/glomo", "IN"),
    "workable": ("https://apply.workable.com/fundingsocieties", "GL"),
    "recruitee": ("https://bunq.recruitee.com", "GL"),
    "bamboohr": ("https://frostsullivan.bamboohr.com/careers", "GL"),
    "keka": ("https://alchemycapital.keka.com/careers", "IN"),
    "hibob": ("https://dymon.careers.hibob.com/jobs", "GL"),
    "peoplestrong": ("https://tatacapital-careers.peoplestrong.com", "IN"),
    "teamtailor": ("https://career.teamtailor.com/jobs", "GL"),
    "personio": ("https://personio.jobs.personio.de", "GL"),
    "pinpoint": ("https://workwithus.pinpointhq.com", "GL"),
    "breezy": ("https://breezy.breezy.hr", "GL"),
    "rippling": ("https://ats.rippling.com/rippling/jobs", "GL"),
    "cornerstone": ("https://jtcgroup.csod.com/ux/ats/careersite/4/home?c=jtcgroup", "GL"),
    "eightfold": ("https://mlp.eightfold.ai/careers", "GL"),
    "darwinbox": ("https://emkay.darwinbox.in/ms/candidate/careers", "IN"),
    "ripplehire": ("https://axissecurities.ripplehire.com/candidate/?token=aA6ANFk4CHLUkuOVBmxq&source=CAREERSITE", "IN"),
    "zoho": ("https://corporateprofessionals.zohorecruit.in/jobs/Careers", "IN"),
    "successfactors": ("https://southasiacareers.deloitte.com/", "IN"),
    "avature": ("https://bloomberg.avature.net/careers", "GL"),
    "phenom": ("https://careers.allianz.com/global/en", "GL"),
    "radancy": ("https://careers.alterdomus.com/en", "GL"),
    "jobvite": ("https://jobs.jobvite.com/nutanix", "GL"),
    "jazzhr": ("https://antler.applytojob.com/apply", "GL"),
    "kula": ("https://careers.kula.ai/stashaway", "GL"),
    "smartrecruiters": ("https://careers.smartrecruiters.com/Experian", "GL"),
    "getro": ("https://jobs.3one4capital.com/jobs", "GL"),
    "consider": ("https://careers.celesta.vc/jobs", "GL"),
    "quintedge": ("https://jobs.quintedge.com", "GL"),
    "freshteam": ("https://dspim.freshteam.com/jobs", "IN"),
    "taleo": ("https://iaea.taleo.net/careersection/ex/jobsearch.ftl", "GL"),
    "mynexthire": ("https://angelone.mynexthire.com/employer/jobs", "IN"),
    "vccareers": ("https://venturecapitalcareers.com/jobs", "GL"),
}


class Enough(Exception):
    pass


class Recorder(Http):
    def __init__(self):
        super().__init__(retries=1)
        self.log = []

    async def request(self, method, url, **kw):
        if len(self.log) >= MAX_REQUESTS:
            raise Enough
        try:
            resp = await super().request(method, url, **kw)
        except Blocked:
            self.log.append(dict(method=method, url=url, params=kw.get("params"), body=kw.get("json", kw.get("data")), final=url, status=403, text=""))
            raise
        body = copy.deepcopy(kw.get("json", kw.get("data")))
        self.log.append(dict(method=method, url=url, params=kw.get("params"), body=body, final=resp.url, status=resp.status, text=scrub(resp.text)))
        return resp


def scrub(text: str) -> str:
    text = re.sub(r'(csrfToken"\s*:\s*")[^"]+', r"\1TEST", text)
    text = re.sub(r"AIza[\w-]{30,}", "TEST", text)
    text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]*\w", "someone@example.com", text)  # recruiter addresses
    text = re.sub(r"eyJ[\w-]{20,}\.eyJ[\w-]{20,}\.[\w-]+", "TEST", text)
    text = re.sub(r"(?is)<style[^>]*>.*?</style>|<svg.*?</svg>", "", text)
    return re.sub(r"data:image/[^\"')]+", "", text)


async def record(name: str) -> str:
    url, region = SAMPLES[name]
    async with Recorder() as http:
        company = Company("Sample", "", url, name, url, region, origin="board" if name in ("getro", "consider", "quintedge", "vccareers") else "config")
        try:
            await REGISTRY[name].fetch(Context(http, None, today=date.today()), company)
        except Enough:
            pass
        except Exception as exc:
            return f"{name}: FAILED {type(exc).__name__} {exc}"
        data = dict(adapter=name, url=url, region=region, recorded=date.today().isoformat(), exchanges=http.log)
        path = OUT / f"{name}.json.gz"
        path.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode(), mtime=0))
        return f"{name}: {len(http.log)} exchanges, {path.stat().st_size // 1024} KB"


async def main(names):
    OUT.mkdir(parents=True, exist_ok=True)
    for line in asyncio.as_completed([record(n) for n in names or SAMPLES]):
        print(await line, flush=True)

if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
