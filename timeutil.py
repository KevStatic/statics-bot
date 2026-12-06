"""Time helpers. Everything user-facing is in IST."""

from __future__ import annotations

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from models import When

IST = ZoneInfo("Asia/Kolkata")


def now() -> datetime:
    return datetime.now(timezone.utc)


def ist_date(when: When) -> date:
    """The IST calendar day of a datetime, or a date as-is."""
    if isinstance(when, datetime):
        return when.astimezone(IST).date()
    return when


def has_passed(when: When, at: datetime) -> bool:
    """A datetime has passed once `at` is later; a bare date only after that
    whole day is over in IST (sources that give dates don't say when in the day)."""
    if isinstance(when, datetime):
        return when < at
    return when < at.astimezone(IST).date()


def to_json(when: When | None) -> str | None:
    return when.isoformat() if when is not None else None


def from_json(text: str | None) -> When | None:
    if not text:
        return None
    return date.fromisoformat(text) if len(text) == 10 else datetime.fromisoformat(text)
