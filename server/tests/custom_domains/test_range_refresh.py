import ipaddress
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from server.custom_domains import range_refresh
from server.custom_domains.probes import (
    MAX_RANGE_AGE,
    RANGE_EXPIRY_WARNING,
    RANGE_PATH,
    CloudflareRangeError,
    CloudflareRangeState,
    parse_cloudflare_ranges,
)
from server.custom_domains.range_refresh import (
    EXPIRY_WARNING_INTERVAL,
    REFRESH_INTERVAL,
    RETRY_INTERVAL,
    CloudflareRangeRefresher,
    load_current_cloudflare_ranges,
)

BUNDLED = parse_cloudflare_ranges(json.loads(RANGE_PATH.read_text()))
BUNDLED_LISTS = {
    "ipv4": [str(network) for network in BUNDLED.networks if network.version == 4],
    "ipv6": [str(network) for network in BUNDLED.networks if network.version == 6],
}
CHANGED_LISTS = {"ipv4": ["8.8.8.0/24"], "ipv6": ["2001:4860::/32"]}
STALE_NOW = BUNDLED.published_at + MAX_RANGE_AGE + timedelta(days=1)


class Clock:
    def __init__(self, now):
        self.now = now
        self.monotonic = 1000.0

    def advance(self, interval: timedelta):
        self.now += interval
        self.monotonic += interval.total_seconds()


def refresher(tmp_path, state, fetch, now=STALE_NOW):
    clock = Clock(now)
    job = CloudflareRangeRefresher(
        state,
        tmp_path / "ranges.json",
        fetch=fetch,
        now=lambda: clock.now,
        monotonic=lambda: clock.monotonic,
    )
    return job, clock


def run(job):
    job.run_once()
    if job._thread:
        job._thread.join()


def fetch_returning(lists):
    calls = []

    def fetch():
        calls.append(lists)
        return lists

    fetch.calls = calls
    return fetch


def test_successful_refresh_replaces_stale_bundled_ranges(tmp_path):
    state = CloudflareRangeState(load_error="range_data_stale")
    job, _ = refresher(tmp_path, state, fetch_returning(CHANGED_LISTS))

    run(job)

    assert state.load_error is None
    assert state.version == STALE_NOW.date().isoformat()
    assert state.ranges.contains(ipaddress.ip_address("8.8.8.8"))
    persisted = json.loads((tmp_path / "ranges.json").read_text())
    assert persisted["ipv4"] == ["8.8.8.0/24"]
    assert persisted["published_at"] == STALE_NOW.isoformat()


def test_unchanged_list_only_moves_the_confirmation_time(tmp_path):
    state = CloudflareRangeState(BUNDLED)
    reordered = {family: list(reversed(values)) for family, values in BUNDLED_LISTS.items()}
    job, _ = refresher(tmp_path, state, fetch_returning(reordered))

    run(job)

    assert state.ranges.version == BUNDLED.version
    assert state.ranges.networks == BUNDLED.networks
    assert state.ranges.published_at == STALE_NOW


def test_fetch_failure_keeps_current_ranges_and_retries_later(tmp_path):
    state = CloudflareRangeState(BUNDLED)
    attempts = []

    def failing_fetch():
        attempts.append(1)
        raise OSError("unreachable")

    job, clock = refresher(tmp_path, state, failing_fetch)

    run(job)
    run(job)
    clock.advance(RETRY_INTERVAL)
    run(job)

    assert state.ranges is BUNDLED
    assert len(attempts) == 2
    assert not (tmp_path / "ranges.json").exists()


def failing_fetch():
    raise OSError("unreachable")


def expiry_warnings(caplog):
    return [record for record in caplog.records if "has not confirmed" in record.getMessage()]


def test_failed_refresh_of_expiring_ranges_warns_once_a_day(tmp_path, caplog):
    expiring = BUNDLED.published_at + MAX_RANGE_AGE - RANGE_EXPIRY_WARNING
    job, clock = refresher(tmp_path, CloudflareRangeState(BUNDLED), failing_fetch, expiring)

    run(job)
    clock.advance(RETRY_INTERVAL)
    run(job)
    assert len(expiry_warnings(caplog)) == 1

    clock.advance(EXPIRY_WARNING_INTERVAL - RETRY_INTERVAL)
    run(job)
    assert len(expiry_warnings(caplog)) == 2


@pytest.mark.parametrize(
    "age",
    [MAX_RANGE_AGE - RANGE_EXPIRY_WARNING - timedelta(days=1), MAX_RANGE_AGE + timedelta(days=1)],
    ids=["fresh", "stale"],
)
def test_failed_refresh_outside_the_warning_window_does_not_warn(tmp_path, caplog, age):
    job, _ = refresher(
        tmp_path, CloudflareRangeState(BUNDLED), failing_fetch, BUNDLED.published_at + age
    )

    run(job)

    assert "refresh failed" in caplog.text
    assert expiry_warnings(caplog) == []


def test_successful_refresh_of_expiring_ranges_does_not_warn(tmp_path, caplog):
    expiring = BUNDLED.published_at + MAX_RANGE_AGE - RANGE_EXPIRY_WARNING
    job, _ = refresher(
        tmp_path, CloudflareRangeState(BUNDLED), fetch_returning(BUNDLED_LISTS), expiring
    )

    run(job)

    assert expiry_warnings(caplog) == []


@pytest.mark.parametrize(
    "lists",
    [
        {"ipv4": [], "ipv6": ["2001:4860::/32"]},
        {"ipv4": ["2001:4860::/32"], "ipv6": ["2001:4861::/32"]},
        {"ipv4": ["8.8.8.1/24"], "ipv6": ["2001:4860::/32"]},
        {"ipv4": ["10.0.0.0/8"], "ipv6": ["2001:4860::/32"]},
        {"ipv4": ["8.8.0.0/16", "8.8.8.0/24"], "ipv6": ["2001:4860::/32"]},
        {"ipv4": ["not a network"], "ipv6": ["2001:4860::/32"]},
        {"ipv4": ["0.0.0.0/1", "128.0.0.0/1"], "ipv6": ["::/1", "8000::/1"]},
        {"ipv4": ["8.0.0.0/11"], "ipv6": ["2001:4860::/32"]},
        {"ipv4": ["8.8.8.0/24"], "ipv6": ["2400::/27"]},
        {"ipv4": [f"8.8.{index}.0/24" for index in range(64)], "ipv6": ["2001:4860::/32"]},
        {"ipv4": "8.8.8.0/24", "ipv6": ["2001:4860::/32"]},
    ],
)
def test_invalid_published_lists_keep_current_ranges(tmp_path, lists):
    state = CloudflareRangeState(BUNDLED)
    job, _ = refresher(tmp_path, state, fetch_returning(lists))

    run(job)

    assert state.ranges is BUNDLED
    assert not (tmp_path / "ranges.json").exists()


def test_successful_refresh_waits_a_day_before_the_next_fetch(tmp_path):
    fetch = fetch_returning(BUNDLED_LISTS)
    job, clock = refresher(tmp_path, CloudflareRangeState(BUNDLED), fetch)

    run(job)
    clock.advance(REFRESH_INTERVAL - timedelta(seconds=1))
    run(job)
    clock.advance(timedelta(seconds=1))
    run(job)

    assert len(fetch.calls) == 2


def test_persisted_confirmation_is_picked_up_on_startup(tmp_path):
    path = tmp_path / "ranges.json"
    job, _ = refresher(tmp_path, CloudflareRangeState(BUNDLED), fetch_returning(CHANGED_LISTS))
    run(job)

    loaded = load_current_cloudflare_ranges(path, now=STALE_NOW + MAX_RANGE_AGE)

    assert loaded.version == STALE_NOW.date().isoformat()
    assert loaded.published_at == STALE_NOW
    assert loaded.contains(ipaddress.ip_address("8.8.8.8"))


def test_bundled_snapshot_wins_over_an_older_confirmation(tmp_path):
    path = tmp_path / "ranges.json"
    confirmed_before_release = BUNDLED.published_at - timedelta(days=1)
    job, _ = refresher(
        tmp_path,
        CloudflareRangeState(BUNDLED),
        fetch_returning(CHANGED_LISTS),
        now=confirmed_before_release,
    )
    run(job)

    assert load_current_cloudflare_ranges(path, now=BUNDLED.published_at) == BUNDLED


@pytest.mark.parametrize(
    "content", [b"{not json", b'{"schema_version": 1}', b"[]", b"\xff\xfe\x00garbage"]
)
def test_corrupt_persisted_file_falls_back_to_bundled(tmp_path, content):
    path = tmp_path / "ranges.json"
    path.write_bytes(content)

    assert load_current_cloudflare_ranges(path, now=BUNDLED.published_at) == BUNDLED


def test_corrupt_persisted_file_with_stale_bundled_fails_closed_as_before(tmp_path):
    path = tmp_path / "ranges.json"
    path.write_text("{not json")

    with pytest.raises(CloudflareRangeError, match="range_data_stale"):
        load_current_cloudflare_ranges(path, now=STALE_NOW)


class _FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    def read(self, amount):
        return self._body[:amount]


def fake_connection(respond):
    class FakeSocket:
        def __init__(self):
            self.shut_down = threading.Event()

        def shutdown(self, how):
            self.shut_down.set()

    class FakeConnection:
        def __init__(self, host, timeout, context):
            assert host == "www.cloudflare.com"
            assert context.verify_mode.name == "CERT_REQUIRED"
            assert context.check_hostname
            self.sock = FakeSocket()

        def request(self, method, path):
            assert (method, path) == ("GET", "/ips-v4")

        def getresponse(self):
            return respond(self.sock)

        def close(self):
            pass

    return FakeConnection


def fetch_ipv4_list(monkeypatch, respond):
    monkeypatch.setattr(range_refresh.http.client, "HTTPSConnection", fake_connection(respond))
    return range_refresh._fetch_range_list("/ips-v4")


def test_fetch_returns_the_published_lines(monkeypatch):
    body = b"173.245.48.0/20\n\n103.21.244.0/22\n"

    lines = fetch_ipv4_list(monkeypatch, lambda _sock: _FakeResponse(200, body))

    assert lines == ["173.245.48.0/20", "103.21.244.0/22"]


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (302, b"", "range_fetch_status_302"),
        (200, b"8.8.8.0/24\n" * 10_000, "range_fetch_too_large"),
    ],
)
def test_fetch_rejects_unexpected_responses(monkeypatch, status, body, error):
    with pytest.raises(CloudflareRangeError, match=error):
        fetch_ipv4_list(monkeypatch, lambda _sock: _FakeResponse(status, body))


def test_fetch_gives_up_at_its_deadline(monkeypatch):
    def hang_until_shut_down(sock):
        assert sock.shut_down.wait(5)
        raise ConnectionResetError

    monkeypatch.setattr(range_refresh, "FETCH_DEADLINE_SECONDS", 0.05)
    started = time.monotonic()
    with pytest.raises(CloudflareRangeError, match="range_fetch_timeout"):
        fetch_ipv4_list(monkeypatch, hang_until_shut_down)

    assert time.monotonic() - started < 1


def test_hung_fetch_never_blocks_the_caller_or_overlaps(tmp_path):
    release = threading.Event()
    calls = []

    def hung_fetch():
        calls.append(1)
        release.wait(5)
        raise OSError("unreachable")

    job = CloudflareRangeRefresher(
        CloudflareRangeState(BUNDLED), tmp_path / "ranges.json", fetch=hung_fetch
    )
    started = time.monotonic()
    job.run_once()
    job.run_once()
    elapsed = time.monotonic() - started
    release.set()

    assert elapsed < 1
    assert calls == [1]


def test_backwards_clock_step_does_not_postpone_the_next_refresh(tmp_path):
    real_now = datetime.now(timezone.utc)
    state = CloudflareRangeState(BUNDLED)
    fetch = fetch_returning(BUNDLED_LISTS)
    job, clock = refresher(tmp_path, state, fetch, now=real_now + timedelta(days=400))

    run(job)
    clock.now = real_now
    clock.monotonic += REFRESH_INTERVAL.total_seconds()
    run(job)

    assert len(fetch.calls) == 2
    assert state.ranges.published_at == real_now
    assert state.error is None


def test_persist_failure_keeps_applied_ranges_and_is_logged_as_such(tmp_path, caplog):
    state = CloudflareRangeState(BUNDLED)
    job = CloudflareRangeRefresher(
        state, tmp_path / "missing-dir" / "ranges.json", fetch=fetch_returning(CHANGED_LISTS)
    )

    run(job)

    assert state.contains(ipaddress.ip_address("8.8.8.8"))
    assert "Applied confirmed Cloudflare IP ranges but could not persist them" in caplog.text
    assert "refresh failed" not in caplog.text


def test_future_dated_persisted_file_falls_back_to_bundled(tmp_path):
    future = BUNDLED.published_at + timedelta(days=10)
    job, _ = refresher(
        tmp_path, CloudflareRangeState(BUNDLED), fetch_returning(CHANGED_LISTS), now=future
    )
    run(job)

    loaded = load_current_cloudflare_ranges(tmp_path / "ranges.json", now=BUNDLED.published_at)

    assert loaded == BUNDLED


def wait_for(condition, attempts=300):
    for _ in range(attempts):
        if condition():
            return True
        threading.Event().wait(0.01)
    return False


def test_running_runtime_refreshes_persists_and_reuses_the_ranges(
    make_app, tmp_path, monkeypatch
):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    dynamic_dir = tmp_path / "dynamic"
    dynamic_dir.mkdir()
    monkeypatch.setattr("server.custom_domains.traefik.probe_config_revision", lambda _host: None)
    monkeypatch.setattr(
        "server.custom_domains.range_refresh.fetch_published_ranges", lambda: CHANGED_LISTS
    )
    settings = dict(
        custom_domains_enabled=True,
        traefik_dynamic_dir=dynamic_dir,
        data_dir=data_dir,
        custom_domain_reconcile_seconds=0.01,
    )
    persisted = data_dir / "cloudflare-ip-ranges.json"
    google = ipaddress.ip_address("8.8.8.8")

    app = make_app(**settings)
    with TestClient(app):
        assert wait_for(persisted.exists)
        assert app.state.custom_domains.range_state.contains(google)

    def fetch_unavailable():
        raise OSError("unreachable")

    monkeypatch.setattr(
        "server.custom_domains.range_refresh.fetch_published_ranges", fetch_unavailable
    )
    restarted = make_app(**settings)
    with TestClient(restarted):
        assert restarted.state.custom_domains.range_state.contains(google)

