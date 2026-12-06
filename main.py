"""Statics radar: find upcoming hackathons and post new ones to Discord.

    python main.py               fetch, filter, dedupe, post up to 10 new ones
    python main.py --dry-run     print the embeds; post nothing, change nothing
    python main.py --seed        mark everything currently listed as seen, post nothing
    python main.py --max-posts 1 post at most one

Exit status is 1 if any source failed or posting failed (whatever did work is
still posted and saved), so a scheduled run can alert on it.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tomllib
from dataclasses import dataclass
from datetime import datetime, time, timezone
from pathlib import Path

import dedupe
import discord_poster
import filters
import sources
import timeutil
from dedupe import DedupeRules, Group, SeenStore
from filters import FilterRules
from models import Hackathon

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.toml"
SEEN = ROOT / "seen.json"
WEBHOOK_ENV = "DISCORD_RADAR_WEBHOOK"

log = logging.getLogger("radar")


@dataclass
class SourceInfo:
    display_name: str
    color: int


# ---------------------------------------------------------------- setup

class _RedactingFormatter(logging.Formatter):
    """Scrubs webhook URLs from every log line, tracebacks included."""

    def format(self, record: logging.LogRecord) -> str:
        return discord_poster.redact(super().format(record))


def setup_logging(verbose: bool) -> None:
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_RedactingFormatter("%(levelname)-7s %(message)s"))
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=[handler])
    # urllib3 logs request URLs at DEBUG; the webhook URL is a secret.
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def load_dotenv(path: Path) -> None:
    """Minimal .env reader (KEY=VALUE lines). Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        os.environ.setdefault(key, value.strip().strip("\"'"))


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Post new hackathons to the Discord #radar channel.")
    p.add_argument("--dry-run", action="store_true", help="print the embeds; post nothing and change no state")
    p.add_argument("--seed", action="store_true", help="mark everything currently listed as seen without posting")
    p.add_argument("--max-posts", type=int, default=10, metavar="N", help="post at most N hackathons this run (default 10)")
    p.add_argument("-v", "--verbose", action="store_true", help="debug logging, incl. why each hackathon was dropped")
    args = p.parse_args(argv)
    if args.max_posts < 0:
        p.error("--max-posts must be >= 0")
    return args


# ---------------------------------------------------------------- pipeline

def collect(disabled: set[str]) -> tuple[list[Hackathon], dict[str, SourceInfo], list[str]]:
    """Run every source; one failing doesn't stop the others."""
    found: list[Hackathon] = []
    info: dict[str, SourceInfo] = {}
    failed: list[str] = []
    for name in sources.module_names():
        if name in disabled:
            log.info("%s: disabled in config.toml", name)
            continue
        try:
            module = sources.load(name)
            info[module.NAME] = SourceInfo(module.DISPLAY_NAME, module.COLOR)
            items = module.fetch()
        except Exception as e:
            log.error("%s: FAILED: %s: %s", name, type(e).__name__, e, exc_info=True)
            failed.append(name)
            continue
        log.info("%s: %d listed", name, len(items))
        found.extend(items)
    return found, info, failed


def urgency(h: Hackathon) -> datetime:
    """Sort key: soonest registration deadline (or end) first; undated last."""
    w = h.registration_deadline or h.end or h.start
    if w is None:
        return datetime.max.replace(tzinfo=timezone.utc)
    if isinstance(w, datetime):
        return w
    return datetime.combine(w, time(23, 59), tzinfo=timeutil.IST)


def record_group(store: SeenStore, g: Group, at: datetime) -> None:
    store.record(g.primary, at)
    for d in g.duplicates:
        store.record(d, at, duplicate_of=g.primary.id)


def run(args: argparse.Namespace) -> int:
    config = tomllib.loads(CONFIG.read_text(encoding="utf-8"))
    filter_rules = FilterRules.from_config(config.get("filters", {}))
    dedupe_rules = DedupeRules.from_config(config.get("dedupe", {}))
    disabled = set(config.get("sources", {}).get("disabled", []))
    at = timeutil.now()

    found, info, failed = collect(disabled)

    kept = []
    for h in found:
        reason = filters.reason_dropped(h, filter_rules, at)
        if reason is None:
            kept.append(h)
        else:
            log.debug("drop (%s): %s  %s", reason, h.id, h.title)
    log.info("filters: %d of %d kept", len(kept), len(found))

    store = SeenStore.load(SEEN)
    pruned = store.prune(at, dedupe_rules.prune_after_days)
    result = dedupe.find_new(kept, store, dedupe_rules)
    groups = sorted(result.new, key=lambda g: urgency(g.primary))
    for g in groups:
        for d in g.duplicates:
            log.info("duplicate: %s is the same as %s (%s)", d.id, g.primary.id, g.primary.title)
    for h, match in result.known_elsewhere:
        log.info("duplicate: %s matches already-seen %s", h.id, match)
    log.info("seen.json: %d entries, %d pruned; %d new hackathons", len(store), pruned, len(groups))

    if args.seed:
        if args.dry_run:
            print(f"[dry run] --seed would mark {len(groups)} new hackathons "
                  f"(+{sum(len(g.duplicates) for g in groups) + len(result.known_elsewhere)} duplicates) as seen.")
            return 1 if failed else 0
        for h, match in result.known_elsewhere:
            store.record(h, at, duplicate_of=match)
        for g in groups:
            record_group(store, g, at)
        store.save()
        log.info("seeded: marked %d hackathons as seen without posting", len(groups))
        return _finish(failed, post_failed=False)

    to_post = groups[: args.max_posts]
    embeds = [discord_poster.build_embed(g.primary, *_style(g.primary, info), at) for g in to_post]

    if args.dry_run:
        for e in embeds:
            print(discord_poster.render_preview(e))
        sizes = [len(b) for b in discord_poster.batches(embeds)]
        print(f"\n[dry run] would post {len(embeds)} of {len(groups)} new hackathons "
              f"in {len(sizes)} message(s) {sizes}; nothing posted, seen.json unchanged.")
        return 1 if failed else 0

    for h, match in result.known_elsewhere:
        store.record(h, at, duplicate_of=match)

    post_failed = False
    if embeds:
        url = os.environ.get(WEBHOOK_ENV, "").strip()
        if not url:
            log.error("%s is not set; can't post %d hackathons", WEBHOOK_ENV, len(embeds))
            store.save()
            return 1
        try:
            hook = discord_poster.Webhook(url)
        except discord_poster.WebhookError as e:
            log.error("%s", e)
            store.save()
            return 1
        cursor = 0
        for batch in discord_poster.batches(embeds):
            try:
                hook.send(batch)
            except discord_poster.WebhookError as e:
                log.error("posting failed: %s", e)
                post_failed = True
                break
            for g in to_post[cursor: cursor + len(batch)]:
                record_group(store, g, at)
            cursor += len(batch)
            store.save()  # after every message, so a later failure can't cause re-posts
        log.info("posted %d hackathons", cursor)
        if len(groups) > len(to_post):
            log.info("%d more new hackathons wait for the next run (--max-posts %d)",
                     len(groups) - len(to_post), args.max_posts)
    else:
        log.info("nothing new to post")

    store.save()
    return _finish(failed, post_failed)


def _style(h: Hackathon, info: dict[str, SourceInfo]) -> tuple[str, int]:
    s = info.get(h.source)
    return (s.display_name, s.color) if s else (h.source.title(), 0x5865F2)


def _finish(failed: list[str], post_failed: bool) -> int:
    if failed:
        log.error("sources that failed this run: %s", ", ".join(failed))
    return 1 if failed or post_failed else 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    setup_logging(args.verbose)
    load_dotenv(ROOT / ".env")
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
