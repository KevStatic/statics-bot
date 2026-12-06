"""Devpost, via the JSON API its hackathon listing page calls.

GET https://devpost.com/api/hackathons?status[]=upcoming&status[]=open&per_page=40&page=N
Returns {"hackathons": [...], "meta": {"total_count": int, "per_page": int}}.
per_page is capped at 40 server-side. Dates are display strings only
("Oct 27 - Dec 22, 2026"), so start/end are calendar dates, not datetimes.
The listing has no tagline, team size or registration deadline.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import date
from urllib.parse import urlparse

from models import Hackathon
from sources._http import Client

NAME = "devpost"
DISPLAY_NAME = "Devpost"
COLOR = 0x00A6C7

API = "https://devpost.com/api/hackathons"
PER_PAGE = 40
MAX_PAGES = 10

log = logging.getLogger(__name__)

_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], start=1)}
# "Oct 27 - Dec 22, 2026" | "Feb 02 - 04, 2027" | "Nov 11, 2026 - Jan 11, 2027"
_RANGE = re.compile(
    r"^(?P<m1>[A-Z][a-z]{2}) (?P<d1>\d{1,2})(?:, (?P<y1>\d{4}))?"
    r" - (?:(?P<m2>[A-Z][a-z]{2}) )?(?P<d2>\d{1,2}), (?P<y2>\d{4})$"
)
# "Dec 31, 2026"
_SINGLE = re.compile(r"^(?P<m>[A-Z][a-z]{2}) (?P<d>\d{1,2}), (?P<y>\d{4})$")
_HYBRID = re.compile(r"\s*(?:\+|and|&)\s*online\s*$", re.IGNORECASE)
_PLACEHOLDER = "/assets/defaults/"


def fetch(client: Client | None = None) -> list[Hackathon]:
    client = client or Client()
    out: list[Hackathon] = []
    for page in range(1, MAX_PAGES + 1):
        params = [("status[]", "upcoming"), ("status[]", "open"),
                  ("per_page", PER_PAGE), ("page", page)]
        payload = client.json("GET", API, params=params)
        batch = payload.get("hackathons") or []
        out.extend(parse(payload))
        total = (payload.get("meta") or {}).get("total_count", 0)
        if not batch or page * PER_PAGE >= total:
            break
    return _unique(out)


def parse(payload: dict) -> list[Hackathon]:
    out = []
    for raw in payload.get("hackathons") or []:
        if raw.get("invite_only"):
            continue  # can't join these
        try:
            out.append(_parse_one(raw))
        except Exception:  # one odd record shouldn't sink the source
            log.warning("devpost: skipping unparseable record id=%s", raw.get("id"), exc_info=True)
    return out


def _parse_one(raw: dict) -> Hackathon:
    url = raw["url"]
    start, end = parse_dates(raw.get("submission_period_dates") or "")
    mode, location = _mode_location(raw.get("displayed_location") or {})
    themes = [t["name"] for t in raw.get("themes") or [] if t.get("name")]
    return Hackathon(
        id=f"{NAME}:{_slug(url, raw['id'])}",
        title=html.unescape(raw["title"]).strip(),
        url=url,
        source=NAME,
        start=start,
        end=end,
        mode=mode,
        location=location,
        prize=_prize(raw.get("prize_amount")),
        themes=themes or None,
        logo_url=_logo(raw.get("thumbnail_url")),
    )


def parse_dates(text: str) -> tuple[date | None, date | None]:
    text = text.strip()
    if m := _SINGLE.match(text):
        d = date(int(m["y"]), _MONTHS[m["m"]], int(m["d"]))
        return d, d
    if m := _RANGE.match(text):
        y2 = int(m["y2"])
        end = date(y2, _MONTHS[m["m2"] or m["m1"]], int(m["d2"]))
        start = date(int(m["y1"] or y2), _MONTHS[m["m1"]], int(m["d1"]))
        if start > end and not m["y1"]:  # "Dec 28 - Jan 03, 2027" style, if it ever appears
            start = start.replace(year=y2 - 1)
        return start, end
    if text:
        log.warning("devpost: unrecognised date string %r", text)
    return None, None


def _slug(url: str, fallback: int) -> str:
    host = urlparse(url).hostname or ""
    if host.endswith(".devpost.com"):
        return host.removesuffix(".devpost.com")
    return str(fallback)


def _mode_location(loc: dict) -> tuple[str, str | None]:
    text = (loc.get("location") or "").strip()
    if loc.get("icon") == "globe" or text.lower() == "online":
        return "online", None
    if _HYBRID.search(text):
        return "hybrid", _HYBRID.sub("", text).strip() or None
    return "offline", text or None


def _prize(raw: str | None) -> str | None:
    if not raw:
        return None
    text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", raw))).strip()
    digits = re.sub(r"\D", "", text)
    if not digits or int(digits) == 0:
        return None
    return text


def _logo(url: str | None) -> str | None:
    if not url or _PLACEHOLDER in url:
        return None
    return "https:" + url if url.startswith("//") else url


def _unique(items: list[Hackathon]) -> list[Hackathon]:
    seen: dict[str, Hackathon] = {}
    for h in items:
        seen.setdefault(h.id, h)
    return list(seen.values())
