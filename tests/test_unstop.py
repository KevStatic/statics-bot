from datetime import datetime, timedelta, timezone

import pytest

from sources import unstop

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def items(fixture):
    return {h.id: h for h in unstop.parse(fixture("unstop"))}


def by_title(items, prefix):
    return next(h for h in items.values() if h.title.startswith(prefix))


def test_parses_all(items, fixture):
    assert len(items) == len(fixture("unstop")["data"]["data"])
    assert all(h.id.startswith("unstop:") and h.id.split(":")[1].isdigit() for h in items.values())


def test_online_record(items):
    h = by_title(items, "PROJECT ZERO 2027")
    assert h.id == "unstop:1846518"
    assert h.url.startswith("https://unstop.com/hackathons/project-zero-2027")
    assert h.mode == "online" and h.location is None
    assert h.start is None  # Unstop listings don't carry a start date
    assert h.end == datetime(2027, 1, 10, 0, 0, tzinfo=IST)
    assert h.registration_deadline == datetime(2027, 1, 10, 0, 0, tzinfo=IST)
    assert h.team_size == "1–4"
    assert h.prize is None
    assert h.logo_url.startswith("https://")


def test_hybrid_with_cash_total(items):
    h = by_title(items, "WEBATHON 3.0")
    assert h.mode == "hybrid"
    assert h.location == "Mumbai, Maharashtra, India"
    assert h.prize == "₹50,000 in cash prizes"
    assert h.team_size == "4"
    assert h.registration_deadline == datetime(2026, 12, 18, 23, 59, tzinfo=IST)


def test_prize_pool_entry_wins_over_sum(items):
    assert by_title(items, "VYTRON'26").prize == "₹1,00,000 prize pool"


def test_kind_only_prizes_are_none(items):
    assert by_title(items, "CodeOfDuty").prize is None


def test_offline_solo(items):
    h = by_title(items, "Build & Hired Sprint")
    assert h.mode == "offline"
    assert h.location == "Bangalore, Karnataka, India"
    assert h.team_size == "Solo"


def test_noise_themes_dropped(items):
    for h in items.values():
        assert not set(h.themes or []) & {"Others", "Quizzes & Treasure Hunt"}


@pytest.mark.parametrize("n,expected", [
    (0, "0"), (999, "999"), (1000, "1,000"), (50000, "50,000"),
    (125000, "1,25,000"), (1000000, "10,00,000"), (12345678, "1,23,45,678"),
])
def test_indian_grouping(n, expected):
    assert unstop._indian_grouping(n) == expected
