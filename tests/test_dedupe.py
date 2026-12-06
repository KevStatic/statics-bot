import json
from datetime import date, datetime, timezone

import pytest

import dedupe
from dedupe import DedupeRules, SeenStore
from models import Hackathon
from sources import devpost, unstop
from timeutil import IST

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
RULES = DedupeRules()


def hk(id, title, start=None, end=None, **kw):
    return Hackathon(id=id, title=title, url=f"https://e.com/{id}", source=id.split(":")[0],
                     start=start, end=end, mode="online", **kw)


@pytest.fixture
def store(tmp_path):
    return SeenStore(tmp_path / "seen.json")


def test_seen_ids_are_skipped(store):
    a = hk("devpost:a", "Alpha Hack", date(2026, 12, 10), date(2026, 12, 12))
    store.record(a, NOW)
    result = dedupe.find_new([a], store, RULES)
    assert result.new == [] and result.known_elsewhere == []


def test_cross_platform_duplicate_in_live_fixtures(fixture, store):
    """The same Interloop AI Hackathon is listed on both Devpost and Unstop."""
    dp = next(h for h in devpost.parse(fixture("devpost")) if "interloop" in h.id)
    us = hk("unstop:1", "Interloop AI Hackathon ", end=datetime(2027, 1, 31, 17, 43, tzinfo=IST),
            registration_deadline=datetime(2026, 12, 31, tzinfo=IST), team_size="2–4")
    result = dedupe.find_new([dp, us], store, RULES)
    assert len(result.new) == 1
    group = result.new[0]
    assert {h.id for h in group.members} == {dp.id, us.id}


def test_most_complete_listing_becomes_primary(store):
    thin = hk("devpost:x", "HackTU 8.0", date(2027, 2, 6), date(2027, 2, 7))
    rich = hk("devfolio:hacktu-8", "HackTU 8.0", datetime(2027, 2, 6, 9, tzinfo=IST),
              datetime(2027, 2, 7, 10, tzinfo=IST), tagline="North India's Biggest Hackathon",
              team_size="4–5", registration_deadline=datetime(2027, 1, 18, tzinfo=IST))
    [group] = dedupe.find_new([thin, rich], store, RULES).new
    assert group.primary is rich and group.duplicates == [thin]


def test_title_with_subtitle_matches_short_title(store):
    a = hk("unstop:2", "PROJECT ZERO 2027 | International 36-Hour Online Hackathon – From Zero to Startup",
           end=datetime(2027, 1, 10, tzinfo=IST))
    b = hk("devfolio:pz", "Project Zero", datetime(2027, 1, 8, tzinfo=IST), datetime(2027, 1, 9, tzinfo=IST))
    assert len(dedupe.find_new([a, b], store, RULES).new) == 1


def test_different_editions_do_not_match(store):
    a = hk("devfolio:a", "HackX 7.0", date(2027, 1, 10), date(2027, 1, 11))
    b = hk("unstop:3", "HackX 8.0", end=datetime(2027, 1, 11, tzinfo=IST))
    assert len(dedupe.find_new([a, b], store, RULES).new) == 2


def test_same_name_different_dates_do_not_match(store):
    """Hack Nexus (Nagpur, Jan 30) and HackNexus'27 (Coimbatore, ends Jan 27) are different events."""
    a = hk("devfolio:hn", "Hack Nexus 2027", datetime(2027, 1, 30, 10, tzinfo=IST), datetime(2027, 1, 31, 17, tzinfo=IST))
    b = hk("unstop:4", "HackNexus’27", end=datetime(2027, 1, 27, tzinfo=IST))
    assert len(dedupe.find_new([a, b], store, RULES).new) == 2


def test_unrelated_titles_do_not_match(store):
    a = hk("devpost:q", "QNX Global Hackathon", date(2026, 11, 2), date(2026, 12, 15))
    b = hk("devpost:r", "Relate by Neo4j Hackathon", date(2026, 11, 11), date(2026, 12, 11))
    assert len(dedupe.find_new([a, b], store, RULES).new) == 2


def test_no_dates_never_fuzzy_matches(store):
    a = hk("devpost:a", "Same Name")
    b = hk("unstop:5", "Same Name")
    assert len(dedupe.find_new([a, b], store, RULES).new) == 2


def test_match_against_previously_seen_entry(store, tmp_path):
    posted = hk("devpost:interloop", "Interloop AI Hackathon", date(2027, 1, 1), date(2027, 1, 7))
    store.record(posted, NOW)
    store.save()
    reloaded = SeenStore.load(tmp_path / "seen.json")  # fingerprint rebuilt from JSON
    later = hk("unstop:6", "Interloop AI Hackathon", end=datetime(2027, 1, 31, tzinfo=IST))
    result = dedupe.find_new([later], reloaded, RULES)
    assert result.new == []
    assert result.known_elsewhere == [(later, "devpost:interloop")]


def test_record_save_load_roundtrip(store, tmp_path):
    h = hk("devfolio:z", "Zed", datetime(2027, 1, 1, 9, tzinfo=IST), datetime(2027, 1, 2, 9, tzinfo=IST))
    store.record(h, NOW)
    store.record(hk("unstop:z", "Zed", end=date(2027, 1, 2)), NOW, duplicate_of="devfolio:z")
    store.save()
    data = json.loads((tmp_path / "seen.json").read_text())
    assert data["devfolio:z"]["start"] == "2027-01-01T09:00:00+05:30"
    assert data["unstop:z"]["duplicate_of"] == "devfolio:z"
    assert "unstop:z" in SeenStore.load(tmp_path / "seen.json")


def test_load_missing_file_is_empty(tmp_path):
    assert len(SeenStore.load(tmp_path / "nope.json")) == 0


def test_prune_drops_entries_90_days_past_end(store):
    store.record(hk("devpost:old", "Old", date(2026, 8, 1), date(2026, 9, 7)), NOW)  # 91 days ago
    store.record(hk("devpost:edge", "Edge", date(2026, 8, 1), date(2026, 9, 8)), NOW)  # 90 days ago
    store.record(hk("devpost:new", "New", date(2026, 12, 1), date(2026, 12, 20)), NOW)
    store.record(hk("devpost:nodate", "No date"), NOW)  # falls back to first_seen
    assert store.prune(NOW, 90) == 1
    assert set(store.entries) == {"devpost:edge", "devpost:new", "devpost:nodate"}


def test_generic_titles_do_not_match(store):
    """Seen live: HACK 6.0 (NIT Hamirpur) vs Hack 2027 (Chennai)."""
    a = hk("devfolio:hack-1736", "HACK 6.0", datetime(2027, 1, 22, 10, tzinfo=IST), datetime(2027, 1, 24, 12, tzinfo=IST))
    b = hk("unstop:7", "Hack 2027", end=datetime(2027, 1, 20, 20, tzinfo=IST))
    assert len(dedupe.find_new([a, b], store, RULES).new) == 2


def test_same_source_listings_never_merge(store):
    """Seen live: regional editions listed separately on Unstop."""
    a = hk("unstop:8", "Craft N Code (Andhra Pradesh)", end=datetime(2027, 2, 6, tzinfo=IST))
    b = hk("unstop:9", "Craft N Code (Madhya Pradesh)", end=datetime(2027, 2, 6, tzinfo=IST))
    assert len(dedupe.find_new([a, b], store, RULES).new) == 2
