"""Shared data model for every source."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

# A point in time. Sources that publish exact times give a timezone-aware
# datetime; sources that only publish calendar days (Devpost) give a date.
# Note that datetime is a subclass of date, so check for datetime first.
When = date | datetime

MODES = ("online", "offline", "hybrid")


@dataclass(slots=True)
class Hackathon:
    id: str  # "<source>:<slug>", stable across runs
    title: str
    url: str
    source: str  # module NAME of the source, e.g. "devpost"
    tagline: str | None = None
    start: When | None = None
    end: When | None = None
    registration_deadline: When | None = None
    mode: str | None = None  # one of MODES
    location: str | None = None
    prize: str | None = None
    themes: list[str] | None = None
    team_size: str | None = None
    logo_url: str | None = None

    def __post_init__(self) -> None:
        if self.mode is not None and self.mode not in MODES:
            raise ValueError(f"unknown mode {self.mode!r} for {self.id}")
