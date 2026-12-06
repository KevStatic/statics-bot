import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

import filters
from filters import FilterRules
from models import Hackathon
from timeutil import IST

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)  # 17:30 IST


def hk(**kw):
    base = dict(id="x:1", title="T", url="https://e.com", source="x", mode="online")
    return Hackathon(**{**base, **kw})


@pytest.fixture
def rules():
    cfg = tomllib.loads((Path(__file__).parent.parent / "config.toml").read_text())
    return FilterRules.from_config(cfg["filters"])


def test_online_anywhere_is_kept(rules):
    assert filters.keep(hk(mode="online", location="Toronto, Canada"), rules, NOW)


@pytest.mark.parametrize("location", [
    "Pune, Maharashtra, India", "Delhi NCR", "Bangalore, Karnataka, India", "Goa, India",
    "IIT Bombay, Mumbai",
])
def test_offline_in_india_is_kept(rules, location):
    assert filters.keep(hk(mode="offline", location=location), rules, NOW)


@pytest.mark.parametrize("location", [
    "Amy Gutman Hall", "Indianapolis, IN, USA", "Indiana University", "Chang Wat Chiang Mai, Thailand",
    "Santa Clara Convention Center",
])
def test_offline_elsewhere_is_dropped(rules, location):
    assert filters.reason_dropped(hk(mode="offline", location=location), rules, NOW) == "location"


def test_hybrid_follows_location_rule_by_default(rules):
    assert not filters.keep(hk(mode="hybrid", location="Santa Clara Convention Center"), rules, NOW)
    assert filters.keep(hk(mode="hybrid", location="Mumbai, Maharashtra, India"), rules, NOW)
    rules.always_keep_modes.append("hybrid")
    assert filters.keep(hk(mode="hybrid", location="Santa Clara Convention Center"), rules, NOW)


def test_unknown_location_follows_config(rules):
    h = hk(mode="offline", location=None)
    assert filters.keep(h, rules, NOW)
    rules.keep_unknown_location = False
    assert filters.reason_dropped(h, rules, NOW) == "no location"


def test_ended_datetime_is_dropped(rules):
    assert filters.reason_dropped(hk(end=datetime(2026, 12, 7, 11, 0, tzinfo=timezone.utc)), rules, NOW) == "ended"
    assert filters.keep(hk(end=datetime(2026, 12, 7, 13, 0, tzinfo=timezone.utc)), rules, NOW)


def test_date_only_end_counts_whole_ist_day(rules):
    assert filters.keep(hk(end=date(2026, 12, 7)), rules, NOW)  # still Dec 7 in IST
    assert filters.reason_dropped(hk(end=date(2026, 12, 6)), rules, NOW) == "ended"
    late = datetime(2026, 12, 7, 19, 0, tzinfo=timezone.utc)  # already Dec 8 00:30 IST
    assert filters.reason_dropped(hk(end=date(2026, 12, 7)), rules, late) == "ended"


def test_registration_closed_is_dropped(rules):
    closed = hk(registration_deadline=datetime(2026, 12, 7, 17, 0, tzinfo=IST),
                end=datetime(2026, 12, 20, tzinfo=IST))
    assert filters.reason_dropped(closed, rules, NOW) == "registration closed"
    rules.drop_registration_closed = False
    assert filters.keep(closed, rules, NOW)


def test_missing_dates_are_kept(rules):
    assert filters.keep(hk(end=None, registration_deadline=None), rules, NOW)


def test_unknown_config_key_is_rejected():
    with pytest.raises(ValueError, match="typo_key"):
        FilterRules.from_config({"typo_key": True})
