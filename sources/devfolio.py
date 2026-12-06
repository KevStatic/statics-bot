"""Devfolio, via the search API its hackathons page calls.

POST https://api.devfolio.co/api/search/hackathons
     {"type": "application_open" | "upcoming", "from": int, "size": int}
Returns an Elasticsearch-style {"hits": {"total": {"value": n}, "hits": [{"_source": {...}}]}}.
"application_open" = registrations open now; "upcoming" = registrations not open yet.
Times are ISO-8601 with offsets. Prizes have names/descriptions but no amount field.
"""

from __future__ import annotations

import logging
import re

from dateutil.parser import isoparse

from models import Hackathon
from sources._http import Client

NAME = "devfolio"
DISPLAY_NAME = "Devfolio"
COLOR = 0x3770FF

API = "https://api.devfolio.co/api/search/hackathons"
TYPES = ("application_open", "upcoming")
PAGE_SIZE = 50
MAX_PAGES = 5

log = logging.getLogger(__name__)

_AMOUNT = re.compile(r"(?:₹|Rs\.?\s?|INR\s?|\$|USD\s?|€)\s?\d[\d,]*(?:\.\d+)?")


def fetch(client: Client | None = None) -> list[Hackathon]:
    client = client or Client()
    out: dict[str, Hackathon] = {}
    for kind in TYPES:
        for page in range(MAX_PAGES):
            body = {"type": kind, "from": page * PAGE_SIZE, "size": PAGE_SIZE}
            payload = client.json("POST", API, json=body)
            for h in parse(payload):
                out.setdefault(h.id, h)
            hits = payload.get("hits") or {}
            total = (hits.get("total") or {}).get("value", 0)
            if not hits.get("hits") or (page + 1) * PAGE_SIZE >= total:
                break
    return list(out.values())


def parse(payload: dict) -> list[Hackathon]:
    out = []
    for hit in (payload.get("hits") or {}).get("hits") or []:
        raw = hit.get("_source") or {}
        if raw.get("private"):
            continue
        try:
            out.append(_parse_one(raw))
        except Exception:
            log.warning("devfolio: skipping unparseable record slug=%s", raw.get("slug"), exc_info=True)
    return out


def _parse_one(raw: dict) -> Hackathon:
    setting = raw.get("hackathon_setting") or {}
    slug = raw["slug"]
    subdomain = setting.get("subdomain") or slug
    is_online = bool(raw.get("is_online"))
    themes = [t["name"] if isinstance(t, dict) else str(t) for t in raw.get("themes") or []]
    return Hackathon(
        id=f"{NAME}:{slug}",
        title=raw["name"].strip(),
        url=f"https://{subdomain}.devfolio.co/",
        source=NAME,
        tagline=(raw.get("tagline") or "").strip() or None,
        start=_dt(raw.get("starts_at")),
        end=_dt(raw.get("ends_at")),
        registration_deadline=_dt(setting.get("reg_ends_at")),
        mode="online" if is_online else "offline",
        location=None if is_online else _location(raw),
        prize=_prize(raw.get("prizes") or []),
        themes=[t for t in themes if t] or None,
        team_size=_team(raw.get("team_min"), raw.get("team_size")),
        logo_url=setting.get("logo") or None,
    )


def _dt(value: str | None):
    return isoparse(value) if value else None


def _location(raw: dict) -> str | None:
    parts = [raw.get(k) for k in ("city", "state", "country")]
    parts = [p.strip() for p in parts if p and p.strip()]
    if parts:
        return ", ".join(dict.fromkeys(parts))  # drop repeats like "Goa, Goa"
    return (raw.get("location") or "").strip() or None


def _prize(prizes: list[dict]) -> str | None:
    """Summarise up to three non-sponsor prizes that state an amount."""
    lines = []
    for p in prizes:
        if p.get("is_sponsor_prize"):
            continue
        name = (p.get("name") or "").strip()
        if _AMOUNT.search(name):
            lines.append(name)
        elif m := _AMOUNT.search(p.get("desc") or ""):
            lines.append(f"{name}: {m.group(0).strip()}" if name else m.group(0).strip())
    if not lines:
        return None
    extra = f" (+{len(lines) - 3} more)" if len(lines) > 3 else ""
    return " · ".join(lines[:3]) + extra


def _team(lo: int | None, hi: int | None) -> str | None:
    if not hi:
        return None
    if hi == 1:
        return "Solo"
    if lo and lo != hi:
        return f"{lo}–{hi}"
    return f"{hi}" if lo == hi else f"Up to {hi}"
