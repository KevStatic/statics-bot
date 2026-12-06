# Statics radar

Finds upcoming hackathons on Devpost, Devfolio and Unstop and posts the new ones
to our Discord `#radar` channel through a webhook. It runs on a GitHub Actions
schedule every 6 hours. There's no bot account, just the webhook.

Each run:

1. **Fetches** every source (`sources/*.py`). If one fails, the others still run.
2. **Filters** to hackathons that are online or in India and still open for
   registration (rules in [`config.toml`](config.toml)).
3. **Dedupes** against `seen.json`, and spots the same hackathon listed on two
   platforms (similar titles plus overlapping dates).
4. **Posts** up to `--max-posts` new ones, soonest registration deadline first,
   then commits `seen.json` back to the repo.

If any source failed, the run still posts what it found, then exits non-zero so
GitHub emails you.

## Local setup

Needs Python 3.12+.

```sh
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
echo 'DISCORD_RADAR_WEBHOOK=https://discord.com/api/webhooks/…' > .env   # gitignored
.venv/bin/python main.py --dry-run
.venv/bin/pytest
```

`main.py` reads `.env` itself. A real environment variable with the same name
takes precedence. The webhook URL is never printed: anything that looks like one
is redacted from log output.

## Flags

| Flag | What it does |
|---|---|
| `--dry-run` | Prints the embeds it would post. Posts nothing and leaves `seen.json` untouched. |
| `--seed` | Marks everything currently new as seen without posting. Run it once before the first real run so the channel isn't flooded. Combine with `--dry-run` to see how many it would mark. |
| `--max-posts N` | Posts at most N hackathons this run (default 10). The rest wait for the next run. |
| `-v`, `--verbose` | Debug logging, including why each hackathon was filtered out. |

## Changing the rules

Edit [`config.toml`](config.toml):

- `[filters]`: which modes are always kept, the India keyword list, whether to
  keep listings with no location, and the ended/registration-closed checks.
- `[dedupe]`: title similarity threshold, date slack, and when to forget old entries.
- `[sources] disabled`: skip a source without deleting it.

## Adding a source

Add one file, `sources/<name>.py`. Any module in `sources/` whose name doesn't
start with `_` is picked up automatically. It needs:

```python
from models import Hackathon
from sources._http import Client   # polite session: User-Agent, timeouts, retries, delay

NAME = "example"            # used in ids ("example:<slug>") and seen.json
DISPLAY_NAME = "Example"    # embed footer
COLOR = 0x8E44AD            # embed colour, distinct from the other sources

def fetch(client: Client | None = None) -> list[Hackathon]:
    client = client or Client()
    payload = client.json("GET", "https://example.com/api/hackathons")
    return parse(payload)

def parse(payload: dict) -> list[Hackathon]:
    ...  # pure function, so it can be tested against a saved response
```

Then:

1. Find the JSON endpoint the site's own frontend calls (browser dev tools,
   Network tab) rather than scraping HTML.
2. Save a trimmed real response to `tests/fixtures/<name>.json`.
3. Write `tests/test_<name>.py` that runs `parse()` on the fixture.

Leave any field the source doesn't provide as `None`. Use timezone-aware
datetimes when the source gives times, and plain `date`s when it only gives days.

## GitHub Actions

The workflow is [`.github/workflows/radar.yml`](.github/workflows/radar.yml).

1. **Add the secret.** Go to repo **Settings → Secrets and variables → Actions →
   New repository secret**. Name it `DISCORD_RADAR_WEBHOOK` and paste the
   webhook URL as the value.
2. **Seed once.** Go to **Actions → Radar → Run workflow**, tick **Seed**, and
   run. (Or run `python main.py --seed` locally and commit `seen.json`.)
3. After that it runs at 06:00, 12:00, 18:00 and 00:00 IST. To trigger a normal
   run by hand, use **Run workflow** with Seed unticked.

The job has `contents: write` permission so it can commit `seen.json` as
`github-actions[bot]`, and only when the file changed. A concurrency group keeps
two runs from overlapping.

## Layout

```
main.py             CLI entry point
models.py           Hackathon dataclass
filters.py          online-or-India / still-open rules
dedupe.py           seen.json store, cross-platform matching, pruning
discord_poster.py   embeds, batching (10 embeds / 6000 chars), 429 handling
timeutil.py         IST helpers
config.toml         editable rules
seen.json           what's been posted (committed by the workflow)
sources/            one module per site
tests/              pytest, parsers run against saved fixtures
```

## Source notes

- **Devpost**: `GET devpost.com/api/hackathons`. Only calendar dates are given
  (no times), and there's no tagline, team size or registration deadline.
  Invite-only hackathons are skipped.
- **Devfolio**: `POST api.devfolio.co/api/search/hackathons`, fetched once with
  `type: application_open` (registration open now) and once with `type: upcoming`
  (registration not open yet). Prize amounts are pulled out of the prize text.
- **Unstop**: `GET unstop.com/api/public/opportunity/search-result`. There's no
  start date, so the embed shows when it ends. It rejects User-Agents containing
  `python-requests`, so keep that out of `sources/_http.py`.
