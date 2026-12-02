"""Refreshes the bundled Cloudflare IP range snapshot. The file is rewritten only
when Cloudflare's list changed or the snapshot is old enough to re-date, so a run
with nothing to do leaves no diff. A refresh prints a summary of the change for
the pull request body."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from server.custom_domains.probes import (
    RANGE_PATH,
    CloudflareRanges,
    parse_cloudflare_ranges,
)
from server.custom_domains.range_refresh import (
    confirm_ranges,
    fetch_published_ranges,
    serialize_ranges,
)

# Well ahead of the expiry warning, so a release and an upgrade fit before it.
REFRESH_AGE = timedelta(days=90)
UNCHANGED_SUMMARY = (
    "Cloudflare's list is unchanged. This only re-dates the snapshot to keep it fresh."
)


def refresh_snapshot(path: Path, published: dict[str, list[str]], now: datetime) -> str | None:
    # Parsed without the age check, so a snapshot that already went stale is
    # still refreshed.
    current = parse_cloudflare_ranges(json.loads(path.read_text()))
    confirmed = confirm_ranges(current, published, now)
    summary = describe_change(current, confirmed)
    aging = now - current.published_at >= REFRESH_AGE
    if summary == UNCHANGED_SUMMARY and not aging:
        return None
    path.write_text(serialize_ranges(confirmed))
    return summary


def describe_change(current: CloudflareRanges, confirmed: CloudflareRanges) -> str:
    added = [network for network in confirmed.networks if network not in current.networks]
    removed = [network for network in current.networks if network not in confirmed.networks]
    if not (added or removed):
        return UNCHANGED_SUMMARY
    lines = [
        "**Cloudflare's list changed.** Compare it with "
        "https://www.cloudflare.com/ips-v4 and https://www.cloudflare.com/ips-v6 "
        "before merging.",
    ]
    lines += _network_section("Added", added)
    lines += _network_section("Removed", removed)
    return "\n".join(lines)


def _network_section(heading: str, networks: list) -> list[str]:
    if not networks:
        return []
    return ["", f"{heading}:", *(f"- `{network}`" for network in networks)]


def main() -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)
    summary = refresh_snapshot(RANGE_PATH, fetch_published_ranges(), now)
    print(summary or "Cloudflare IP ranges are unchanged and the snapshot is fresh")


if __name__ == "__main__":
    main()
