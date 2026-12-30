"""Recognise applicant tracking systems from URLs found in a careers page."""
from __future__ import annotations

import html
import re
from urllib.parse import unquote

# (ats, regex, canonical board URL template). Order matters: most specific first.
_S = r"([A-Za-z0-9][A-Za-z0-9_-]*)"
RULES: list[tuple[str, str, str]] = [
    ("workday", rf"https?://{_S}\.(wd\d+)\.myworkdayjobs(?:-impl)?\.com/(?:wday/cxs/[^/]+/)?(?:[a-z]{{2}}-[A-Z]{{2}}/)?{_S}",
     "https://{0}.{1}.myworkdayjobs.com/{2}"),
    ("workday", rf"https?://(wd\d+)\.myworkdaysite\.com/(?:[a-z]{{2}}-[A-Z]{{2}}/)?recruiting/{_S}/{_S}",
     "https://{0}.myworkdaysite.com/recruiting/{1}/{2}"),
    ("oracle", r"https?://([a-z0-9.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/(?:[a-zA-Z-]+/)?sites?/([A-Za-z0-9_-]+)",
     "https://{0}/hcmUI/CandidateExperience/en/sites/{1}"),
    ("greenhouse", rf"https?://(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/embed/job_(?:board|app)(?:/js)?\?(?:[^\"'\s]*?&)?for={_S}",
     "https://boards.greenhouse.io/{0}"),
    ("greenhouse", rf"https?://boards-api(?:\.eu)?\.greenhouse\.io/v1/boards/{_S}", "https://boards.greenhouse.io/{0}"),
    ("greenhouse", rf"https?://(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?!embed){_S}", "https://boards.greenhouse.io/{0}"),
    ("lever", rf"https?://(?:jobs|api)(\.eu)?\.lever\.co/(?:v0/postings/)?{_S}", "https://jobs{0}.lever.co/{1}"),
    ("ashby", r"https?://(?:jobs\.ashbyhq\.com|api\.ashbyhq\.com/posting-api/job-board)/([A-Za-z0-9%._-]+)", "https://jobs.ashbyhq.com/{0}"),
    ("smartrecruiters", rf"https?://(?:careers|jobs|api)\.smartrecruiters\.com/(?:v1/companies/)?{_S}", "https://careers.smartrecruiters.com/{0}"),
    ("icims", r"https?://([a-z0-9-]+)\.icims\.com", "https://{0}.icims.com/jobs/search"),
    ("workable", rf"https?://apply\.workable\.com/(?:api/v\d/(?:widget/)?accounts/)?(?!api/){_S}", "https://apply.workable.com/{0}"),
    ("workable", r"https?://(?!www|apply|help|resources|get)([a-z0-9-]+)\.workable\.com", "https://apply.workable.com/{0}"),
    ("recruitee", r"https?://(?!www|api|docs|support|assets)([a-z0-9-]+)\.recruitee\.com", "https://{0}.recruitee.com"),
    ("jobvite", rf"https?://jobs\.jobvite\.com/(?:careers/)?{_S}", "https://jobs.jobvite.com/{0}"),
    ("eightfold", r"https?://(?!www|static|app\b)([a-z0-9-]+)\.eightfold\.ai", "https://{0}.eightfold.ai/careers"),
    ("avature", r"https?://([a-z0-9-]+)\.avature\.net/((?:[A-Za-z_-]+/)?[A-Za-z0-9_-]*[Cc]areers?[A-Za-z0-9_-]*)", "https://{0}.avature.net/{1}"),
    ("bamboohr", r"https?://(?!www|partners|documentation|help|api\b)([a-z0-9-]+)\.bamboohr\.com", "https://{0}.bamboohr.com/careers"),
    ("keka", r"https?://(?!www|help|developers|cdn|login|app\b)([a-z0-9-]+)\.keka\.com", "https://{0}.keka.com/careers"),
    ("mynexthire", r"https?://(?!www)([a-z0-9-]+)\.mynexthire\.com", "https://{0}.mynexthire.com/employer/jobs"),
    ("darwinbox", r"https?://(?!www|assets|cdn)([a-z0-9-]+)\.darwinbox\.(in|com)", "https://{0}.darwinbox.{1}/ms/candidate/careers"),
    ("zoho", r"https?://(?!www|static|recruit|help)([a-z0-9-]+)\.zohorecruit\.(in|com|eu)(/jobs/[A-Za-z0-9_-]+)?", "https://{0}.zohorecruit.{1}{2}"),
    ("freshteam", r"https?://(?!www|assets)([a-z0-9-]+)\.freshteam\.com", "https://{0}.freshteam.com/jobs"),
    ("teamtailor", r"https?://(?!www|api|app|support|scripts|assets|cdn)([a-z0-9-]+(?:\.[a-z]{2,3})?)\.teamtailor\.com", "https://{0}.teamtailor.com/jobs"),
    ("personio", r"https?://([a-z0-9-]+)\.jobs\.personio\.(de|com)", "https://{0}.jobs.personio.{1}"),
    ("pinpoint", r"https?://(?!www|app)([a-z0-9-]+)\.pinpointhq\.com", "https://{0}.pinpointhq.com"),
    ("breezy", r"https?://(?!www|app|assets)([a-z0-9-]+)\.breezy\.hr", "https://{0}.breezy.hr"),
    ("jazzhr", r"https?://(?!www|app)([a-z0-9-]+)\.applytojob\.com", "https://{0}.applytojob.com/apply"),
    ("bullhorn", r"https?://(public-rest\d+\.bullhornstaffing\.com/rest-services/[a-z0-9]+)", "https://{0}"),
    ("rippling", rf"https?://ats\.(?:[a-z0-9]+\.)?rippling\.com/(?:[a-z]{{2}}-[A-Z]{{2}}/)?{_S}", "https://ats.rippling.com/{0}/jobs"),
    ("peoplestrong", r"https?://([a-z0-9-]+)\.peoplestrong\.com", "https://{0}.peoplestrong.com"),
    ("turbohire", r"https?://([a-z0-9-]+)\.turbohire\.co", "https://{0}.turbohire.co"),
    ("ripplehire", r"https?://([a-z0-9-]+)\.ripplehire\.com([^\s\"'<>]*)", "https://{0}.ripplehire.com{1}"),
    ("cornerstone", r"https?://([a-z0-9-]+)\.csod\.com/ux/ats/careersite/(\d+)", "https://{0}.csod.com/ux/ats/careersite/{1}/home?c={0}"),
    ("taleo", r"https?://([a-z0-9-]+)\.taleo\.net/careersection/([A-Za-z0-9_+-]+)", "https://{0}.taleo.net/careersection/{1}/jobsearch.ftl"),
    ("successfactors", r"https?://(career\d*|jobs)\.(successfactors|sapsf)\.(com|eu|cn)/[^\"'\s<>]*?(?:career_)?company=([A-Za-z0-9_%-]+)",
     "https://{0}.{1}.{2}/career?company={3}"),
    ("ultipro", r"https?://(recruiting\d*\.ultipro\.(?:com|ca))/([A-Z0-9a-z]+)/JobBoard/([0-9a-f-]{36})", "https://{0}/{1}/JobBoard/{2}"),
    ("dayforce", rf"https?://jobs\.dayforcehcm\.com/(?:[a-z]{{2}}-[A-Z]{{2}}/)?{_S}/{_S}", "https://jobs.dayforcehcm.com/en-US/{0}/{1}"),
    ("paylocity", r"https?://recruiting\.paylocity\.com/recruiting/jobs/All/([0-9a-f-]{36})", "https://recruiting.paylocity.com/recruiting/jobs/All/{0}"),
    ("adp", r"https?://workforcenow\.adp\.com/[^\"'\s<>]*?cid=([0-9a-f-]{36})", "https://workforcenow.adp.com/mascsr/default/mdf/recruitment/recruitment.html?cid={0}"),
    ("hibob", r"https?://([a-z0-9-]+)\.careers\.hibob\.com", "https://{0}.careers.hibob.com/jobs"),
    ("comeet", r"https?://www\.comeet\.com/jobs/([A-Za-z0-9_-]+)/([0-9A-F.]+)", "https://www.comeet.com/jobs/{0}/{1}"),
    ("kula", rf"https?://careers\.kula\.ai/{_S}", "https://careers.kula.ai/{0}"),
    ("notion", r"https?://([a-z0-9-]+\.notion\.site)/([^\s\"'<>]+)", "https://{0}/{1}"),
]
_COMPILED = [(name, re.compile(rx), tpl) for name, rx, tpl in RULES]

_BAD_SLUGS = {"embed", "www", "api", "v1", "jobs", "careers", "js", "static", "assets", "cdn", "sdk", "wday", "robots", "company", "favicon"}
_BAD_SUBDOMAIN = {"www", "api", "cdn", "static", "assets", "help", "support", "login", "app", "docs", "blog"}

# Systems served from the employer's own domain: recognised by page contents.
HOSTED: list[tuple[str, str]] = [
    ("phenom", r"phApp\.ddo|cdn\.phenompeople\.com|phenompeople\.com/CareerConnectResources|\"refNum\"\s*:"),
    ("successfactors", r"rmkcdn\.successfactors\.com|/platform/js/j2w|j2w\.init|jobs2web|class=\"jobTitle-link\""),
    ("eightfold", r"static\.vscdn\.net|eightfold\.ai/|window\.EF_|smartApplyData"),
    ("radancy", r"tbcdn\.talentbrew\.com|data-org-id=|talentbrew"),
    ("jibe", r"app\.jibecdn\.com|jibeapply|window\.jibe|data-jibe"),
    ("attrax", r"attrax\.co\.uk|attraxcdn|class=\"attrax-"),
    ("avature", r"avature\.net|class=\"[^\"]*avature|/careers/SearchJobs"),
    ("getro", r"cdn\.getro\.com|getro\.com|\"powered-by-getro"),
    ("consider", r"consider\.com|\"considerJobs|consider-boards"),
    ("teamtailor", r"teamtailor-cdn\.com|assets-aws\.teamtailor"),
    ("recruitee", r"recruitee\.com/|recruiteecdn"),
    ("pinpoint", r"pinpointhq\.com"),
]
_HOSTED = [(name, re.compile(rx, re.I)) for name, rx in HOSTED]


def _clean(text: str) -> str:
    return unquote(html.unescape(text.replace("\\/", "/").replace("\\u002F", "/").replace("\\u0026", "&")))


def match_url(url: str) -> tuple[str, str] | None:
    """Return (ats, canonical board URL) when a URL belongs to a known hosted ATS."""
    for found in iter_matches(url):
        return found
    return None


def iter_matches(text: str):
    text = _clean(text)
    seen = set()
    for name, rx, tpl in _COMPILED:
        for m in rx.finditer(text):
            groups = [g or "" for g in m.groups()]
            if name in ("greenhouse", "lever", "ashby", "smartrecruiters", "workable", "jobvite", "kula", "rippling") \
                    and groups[-1].lower() in _BAD_SLUGS:
                continue
            if name == "workday" and groups[-1].lower() in {"wday", "en-us"}:
                continue
            if tpl.startswith("https://{0}.") and groups[0].lower() in _BAD_SUBDOMAIN:
                continue
            item = (name, tpl.format(*groups).rstrip("/"))
            if item not in seen:
                seen.add(item)
                yield item


def find_ats(page_html: str, page_url: str = "") -> list[tuple[str, str]]:
    """All ATS candidates in a page, best first. Self-hosted systems map to the page URL."""
    found = list(iter_matches(page_url)) if page_url else []
    found += [m for m in iter_matches(page_html) if m not in found]
    clean = page_html
    for name, rx in _HOSTED:
        if any(f[0] == name for f in found):
            continue
        if rx.search(clean):
            found.append((name, page_url))
    return found
