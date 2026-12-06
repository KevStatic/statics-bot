"""Which hackathons are worth posting. Rules live in config.toml [filters]."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from models import Hackathon
from timeutil import has_passed


@dataclass
class FilterRules:
    always_keep_modes: list[str] = field(default_factory=lambda: ["online"])
    location_keywords: list[str] = field(default_factory=lambda: ["India"])
    keep_unknown_location: bool = True
    drop_ended: bool = True
    drop_registration_closed: bool = True

    @classmethod
    def from_config(cls, cfg: dict) -> "FilterRules":
        known = cls.__dataclass_fields__
        unknown = set(cfg) - set(known)
        if unknown:
            raise ValueError(f"unknown [filters] keys in config: {sorted(unknown)}")
        return cls(**cfg)

    def __post_init__(self) -> None:
        words = sorted({k.strip() for k in self.location_keywords if k.strip()}, key=len, reverse=True)
        self._location_re = (
            re.compile(r"\b(?:" + "|".join(re.escape(w) for w in words) + r")\b", re.IGNORECASE)
            if words else None
        )

    def location_matches(self, location: str) -> bool:
        return bool(self._location_re and self._location_re.search(location))


def keep(h: Hackathon, rules: FilterRules, at: datetime) -> bool:
    return reason_dropped(h, rules, at) is None


def reason_dropped(h: Hackathon, rules: FilterRules, at: datetime) -> str | None:
    """None if the hackathon passes, else a short reason (handy for --dry-run logs)."""
    if rules.drop_ended and h.end is not None and has_passed(h.end, at):
        return "ended"
    if (rules.drop_registration_closed and h.registration_deadline is not None
            and has_passed(h.registration_deadline, at)):
        return "registration closed"
    if h.mode in rules.always_keep_modes:
        return None
    if not h.location:
        return None if rules.keep_unknown_location else "no location"
    if rules.location_matches(h.location):
        return None
    return "location"


def apply(hackathons: list[Hackathon], rules: FilterRules, at: datetime) -> list[Hackathon]:
    return [h for h in hackathons if keep(h, rules, at)]
