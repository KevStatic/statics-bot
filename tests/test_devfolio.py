from datetime import datetime, timedelta, timezone

import pytest

from sources import devfolio

IST = timezone(timedelta(hours=5, minutes=30))


@pytest.fixture
def items(fixture):
    data = fixture("devfolio")
    out = devfolio.parse(data["application_open"]) + devfolio.parse(data["upcoming"])
    return {h.id: h for h in out}


def test_parses_both_types(items, fixture):
    data = fixture("devfolio")
    expected = sum(len(v["hits"]["hits"]) for v in data.values())
    assert len(items) == expected
    assert items["devfolio:hacktu-8"].title == "HackTU 8.0"  # from the "upcoming" search
    assert items["devfolio:hacktu-8"].location == "Patiala, Punjab, India"


def test_online_record(items):
    h = items["devfolio:promptwaves"]
    assert h.url == "https://promptwaves.devfolio.co/"
    assert h.tagline == "24 hours. one challenge!"
    assert h.mode == "online" and h.location is None
    assert h.start == datetime(2026, 12, 9, 18, 0, tzinfo=IST)
    assert h.registration_deadline == datetime(2026, 12, 8, 23, 59, tzinfo=IST)
    assert h.team_size == "1–5"
    assert h.prize is None  # "Cash Prize" with no amount
    assert h.logo_url.startswith("https://assets.devfolio.co/")


def test_offline_location_from_structured_fields(items):
    innerve = next(h for h in items.values() if h.title == "Innerve 11.0")
    assert innerve.mode == "offline"
    assert innerve.location == "Pune, Maharashtra, India"
    assert innerve.prize == "Winner - ₹1,25,000 · First Runner Up - ₹75,000 · Second Runner Up - ₹50,000"
    assert innerve.team_size == "2–4"


def test_prize_amount_from_description(items):
    goa = next(h for h in items.values() if h.title == "GOA BUILDATHON 27")
    assert goa.location == "Goa, India"
    assert goa.prize == "Overall Prize Pool: ₹10,00,000"


def test_missing_location_is_none(items):
    h = next(h for h in items.values() if h.title == "Hacksprint 3.0")
    assert h.mode == "offline" and h.location is None


def test_foreign_offline(items):
    h = next(h for h in items.values() if h.title.startswith("ETHChiangmai"))
    assert h.location == "Chang Wat Chiang Mai, Thailand"
    assert h.themes == ["HealthTech"]


@pytest.mark.parametrize("lo,hi,expected", [
    (1, 1, "Solo"), (2, 4, "2–4"), (4, 4, "4"), (None, 5, "Up to 5"), (1, None, None),
])
def test_team(lo, hi, expected):
    assert devfolio._team(lo, hi) == expected
