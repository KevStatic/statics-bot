"""Polite HTTP client shared by the source modules."""

from __future__ import annotations

import time
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Don't put "python-requests" in here: Unstop's bot filter answers 403 to it.
USER_AGENT = "hackathon-radar/0.1 (low-volume, runs every 6h)"
TIMEOUT = (10, 30)  # (connect, read) seconds
DELAY = 1.5  # minimum seconds between requests from one client


class Client:
    """A requests session with a User-Agent, timeouts, retries on 5xx/429
    (respecting Retry-After), and a minimum gap between requests."""

    def __init__(self, delay: float = DELAY) -> None:
        self.delay = delay
        self._last = 0.0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        retry = Retry(
            total=3,
            backoff_factor=2,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),  # our POSTs are read-only searches
            respect_retry_after_header=True,
        )
        self.session.mount("https://", HTTPAdapter(max_retries=retry))

    def json(self, method: str, url: str, **kwargs: Any) -> Any:
        wait = self._last + self.delay - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            resp = self.session.request(method, url, timeout=TIMEOUT, **kwargs)
        finally:
            self._last = time.monotonic()
        resp.raise_for_status()
        return resp.json()
