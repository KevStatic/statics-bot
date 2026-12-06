from datetime import date

import pytest

from sources import devpost


@pytest.fixture
def items(fixture):
    return {h.id: h for h in devpost.parse(fixture("devpost"))}


def test_parses_all_except_invite_only(items, fixture):
    raw = fixture("devpost")["hackathons"]
    assert len(items) == sum(1 for r in raw if not r["invite_only"])
    assert "devpost:hackai-toronto" not in items


def test_online_record(items):
    h = items["devpost:codegeist2026"]
    assert h.title.startswith("Codegeist 2026")
    assert h.url == "https://codegeist2026.devpost.com/"
    assert h.source == "devpost"
    assert (h.start, h.end) == (date(2026, 10, 27), date(2026, 12, 22))
    assert h.mode == "online" and h.location is None
    assert h.prize == "$120,000"
    assert h.themes == ["Machine Learning/AI", "Enterprise", "Productivity"]
    assert h.logo_url.startswith("https://d112y698adiu2z.cloudfront.net/")
    assert h.tagline is None and h.registration_deadline is None and h.team_size is None


def test_hybrid_strips_online_suffix(items):
    h = items["devpost:developerweek-2027-hackathon"]
    assert h.mode == "hybrid"
    assert h.location == "Santa Clara Convention Center"


def test_offline_india_with_rupee_prize(items):
    h = items["devpost:interloop-ai-hackathon"]
    assert h.mode == "offline" and h.location == "Delhi NCR"
    assert h.prize == "₹ 100,000"
    assert (h.start, h.end) == (date(2027, 1, 1), date(2027, 1, 7))


def test_zero_prize_and_placeholder_logo_become_none(items):
    assert items["devpost:hackathon-girls-who-code"].prize is None
    assert items["devpost:inceptrix-hackathon"].prize is None
    assert any(h.logo_url is None for h in items.values())
    assert all(h.logo_url is None or "placeholder" not in h.logo_url for h in items.values())


@pytest.mark.parametrize("text,expected", [
    ("Oct 27 - Dec 22, 2026", (date(2026, 10, 27), date(2026, 12, 22))),
    ("Feb 02 - 04, 2027", (date(2027, 2, 2), date(2027, 2, 4))),
    ("Dec 01, 2026 - Jan 25, 2027", (date(2026, 12, 1), date(2027, 1, 25))),
    ("Dec 31, 2026", (date(2026, 12, 31), date(2026, 12, 31))),
    ("Dec 28 - Jan 03, 2027", (date(2026, 12, 28), date(2027, 1, 3))),
    ("sometime soon", (None, None)),
])
def test_parse_dates(text, expected):
    assert devpost.parse_dates(text) == expected
