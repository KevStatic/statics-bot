"""Build Discord embeds for hackathons and post them through a webhook.

Named discord_poster rather than discord.py so it can't shadow the discord.py
package (import name "discord")."""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime
from urllib.parse import urlparse

import requests

from models import Hackathon, When
from timeutil import IST, ist_date

log = logging.getLogger(__name__)

# Discord limits: https://discord.com/developers/docs/resources/message#embed-object-embed-limits
MAX_EMBEDS_PER_MESSAGE = 10
MAX_CHARS_PER_MESSAGE = 6000
MAX_TITLE, MAX_DESCRIPTION, MAX_FIELD_VALUE, MAX_FOOTER = 256, 4096, 1024, 2048
TAGLINE_CHARS = 350  # keep embeds compact; Discord would allow 4096

_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
_WEBHOOK_RE = re.compile(r"https?://(?:[\w-]+\.)?discord(?:app)?\.com/api/(?:v\d+/)?webhooks/\S+", re.IGNORECASE)


def redact(text: str) -> str:
    """Hide any Discord webhook URL in text."""
    return _WEBHOOK_RE.sub("[webhook URL redacted]", text)


# ---------------------------------------------------------------- formatting

def _fmt_day(d: date, year: bool = True) -> str:
    return f"{d.day} {_MONTHS[d.month - 1]}" + (f" {d.year}" if year else "")


def _fmt_time(dt: datetime) -> str:
    dt = dt.astimezone(IST)
    hour = dt.hour % 12 or 12
    return f"{hour}:{dt.minute:02d} {'AM' if dt.hour < 12 else 'PM'}"


def fmt_when(w: When, year: bool = True) -> str:
    if isinstance(w, datetime):
        return f"{_fmt_day(ist_date(w), year)}, {_fmt_time(w)}"
    return _fmt_day(w, year)


def fmt_range(start: When | None, end: When | None) -> str | None:
    if start is None and end is None:
        return None
    timed = isinstance(start, datetime) or isinstance(end, datetime)
    suffix = " IST" if timed else ""
    if start is None:
        return f"Ends {fmt_when(end)}{suffix}"
    if end is None:
        return f"Starts {fmt_when(start)}{suffix}"
    s, e = ist_date(start), ist_date(end)
    if not timed:
        if s == e:
            return _fmt_day(s)
        if (s.year, s.month) == (e.year, e.month):
            return f"{s.day} – {_fmt_day(e)}"
        return f"{_fmt_day(s, year=s.year != e.year)} – {_fmt_day(e)}"
    if s == e and isinstance(start, datetime) and isinstance(end, datetime):
        return f"{_fmt_day(s)}, {_fmt_time(start)} – {_fmt_time(end)} IST"
    return f"{fmt_when(start, year=s.year != e.year)} – {fmt_when(end)}{suffix}"


def fmt_deadline(w: When, at: datetime) -> str:
    text = fmt_when(w) + (" IST" if isinstance(w, datetime) else "")
    days = (ist_date(w) - ist_date(at)).days
    if days == 0:
        rel = "today"
    elif days == 1:
        rel = "tomorrow"
    elif days > 1:
        rel = f"in {days} days"
    else:
        return text
    return f"{text} ({rel})"


def fmt_mode(h: Hackathon) -> str | None:
    mode = h.mode.capitalize() if h.mode else None
    if h.mode == "online" or not h.location:
        return mode
    return f"{mode} · {h.location}" if mode else h.location


def fmt_team(team: str | None) -> str | None:
    if not team:
        return None
    return team if team == "Solo" else f"{team} members"


def _valid_url(url: str | None) -> bool:
    if not url:
        return False
    p = urlparse(url)
    return p.scheme in ("http", "https") and bool(p.netloc)


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------- embeds

def build_embed(h: Hackathon, source_name: str, color: int, at: datetime) -> dict:
    embed: dict = {"title": _clip(h.title, MAX_TITLE), "color": color,
                   "footer": {"text": _clip(source_name, MAX_FOOTER)}}
    if _valid_url(h.url):
        embed["url"] = h.url
    if h.tagline:
        embed["description"] = _clip(h.tagline, min(TAGLINE_CHARS, MAX_DESCRIPTION))
    if _valid_url(h.logo_url):
        embed["thumbnail"] = {"url": h.logo_url}

    themes = ", ".join(h.themes[:8]) if h.themes else None
    fields = [
        ("📅 Dates", fmt_range(h.start, h.end)),
        ("⏰ Registration closes", fmt_deadline(h.registration_deadline, at) if h.registration_deadline else None),
        ("📍 Mode / city", fmt_mode(h)),
        ("💰 Prizes", h.prize),
        ("🏷️ Themes", themes),
        ("👥 Team size", fmt_team(h.team_size)),
    ]
    embed["fields"] = [
        {"name": name, "value": _clip(value, MAX_FIELD_VALUE), "inline": len(value) <= 40}
        for name, value in fields if value
    ]
    return embed


def embed_chars(embed: dict) -> int:
    """Characters that count toward Discord's 6000-per-message total."""
    n = len(embed.get("title", "")) + len(embed.get("description", ""))
    n += len(embed.get("footer", {}).get("text", ""))
    n += sum(len(f["name"]) + len(f["value"]) for f in embed.get("fields", []))
    return n


def batches(embeds: list[dict]) -> list[list[dict]]:
    """Split embeds into messages of at most 10 embeds and 6000 characters."""
    out: list[list[dict]] = []
    current: list[dict] = []
    chars = 0
    for e in embeds:
        size = embed_chars(e)
        if current and (len(current) == MAX_EMBEDS_PER_MESSAGE or chars + size > MAX_CHARS_PER_MESSAGE):
            out.append(current)
            current, chars = [], 0
        current.append(e)
        chars += size
    if current:
        out.append(current)
    return out


def render_preview(embed: dict) -> str:
    """A plain-text rendering of an embed, for --dry-run."""
    lines = [f"┏━━ {embed['footer']['text']}  (colour #{embed['color']:06X})"]
    lines.append(f"┃ {embed['title']}")
    if "url" in embed:
        lines.append(f"┃ {embed['url']}")
    if "description" in embed:
        lines.append(f"┃ “{embed['description']}”")
    for f in embed.get("fields", []):
        lines.append(f"┃ {f['name']}: {f['value']}")
    if "thumbnail" in embed:
        lines.append(f"┃ [thumbnail] {embed['thumbnail']['url']}")
    lines.append("┗" + "━" * 40)
    return "\n".join(lines)


# ---------------------------------------------------------------- webhook

class WebhookError(Exception):
    pass


class Webhook:
    """Posts messages to one Discord webhook. Never puts the URL in errors or logs."""

    def __init__(self, url: str, session: requests.Session | None = None,
                 max_attempts: int = 5, timeout: float = 20.0, sleep=time.sleep) -> None:
        if not _WEBHOOK_RE.fullmatch(url.strip()):
            raise WebhookError("DISCORD_RADAR_WEBHOOK doesn't look like a Discord webhook URL")
        self._url = url.strip()
        self._session = session or requests.Session()
        self._max_attempts = max_attempts
        self._timeout = timeout
        self._sleep = sleep

    def send(self, embeds: list[dict]) -> None:
        payload = {"embeds": embeds, "allowed_mentions": {"parse": []}}
        for attempt in range(1, self._max_attempts + 1):
            try:
                resp = self._session.post(self._url, params={"wait": "true"},
                                          json=payload, timeout=self._timeout)
            except requests.RequestException as e:
                # requests puts the full URL (token included) in its messages: don't chain them.
                err = WebhookError(f"network error posting to Discord ({type(e).__name__})")
                if attempt == self._max_attempts:
                    raise err from None
                log.warning("%s; retrying (attempt %d/%d)", err, attempt, self._max_attempts)
                self._sleep(2 ** attempt)
                continue

            if resp.status_code == 429:
                wait = _retry_after(resp)
                log.warning("Discord rate limit hit; waiting %.1fs (attempt %d/%d)", wait, attempt, self._max_attempts)
                self._sleep(wait)
                continue
            if resp.status_code >= 500:
                log.warning("Discord returned %d; retrying (attempt %d/%d)", resp.status_code, attempt, self._max_attempts)
                self._sleep(2 ** attempt)
                continue
            if resp.status_code >= 400:
                raise WebhookError(f"Discord rejected the message: HTTP {resp.status_code}: {redact(resp.text[:500])}")

            # Success. If the bucket is now empty, wait for it to refill before the next send.
            if resp.headers.get("X-RateLimit-Remaining") == "0":
                self._sleep(float(resp.headers.get("X-RateLimit-Reset-After", "1")))
            return
        raise WebhookError(f"gave up after {self._max_attempts} attempts")


def _retry_after(resp: requests.Response) -> float:
    try:
        return float(resp.json()["retry_after"]) + 0.25
    except (ValueError, KeyError, TypeError):
        pass
    try:
        return float(resp.headers.get("Retry-After", "1")) + 0.25
    except ValueError:
        return 1.25
