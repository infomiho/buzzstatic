"""Keeps the Cloudflare IP ranges confirmed against Cloudflare's published
lists. A confirmed list is persisted so it outlives restarts, and the bundled
snapshot remains the fallback when Cloudflare cannot be reached."""
from __future__ import annotations

import http.client
import json
import logging
import socket
import ssl
import threading
import time
from contextlib import suppress
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from ..utils import write_file_atomically
from .probes import (
    CloudflareRangeError,
    CloudflareRanges,
    CloudflareRangeState,
    load_cloudflare_ranges,
    parse_cloudflare_ranges,
)

logger = logging.getLogger(__name__)

PUBLISHED_RANGES_HOST = "www.cloudflare.com"
PUBLISHED_RANGE_PATHS = {"ipv4": "/ips-v4", "ipv6": "/ips-v6"}
REFRESH_INTERVAL = timedelta(days=1)
RETRY_INTERVAL = timedelta(hours=1)
EXPIRY_WARNING_INTERVAL = timedelta(days=1)
FETCH_TIMEOUT_SECONDS = 10
FETCH_DEADLINE_SECONDS = 30
MAX_RANGE_LIST_BYTES = 64 * 1024


def load_current_cloudflare_ranges(
    persisted_path: Path, now: datetime | None = None
) -> CloudflareRanges:
    """Uses the persisted confirmation unless the bundled snapshot is fresher.
    An unusable persisted file counts as no confirmation at all."""
    now = now or datetime.now(timezone.utc)
    persisted = _load_persisted_ranges(persisted_path, now)
    try:
        bundled = load_cloudflare_ranges(now=now)
    except CloudflareRangeError:
        if persisted:
            return persisted
        raise
    if persisted and persisted.published_at > bundled.published_at:
        return persisted
    return bundled


def _load_persisted_ranges(path: Path, now: datetime) -> CloudflareRanges | None:
    try:
        return load_cloudflare_ranges(path, now)
    except CloudflareRangeError as exc:
        if exc.code != "range_data_missing":
            logger.warning("Ignoring persisted Cloudflare IP ranges at %s: %s", path, exc.code)
        return None


def fetch_published_ranges() -> dict[str, list[str]]:
    return {family: _fetch_range_list(path) for family, path in PUBLISHED_RANGE_PATHS.items()}


def _fetch_range_list(path: str) -> list[str]:
    # A plain HTTPS connection never follows redirects, so the list can only
    # come from the verified Cloudflare host.
    connection = http.client.HTTPSConnection(
        PUBLISHED_RANGES_HOST,
        timeout=FETCH_TIMEOUT_SECONDS,
        context=ssl.create_default_context(),
    )
    aborted = threading.Event()

    def abort() -> None:
        aborted.set()
        sock = connection.sock
        if sock:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)

    # Socket timeouts bound each operation, not the whole response, so a
    # watchdog shuts the socket down once the deadline passes.
    watchdog = threading.Timer(FETCH_DEADLINE_SECONDS, abort)
    watchdog.daemon = True
    watchdog.start()
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read(MAX_RANGE_LIST_BYTES + 1)
    except (OSError, http.client.HTTPException):
        if aborted.is_set():
            raise CloudflareRangeError("range_fetch_timeout")
        raise
    finally:
        watchdog.cancel()
        connection.close()
    if aborted.is_set():
        raise CloudflareRangeError("range_fetch_timeout")
    if response.status != 200:
        raise CloudflareRangeError(f"range_fetch_status_{response.status}")
    if len(body) > MAX_RANGE_LIST_BYTES:
        raise CloudflareRangeError("range_fetch_too_large")
    return body.decode("ascii").split()


class CloudflareRangeRefresher:
    """Confirms the shared range state with Cloudflare about once a day. The
    fetch runs on its own thread so a slow or blocked network never delays the
    caller, and at most one fetch runs at a time. Every failure keeps the
    current ranges and is retried on a later pass. A failure while the ranges
    are about to go stale also logs the expiry warning, at most once a day."""

    def __init__(
        self,
        state: CloudflareRangeState,
        persisted_path: Path,
        fetch: Callable[[], dict[str, list[str]]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        monotonic: Callable[[], float] = time.monotonic,
    ):
        self._state = state
        self._persisted_path = persisted_path
        self._fetch = fetch or fetch_published_ranges
        self._now = now
        self._monotonic = monotonic
        self._thread: threading.Thread | None = None
        self._next_attempt_at = float("-inf")
        self._next_expiry_warning_at = float("-inf")

    def run_once(self) -> None:
        refreshing = self._thread is not None and self._thread.is_alive()
        if refreshing or self._monotonic() < self._next_attempt_at:
            return
        self._thread = threading.Thread(
            target=self._refresh, name="cloudflare-range-refresh", daemon=True
        )
        self._thread.start()

    def _warn_if_expiring(self) -> None:
        ranges = self._state.ranges
        warning = ranges.expiry_warning(self._now()) if ranges else None
        if not warning or self._monotonic() < self._next_expiry_warning_at:
            return
        logger.warning(warning)
        self._next_expiry_warning_at = (
            self._monotonic() + EXPIRY_WARNING_INTERVAL.total_seconds()
        )

    def _refresh(self) -> None:
        self._next_attempt_at = self._monotonic() + RETRY_INTERVAL.total_seconds()
        try:
            confirmed = confirm_ranges(self._state.ranges, self._fetch(), self._now())
        except Exception as exc:
            logger.warning("Cloudflare IP range refresh failed: %r", exc)
            self._warn_if_expiring()
            return
        self._state.replace_ranges(confirmed)
        try:
            write_file_atomically(self._persisted_path, serialize_ranges(confirmed))
        except Exception as exc:
            logger.warning(
                "Applied confirmed Cloudflare IP ranges but could not persist them to %s: %r",
                self._persisted_path,
                exc,
            )
            return
        self._next_attempt_at = self._monotonic() + REFRESH_INTERVAL.total_seconds()


def confirm_ranges(
    current: CloudflareRanges | None,
    published: dict[str, list[str]],
    now: datetime,
) -> CloudflareRanges:
    """An unchanged list keeps its version, so diagnostics that record the
    version only change when Cloudflare's list does. Its publication time moves
    to the confirmation, which is what the 180 days count from."""
    fetched = parse_cloudflare_ranges(
        {
            "schema_version": 1,
            "version": now.date().isoformat(),
            "published_at": now.isoformat(),
            "ipv4": published["ipv4"],
            "ipv6": published["ipv6"],
        }
    )
    if current and set(current.networks) == set(fetched.networks):
        return replace(current, published_at=now)
    return fetched


def serialize_ranges(ranges: CloudflareRanges) -> str:
    document = {
        "schema_version": 1,
        "version": ranges.version,
        "published_at": ranges.published_at.isoformat(),
        "ipv4": _networks_of_version(ranges, 4),
        "ipv6": _networks_of_version(ranges, 6),
    }
    return json.dumps(document, indent=2) + "\n"


def _networks_of_version(ranges: CloudflareRanges, version: int) -> list[str]:
    return [str(network) for network in ranges.networks if network.version == version]
