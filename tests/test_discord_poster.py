from datetime import date, datetime, timezone

import pytest
import requests

import discord_poster as dp
from models import Hackathon
from timeutil import IST

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)
FAKE_URL = "https://discord.com/api/webhooks/123/secret-token"


def hk(**kw):
    base = dict(id="devfolio:x", title="Innerve 11.0", url="https://innerve-11.devfolio.co/", source="devfolio")
    return Hackathon(**{**base, **kw})


def test_full_embed():
    h = hk(tagline="Nerve to Innovate",
           start=datetime(2027, 1, 29, 10, 0, tzinfo=IST), end=datetime(2027, 1, 30, 10, 0, tzinfo=IST),
           registration_deadline=datetime(2026, 12, 30, 23, 59, tzinfo=IST),
           mode="offline", location="Pune, Maharashtra, India", prize="₹2,50,000 in cash prizes",
           themes=["AI", "Web3"], team_size="2–4", logo_url="https://assets.devfolio.co/logo.png")
    e = dp.build_embed(h, "Devfolio", 0x3770FF, NOW)
    assert e["title"] == "Innerve 11.0" and e["url"] == "https://innerve-11.devfolio.co/"
    assert e["description"] == "Nerve to Innovate"
    assert e["thumbnail"] == {"url": "https://assets.devfolio.co/logo.png"}
    assert e["footer"] == {"text": "Devfolio"} and e["color"] == 0x3770FF
    fields = {f["name"]: f["value"] for f in e["fields"]}
    assert fields == {
        "📅 Dates": "29 Jan, 10:00 AM – 30 Jan 2027, 10:00 AM IST",
        "⏰ Registration closes": "30 Dec 2026, 11:59 PM IST (in 23 days)",
        "📍 Mode / city": "Offline · Pune, Maharashtra, India",
        "💰 Prizes": "₹2,50,000 in cash prizes",
        "🏷️ Themes": "AI, Web3",
        "👥 Team size": "2–4 members",
    }


def test_empty_fields_are_skipped_and_bad_urls_dropped():
    e = dp.build_embed(hk(url="not a url", logo_url="//cdn/x.png", mode="online"), "Devfolio", 1, NOW)
    assert "url" not in e and "thumbnail" not in e and "description" not in e
    assert [f["name"] for f in e["fields"]] == ["📍 Mode / city"]


@pytest.mark.parametrize("start,end,expected", [
    (date(2026, 10, 27), date(2026, 12, 22), "27 Oct – 22 Dec 2026"),
    (date(2027, 2, 2), date(2027, 2, 4), "2 – 4 Feb 2027"),
    (date(2026, 12, 31), date(2026, 12, 31), "31 Dec 2026"),
    (date(2026, 12, 1), date(2027, 1, 25), "1 Dec 2026 – 25 Jan 2027"),
    (None, datetime(2027, 1, 10, 0, 0, tzinfo=IST), "Ends 10 Jan 2027, 12:00 AM IST"),
    (datetime(2026, 12, 9, 12, 30, tzinfo=timezone.utc), datetime(2026, 12, 9, 14, 30, tzinfo=timezone.utc),
     "9 Dec 2026, 6:00 PM – 8:00 PM IST"),
    (None, None, None),
])
def test_fmt_range(start, end, expected):
    assert dp.fmt_range(start, end) == expected


def test_deadline_relative_wording():
    assert dp.fmt_deadline(date(2026, 12, 7), NOW).endswith("(today)")
    assert dp.fmt_deadline(datetime(2026, 12, 8, 18, 29, tzinfo=timezone.utc), NOW) == "8 Dec 2026, 11:59 PM IST (tomorrow)"


def test_batches_respect_count_and_char_limits():
    small = {"title": "t", "footer": {"text": "f"}, "fields": []}
    assert [len(b) for b in dp.batches([small] * 23)] == [10, 10, 3]
    big = {"title": "t", "footer": {"text": "f"}, "fields": [{"name": "n", "value": "v" * 2500}]}
    assert [len(b) for b in dp.batches([big] * 5)] == [2, 2, 1]


def test_redact():
    assert dp.redact(f"error at {FAKE_URL}?wait=true") == "error at [webhook URL redacted]"


class FakeResp:
    def __init__(self, status, json_body=None, headers=None, text=""):
        self.status_code, self._json, self.headers, self.text = status, json_body, headers or {}, text

    def json(self):
        if self._json is None:
            raise ValueError
        return self._json


class FakeSession:
    def __init__(self, responses):
        self.responses, self.calls = list(responses), []

    def post(self, url, **kw):
        self.calls.append(kw)
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def test_send_honours_429_retry_after():
    slept = []
    session = FakeSession([FakeResp(429, {"retry_after": 1.5}), FakeResp(200, {})])
    dp.Webhook(FAKE_URL, session=session, sleep=slept.append).send([{"title": "x"}])
    assert slept == [1.75]
    assert len(session.calls) == 2
    assert session.calls[0]["json"]["allowed_mentions"] == {"parse": []}


def test_send_raises_on_4xx_without_leaking_url():
    session = FakeSession([FakeResp(400, text='{"embeds": ["0"]}')])
    with pytest.raises(dp.WebhookError) as exc:
        dp.Webhook(FAKE_URL, session=session, sleep=lambda s: None).send([{}])
    assert "400" in str(exc.value) and "secret-token" not in str(exc.value)


def test_network_errors_never_include_url():
    boom = requests.ConnectionError(f"Max retries exceeded with url: {FAKE_URL}")
    session = FakeSession([boom, boom])
    with pytest.raises(dp.WebhookError) as exc:
        dp.Webhook(FAKE_URL, session=session, max_attempts=2, sleep=lambda s: None).send([{}])
    assert "secret-token" not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__suppress_context__


def test_rejects_non_webhook_url():
    with pytest.raises(dp.WebhookError, match="doesn't look like"):
        dp.Webhook("https://example.com/hook")
