"""Reads job-alert emails from Naukri, LinkedIn and iimjobs. DISABLED until you complete the Gmail steps in the README.

Only the emails are read. The job pages they link to are never requested.
"""
from __future__ import annotations

import base64
import json
import os
import re
from datetime import datetime, timezone
from email import message_from_bytes, policy
from email.message import EmailMessage
from urllib.parse import parse_qs, unquote, urlsplit

from bs4 import BeautifulSoup

from core.http import FetchError
from core.models import Company, FetchResult, Job
from normalize import clean_text, extract_experience, locate
from .base import Adapter, Context, register

SENDERS = {"naukri": r"naukri\.com", "linkedin": r"linkedin\.com", "iimjobs": r"iimjobs\.com|hirist\.(tech|com)"}
QUERY = "newer_than:3d (from:naukri.com OR from:linkedin.com OR from:iimjobs.com) (job OR jobs OR alert OR opening OR hiring)"
JOB_LINK = {
    "naukri": re.compile(r"naukri\.com/(?:job-listings|.*jobid|mailers|.*jd)", re.I),
    "linkedin": re.compile(r"linkedin\.com/(?:comm/)?jobs/view/", re.I),
    "iimjobs": re.compile(r"(?:iimjobs|hirist)\.\w+/j/", re.I),
}
_BUTTON = re.compile(r"^(view|apply|see|show|more|save|unsubscribe|search|manage|edit|similar|know more|click)\b", re.I)


def enabled() -> bool:
    return os.environ.get("GMAIL_ENABLED", "").strip().lower() in ("1", "true", "yes")


def unwrap(url: str) -> str:
    """Follow tracking wrappers that carry the real address in a parameter, without requesting anything."""
    for _ in range(3):
        query = parse_qs(urlsplit(url).query)
        inner = next((v[0] for k, v in query.items() if k.lower() in ("url", "u", "redirect", "redirecturl", "target", "dest") and v[0].startswith("http")), "")
        if not inner:
            break
        url = unquote(inner)
    return url


def job_ref(kind: str, url: str) -> tuple[str, str]:
    """(stable id, clean URL)"""
    rx = {"naukri": r"-(\d{9,})(?:\?|$)|jobid=(\d+)", "linkedin": r"/jobs/view/(?:[^/?]*-)?(\d{6,})", "iimjobs": r"/j/[^/?]*?-(\d{5,})"}[kind]
    m = re.search(rx, url, re.I)
    ident = next((g for g in m.groups() if g), "") if m else ""
    if kind == "linkedin" and ident:
        return ident, f"https://www.linkedin.com/jobs/view/{ident}/"
    return ident, url.split("?")[0] if ident and "jobid=" not in url.lower() else url


def parse_email(message: EmailMessage) -> list[dict]:
    sender = str(message.get("From", ""))
    kind = next((k for k, rx in SENDERS.items() if re.search(rf"@[\w.-]*(?:{rx})", sender, re.I)), "")
    body = message.get_body(preferencelist=("html", "plain"))
    if not kind or body is None:
        return []
    try:
        posted = message["Date"].datetime.date()
    except (AttributeError, TypeError):
        posted = datetime.now(timezone.utc).date()
    soup, out = BeautifulSoup(body.get_content(), "lxml"), {}
    for tag in soup(["style", "script"]):
        tag.decompose()
    links = [(a, unwrap(a["href"])) for a in soup.find_all("a", href=True)]
    links = [(a, u) for a, u in links if JOB_LINK[kind].search(u)]
    for a, url in links:
        ident, clean = job_ref(kind, url)
        key = ident or clean
        title = clean_text(a.get_text(" "))
        if not title or _BUTTON.match(title) or len(title) > 140 or key in out:
            continue
        # The card is the largest block around the link that still mentions only this job.
        card = a
        while card.parent is not None and card.parent.name not in ("body", "html", "[document]"):
            others = {job_ref(kind, u)[0] or u for b, u in links if card.parent in b.parents}
            if len(others) > 1:
                break
            card = card.parent
        lines = [clean_text(t) for t in card.get_text("\n").split("\n")]
        lines = [t for t in lines if t and t != title and not _BUTTON.match(t)]
        company, place = "", ""
        for line in lines:
            m = re.match(r"(.{2,80}?)\s+[·•|]\s+(.{2,80})$", line)  # LinkedIn: "Company · Mumbai, India"
            if m and not company:
                company, place = m.group(1), m.group(2)
                break
        if not company:
            # "Company - Job title (3-6 yrs)" is how iimjobs writes titles.
            m = re.match(r"(.{2,60}?)\s+-\s+(.{4,})", title) if kind == "iimjobs" else None
            if m:
                company, title = m.group(1), m.group(2)
            else:
                company = next((t for t in lines if not re.search(r"\d+\s*(-|to)?\s*\d*\s*(yrs?|years?)|₹|lacs|lpa|ago$", t, re.I) and not locate(t, "GL").city), "")
        place = place or next((t for t in lines if t != company and locate(t, "GL").city), "")
        text = " ".join([title] + lines)
        m = re.search(r"\d+\s*(?:-|to)\s*\d+\s*(?:yrs?|years?)|\d+\+?\s*(?:yrs?|years?)", text, re.I)
        title = re.sub(r"\s*\(\s*\d+\s*(-|to)\s*\d+\s*(yrs?|years?)\s*\)\s*$", "", title, flags=re.I)
        out[key] = dict(kind=kind, title=title, company=company, location=place[:120], url=clean, job_id=ident, posted=posted,
                        experience=m.group(0) if m else extract_experience(text))
    return list(out.values())


@register
class GmailAlerts(Adapter):
    name = "gmail"
    structured = False

    def to_job(self, board: Company, item: dict) -> Job:
        job = self.job(board, item["title"], item["url"], location=item["location"], job_id=item["job_id"], posted=item["posted"], scope=item["kind"])
        job.company, job.experience, job.company_category, job.region = item["company"] or "Not stated", item["experience"], "", "IN"
        return job

    async def fetch(self, ctx: Context, company: Company) -> FetchResult:
        if not enabled():
            raise FetchError("Gmail adapter is switched off; see README")
        auth = json.loads(os.environ["GMAIL_OAUTH_JSON"])  # client_id, client_secret, refresh_token (read-only scope)
        async with ctx.http.client.stream("POST", "https://oauth2.googleapis.com/token", data={**auth, "grant_type": "refresh_token"}) as resp:
            await resp.aread()
            if resp.status_code != 200:
                raise FetchError(f"Google refused the Gmail token (HTTP {resp.status_code}); repeat the consent step in the README")
            token = resp.json()["access_token"]
        head, base = {"Authorization": f"Bearer {token}"}, "https://gmail.googleapis.com/gmail/v1/users/me/messages"
        jobs: dict[str, Job] = {}
        listing = (await ctx.http.client.get(base, params={"q": QUERY, "maxResults": 60}, headers=head)).json()
        for ref in listing.get("messages") or []:
            raw = (await ctx.http.client.get(f"{base}/{ref['id']}", params={"format": "raw"}, headers=head)).json()["raw"]
            for item in parse_email(message_from_bytes(base64.urlsafe_b64decode(raw), policy=policy.default)):
                job = self.to_job(company, item)
                jobs.setdefault(job.uid, job)
        # Alerts only announce jobs; not being in a new email says nothing about closing.
        return FetchResult(list(jobs.values()), False, note="job-alert emails")
