"""Unstop, via the public search API its listing page calls.

GET https://unstop.com/api/public/opportunity/search-result
    ?opportunity=hackathons&oppstatus=open&per_page=100&page=N
Returns a Laravel paginator: {"data": {"data": [...], "last_page": int, "total": int}}.
oppstatus=open means registrations are open. Times are ISO-8601 in IST.
The listing gives the event end (end_date) and registration window, but no
start date and no tagline. Prizes are structured, in INR.
"""

from __future__ import annotations

import logging

from dateutil.parser import isoparse

from models import Hackathon
from sources._http import Client

NAME = "unstop"
DISPLAY_NAME = "Unstop"
COLOR = 0xFF7A00

API = "https://unstop.com/api/public/opportunity/search-result"
PER_PAGE = 100
MAX_PAGES = 5

# Unstop's category tags that say nothing about the hackathon's theme.
_NOISE_THEMES = {"Others", "Quizzes & Treasure Hunt"}

log = logging.getLogger(__name__)


def fetch(client: Client | None = None) -> list[Hackathon]:
    client = client or Client()
    out: dict[str, Hackathon] = {}
    for page in range(1, MAX_PAGES + 1):
        params = {"opportunity": "hackathons", "oppstatus": "open", "per_page": PER_PAGE, "page": page}
        payload = client.json("GET", API, params=params)
        for h in parse(payload):
            out.setdefault(h.id, h)
        meta = payload.get("data") or {}
        if not meta.get("data") or page >= int(meta.get("last_page") or 1):
            break
    return list(out.values())


def parse(payload: dict) -> list[Hackathon]:
    out = []
    for raw in (payload.get("data") or {}).get("data") or []:
        if raw.get("visibility") not in (None, "public"):
            continue
        try:
            out.append(_parse_one(raw))
        except Exception:
            log.warning("unstop: skipping unparseable record id=%s", raw.get("id"), exc_info=True)
    return out


def _parse_one(raw: dict) -> Hackathon:
    regn = raw.get("regnRequirements") or {}
    mode = raw.get("region") if raw.get("region") in ("online", "offline", "hybrid") else None
    themes = [w["name"] for w in raw.get("workfunction") or []
              if w.get("name") and w["name"] not in _NOISE_THEMES]
    org = raw.get("organisation") or {}
    return Hackathon(
        # The numeric id is stable; the URL slug changes if the title is edited.
        id=f"{NAME}:{raw['id']}",
        title=raw["title"].strip(),
        url=raw.get("seo_url") or f"https://unstop.com/{raw['public_url']}",
        source=NAME,
        end=_dt(raw.get("end_date")),
        registration_deadline=_dt(regn.get("end_regn_dt")),
        mode=mode,
        location=None if mode == "online" else _location(raw.get("address_with_country_logo") or {}),
        prize=_prize(raw.get("prizes") or []),
        themes=list(dict.fromkeys(themes)) or None,
        team_size=_team(regn.get("min_team_size"), regn.get("max_team_size")),
        logo_url=raw.get("logoUrl2") or org.get("logoUrl") or None,
    )


def _dt(value: str | None):
    return isoparse(value) if value else None


def _location(addr: dict) -> str | None:
    country = addr.get("country")
    if isinstance(country, dict):
        country = country.get("name")
    parts = [p.strip() for p in (addr.get("city"), addr.get("state"), country) if p and p.strip()]
    return ", ".join(dict.fromkeys(parts)) or None


def _prize(prizes: list[dict]) -> str | None:
    cash = [p for p in prizes if p.get("cash")]
    if not cash:
        return None
    pool = next((p for p in cash if "pool" in (p.get("rank") or "").lower()), None)
    if pool:
        return f"{_money(pool['cash'], pool.get('currencyCode'))} prize pool"
    total = sum(p["cash"] for p in cash)
    return f"{_money(total, cash[0].get('currencyCode'))} in cash prizes"


def _money(amount: float, code: str | None) -> str:
    n = int(round(amount))
    if (code or "INR") == "INR":
        return f"₹{_indian_grouping(n)}"
    return f"{code} {n:,}"


def _indian_grouping(n: int) -> str:
    """1250000 -> '12,50,000'"""
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups + [tail])


def _team(lo: int | None, hi: int | None) -> str | None:
    if not hi:
        return None
    if hi == 1:
        return "Solo"
    if lo and lo != hi:
        return f"{lo}–{hi}"
    return f"{hi}" if lo == hi else f"Up to {hi}"
