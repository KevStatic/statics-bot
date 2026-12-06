"""Remember what's been posted (seen.json) and spot the same hackathon listed
on two platforms. Rules live in config.toml [dedupe]."""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from models import Hackathon, When
from timeutil import from_json, ist_date, to_json

# Words that don't help tell hackathons apart.
# "hack" goes too: otherwise "HACK 6.0" and "Hack 2027" both reduce to "hack".
_STOPWORDS = {"hackathon", "hackathons", "hack", "hacks", "the", "a", "an", "and", "of",
              "edition", "online", "offline", "international", "national", "level", "global"}
_YEAR = re.compile(r"^20\d\d$")
# Where a subtitle usually starts: "Name 2027 | International 36-hour ..."
_SUBTITLE = re.compile(r"\s(?:\||–|—|-|:)\s|:\s")
_MIN_KEY = 4


@dataclass
class DedupeRules:
    title_similarity: float = 0.88
    date_tolerance_days: int = 1
    prune_after_days: int = 90

    @classmethod
    def from_config(cls, cfg: dict) -> "DedupeRules":
        unknown = set(cfg) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError(f"unknown [dedupe] keys in config: {sorted(unknown)}")
        return cls(**cfg)


# ---------------------------------------------------------------- fingerprints

@dataclass(frozen=True)
class Fingerprint:
    source: str
    keys: tuple[str, ...]  # normalised full title, and the part before any subtitle
    numbers: frozenset[str]  # edition numbers like "8", "0" from "8.0" (years excluded)
    lo: date | None  # earliest the event could run (None = unknown start)
    hi: date | None  # latest (None = unknown end)

    @classmethod
    def of(cls, source: str, title: str, start: When | None, end: When | None) -> "Fingerprint":
        head = _SUBTITLE.split(title, maxsplit=1)[0]
        full_key, numbers = _normalise(title)
        head_key, head_numbers = _normalise(head)
        keys = tuple(dict.fromkeys(k for k in (full_key, head_key) if len(k) >= _MIN_KEY))
        return cls(source=source, keys=keys, numbers=head_numbers or numbers,
                   lo=ist_date(start) if start else None, hi=ist_date(end) if end else None)


def _normalise(title: str) -> tuple[str, frozenset[str]]:
    text = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    tokens = re.findall(r"[a-z0-9]+", text.replace("&", " and "))
    words, numbers = [], set()
    for t in tokens:
        if _YEAR.match(t) or t in _STOPWORDS:
            continue
        if t.isdigit():
            numbers.add(t.lstrip("0") or "0")
        else:
            words.append(t)
    return "".join(words), frozenset(numbers)


def same_event(a: Fingerprint, b: Fingerprint, rules: DedupeRules) -> bool:
    if a.source == b.source:
        return False  # one platform's separate listings are separate events
    if not a.keys or not b.keys:
        return False
    if a.numbers and b.numbers and a.numbers != b.numbers:
        return False  # "HackX 7.0" vs "HackX 8.0"
    if not _dates_overlap(a, b, timedelta(days=rules.date_tolerance_days)):
        return False
    return any(
        SequenceMatcher(None, ka, kb).ratio() >= rules.title_similarity
        for ka in a.keys for kb in b.keys
    )


def _dates_overlap(a: Fingerprint, b: Fingerprint, tol: timedelta) -> bool:
    if (a.lo is None and a.hi is None) or (b.lo is None and b.hi is None):
        return False  # no dates to compare: don't guess
    a_lo, a_hi = a.lo or date.min, a.hi or date.max
    b_lo, b_hi = b.lo or date.min, b.hi or date.max
    return _sub(a_lo, tol) <= _add(b_hi, tol) and _sub(b_lo, tol) <= _add(a_hi, tol)


def _add(d: date, tol: timedelta) -> date:
    return d if d == date.max else d + tol


def _sub(d: date, tol: timedelta) -> date:
    return d if d == date.min else d - tol


def fingerprint(h: Hackathon) -> Fingerprint:
    return Fingerprint.of(h.source, h.title, h.start, h.end)


# ---------------------------------------------------------------- seen store

class SeenStore:
    """seen.json: {"<source>:<slug>": {"title", "source", "url", "start", "end",
    "first_seen", ["duplicate_of"]}}. Sorted and indented so diffs stay readable."""

    def __init__(self, path: Path, entries: dict[str, dict] | None = None) -> None:
        self.path = path
        self.entries: dict[str, dict] = entries or {}
        self._fps: dict[str, Fingerprint] = {}

    @classmethod
    def load(cls, path: Path) -> "SeenStore":
        if not path.exists() or not path.read_text().strip():
            return cls(path)
        return cls(path, json.loads(path.read_text(encoding="utf-8")))

    def save(self) -> None:
        text = json.dumps(self.entries, indent=2, sort_keys=True, ensure_ascii=False)
        self.path.write_text(text + "\n", encoding="utf-8")

    def __contains__(self, hid: str) -> bool:
        return hid in self.entries

    def __len__(self) -> int:
        return len(self.entries)

    def record(self, h: Hackathon, at: datetime, duplicate_of: str | None = None) -> None:
        entry = {"title": h.title, "source": h.source, "url": h.url,
                 "start": to_json(h.start), "end": to_json(h.end),
                 "first_seen": at.replace(microsecond=0).isoformat()}
        if duplicate_of:
            entry["duplicate_of"] = duplicate_of
        self.entries[h.id] = entry
        self._fps.pop(h.id, None)

    def match(self, fp: Fingerprint, rules: DedupeRules) -> str | None:
        """The id of a seen entry that looks like the same event, if any."""
        for hid, entry in self.entries.items():
            other = self._fps.get(hid)
            if other is None:
                other = Fingerprint.of(entry.get("source", ""), entry["title"],
                                       from_json(entry.get("start")), from_json(entry.get("end")))
                self._fps[hid] = other
            if same_event(fp, other, rules):
                return entry.get("duplicate_of") or hid
        return None

    def prune(self, at: datetime, days: int) -> int:
        cutoff = ist_date(at) - timedelta(days=days)
        stale = []
        for hid, entry in self.entries.items():
            ref = from_json(entry.get("end")) or from_json(entry.get("first_seen"))
            if ref is not None and ist_date(ref) < cutoff:
                stale.append(hid)
        for hid in stale:
            del self.entries[hid]
            self._fps.pop(hid, None)
        return len(stale)


# ---------------------------------------------------------------- grouping

@dataclass
class Group:
    """One real-world hackathon: the listing to post, plus copies on other platforms."""
    primary: Hackathon
    duplicates: list[Hackathon] = field(default_factory=list)

    @property
    def members(self) -> list[Hackathon]:
        return [self.primary, *self.duplicates]


@dataclass
class DedupeResult:
    new: list[Group]  # not seen before: candidates to post
    known_elsewhere: list[tuple[Hackathon, str]]  # new id, but matches a seen entry (id)


def find_new(hackathons: list[Hackathon], store: SeenStore, rules: DedupeRules) -> DedupeResult:
    groups: list[tuple[Group, list[Fingerprint]]] = []
    known: list[tuple[Hackathon, str]] = []
    for h in hackathons:
        if h.id in store:
            continue
        fp = fingerprint(h)
        if (match := store.match(fp, rules)) is not None:
            known.append((h, match))
            continue
        for group, fps in groups:
            if any(same_event(fp, other, rules) for other in fps):
                group.duplicates.append(h)
                fps.append(fp)
                break
        else:
            groups.append((Group(h), [fp]))

    result = []
    for group, _ in groups:
        members = group.members
        best = max(members, key=_completeness)  # post the most informative listing
        result.append(Group(best, [m for m in members if m is not best]))
    return DedupeResult(new=result, known_elsewhere=known)


def _completeness(h: Hackathon) -> int:
    fields = (h.tagline, h.start, h.end, h.registration_deadline, h.location,
              h.prize, h.themes, h.team_size, h.logo_url)
    return sum(f is not None for f in fields)
