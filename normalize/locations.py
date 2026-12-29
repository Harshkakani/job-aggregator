"""Location matching: India (all cities), UAE, Singapore and remote."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .text import clean_text

INDIA = {
    "Mumbai": "mumbai|bombay|navi mumbai|thane|bkc|bandra|lower parel|powai|goregaon|andheri|airoli|vikhroli",
    "Bengaluru": "bengaluru|bangalore|bengalaru|banglore|whitefield",
    "Gurugram": "gurugram|gurgaon", "Noida": "noida|greater noida", "New Delhi": "new delhi|delhi|delhi ncr|ncr",
    "Faridabad": "faridabad", "Hyderabad": "hyderabad|secunderabad|telangana", "Chennai": "chennai|madras", "Pune": "pune|poona",
    "Kolkata": "kolkata|calcutta", "Ahmedabad": "ahmedabad|ahmadabad", "GIFT City": "gift city|gandhinagar", "Jaipur": "jaipur",
    "Kochi": "kochi|cochin|ernakulam", "Thiruvananthapuram": "thiruvananthapuram|trivandrum", "Coimbatore": "coimbatore",
    "Chandigarh": "chandigarh|mohali|panchkula", "Indore": "indore", "Lucknow": "lucknow", "Nagpur": "nagpur", "Surat": "surat",
    "Vadodara": "vadodara|baroda", "Rajkot": "rajkot", "Bhubaneswar": "bhubaneswar|bhubaneshwar", "Visakhapatnam": "visakhapatnam|vizag",
    "Goa": "goa|panaji", "Bhopal": "bhopal", "Patna": "patna", "Mangaluru": "mangaluru|mangalore", "Mysuru": "mysuru|mysore",
    "Nashik": "nashik|nasik", "Kanpur": "kanpur", "Ranchi": "ranchi", "Raipur": "raipur", "Guwahati": "guwahati", "Madurai": "madurai",
    "Dehradun": "dehradun", "Ludhiana": "ludhiana", "Amritsar": "amritsar", "Agra": "agra", "Varanasi": "varanasi", "Udaipur": "udaipur",
    "Jodhpur": "jodhpur", "Aurangabad": "aurangabad", "Kolhapur": "kolhapur", "Vijayawada": "vijayawada", "Hubballi": "hubli|hubballi",
}
STATES = ("maharashtra|karnataka|tamil nadu|haryana|uttar pradesh|west bengal|gujarat|kerala|rajasthan|andhra pradesh|madhya pradesh"
          "|odisha|uttarakhand|jharkhand|chhattisgarh|assam|bihar")
UAE = {"Dubai": "dubai|difc", "Abu Dhabi": "abu dhabi|adgm", "Sharjah": "sharjah"}
_UAE_ANY = re.compile(r"\b(u\.?a\.?e\.?|united arab emirates)(?![a-z])|^AE(?=\s*,|$)|,\s*AE$", re.I)
_CITY = [(city, "India", re.compile(rf"\b({rx})\b", re.I)) for city, rx in INDIA.items()]
_CITY += [(city, "UAE", re.compile(rf"\b({rx})\b", re.I)) for city, rx in UAE.items()]
_CITY += [("Singapore", "Singapore", re.compile(r"\b(singapore|sgp)\b|^SG(?=\s*,|$)|,\s*SG$", re.I))]
CITY_WORDS = {w for rx in list(INDIA.values()) + list(UAE.values()) for w in rx.split("|") if " " not in w} | {"mumbai"}

_INDIA_ANY = re.compile(rf"\b(india|bharat|ind|{STATES}|pan[- ]india)\b|\b(MH|KA|HR|TN|DL|UP|TG|TS|GJ|WB|KL|RJ),\s*IN\b", re.I)
_REMOTE = re.compile(r"\b(remote|work from home|wfh|anywhere|home[- ]based|telecommute|worldwide)\b", re.I)
_REMOTE_OK = re.compile(r"\b(apac|asia|global|worldwide|anywhere|emea|middle east|international)\b", re.I)
_ELSEWHERE = re.compile(
    r"\b(united states|usa?|u\.s\.a?\.?|canada|united kingdom|uk|england|scotland|ireland|germany|france|spain|italy|poland|netherlands|belgium"
    r"|switzerland|sweden|norway|denmark|finland|portugal|austria|romania|hungary|czech\w*|greece|turkey|israel|egypt|south africa|nigeria|kenya"
    r"|australia|new zealand|japan|china|hong kong|taiwan|korea|philippines|malaysia|indonesia|thailand|vietnam|brazil|mexico|colombia|argentina"
    r"|chile|costa rica|pakistan|bangladesh|sri lanka|saudi arabia|qatar|kuwait|bahrain|oman|luxembourg|new york|london|europe|eu|americas?|latam"
    r"|north america|california|texas|florida|illinois|massachusetts|new jersey|pennsylvania|ohio|georgia|virginia|colorado|arizona|washington"
    r"|chicago|boston|san francisco|toronto|sydney|melbourne|dublin|paris|manila|kuala lumpur|tokyo|shanghai|beijing|riyadh)\b"
    r"|,\s*(AL|AZ|CA|CO|CT|DC|FL|GA|IL|MA|MD|MI|MN|MO|NC|NJ|NV|NY|OH|OR|PA|TN|TX|UT|VA|WA|WI)\b(?!,\s*IN\b)", re.I)


@dataclass(frozen=True)
class Location:
    keep: bool
    country: str = ""
    city: str = ""       # first matching city, used in the dedupe key


def locate(raw: str, region: str = "GL") -> Location:
    text = clean_text(raw)
    if not text or re.fullmatch(r"\d+ locations?|multiple( locations)?|various( locations)?|n/?a|-", text, re.I):
        # Nothing usable: an India-based firm means India; otherwise keep because we are unsure.
        return Location(True, "India" if region == "IN" else "", "")
    hits = []
    for city, country, rx in _CITY:
        m = rx.search(text)
        if m:
            hits.append((m.start(), city, country))
    named_india = bool(_INDIA_ANY.search(text))
    if hits:
        hits.sort()
        countries = {h[2] for h in hits}
        # "Hyderabad, Pakistan", "Kochi, Japan", "Delhi, NY": a city match overruled by another country.
        part = next((p for p in re.split(r"[;|/\n]", text) if any(rx.search(p) for _, _, rx in _CITY)), text)
        if countries == {"India"} and not named_india and len(hits) == 1 and re.search(
                r"pakistan|japan|\bNY\b|california|\bCA\b|ontario", part, re.I):
            return Location(False)
        return Location(True, hits[0][2], hits[0][1])
    if named_india:
        return Location(True, "India", "")
    if _UAE_ANY.search(text):
        return Location(True, "UAE", "")
    if _REMOTE.search(text):
        if _ELSEWHERE.search(text) and not _REMOTE_OK.search(text):
            return Location(False)
        return Location(True, "Remote", "Remote")
    if region == "IN" and not _ELSEWHERE.search(text):
        return Location(True, "India", "")
    return Location(False)
