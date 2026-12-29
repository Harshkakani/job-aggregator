"""Turn seeds + detection results + manual fixes into config/companies.csv."""
import json
from pathlib import Path

from config import save_companies
from core.models import Company
from detect import match_url
from tools.detect_all import seeds

OVERRIDES = Path("config/overrides.txt")


def overrides():
    """Name | ats | ats url | [note]. ats '-' switches the company off with the note as the reason."""
    out = {}
    if OVERRIDES.exists():
        for line in OVERRIDES.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                parts = [p.strip() for p in line.split("|")] + ["", ""]
                out[parts[0]] = parts[1:4]
    return out


def main():
    cache, fixes, out = json.loads(Path(".cache/detect.json").read_text(encoding="utf-8")), overrides(), []
    names = set()
    for name, category, url, region in seeds():
        if name in names:
            continue
        names.add(name)
        hit = cache.get(name, {})
        if not hit and match_url(url):  # a link straight to a careers system needs no detection
            hit = dict(zip(("ats", "ats_url"), match_url(url)))
        c = Company(name, category, hit.get("careers_url") or url, hit.get("ats", ""), hit.get("ats_url", ""), region)
        if name in fixes:
            ats, ats_url, note = fixes[name]
            if ats_url and ats == "generic":
                c.careers_url = ats_url
            if ats == "-":
                c.active, c.note = False, note
            else:
                c.ats, c.ats_url, c.note = ats, ats_url, note
        if c.ats in ("notion", "consider", "getro"):
            c.ats = c.ats_url = ""
        out.append(c)
    save_companies(out)
    print(len(out), "companies,", sum(bool(c.ats) for c in out), "with a detected ATS")


if __name__ == "__main__":
    main()
