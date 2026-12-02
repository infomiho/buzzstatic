import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from server.custom_domains.probes import RANGE_PATH, load_cloudflare_ranges

SCRIPT = Path(__file__).parents[1] / "scripts" / "update_cloudflare_ranges.py"
NOW = datetime(2026, 10, 9, tzinfo=timezone.utc)
PUBLISHED = {"ipv4": ["8.8.8.0/24"], "ipv6": ["2001:4860::/32"]}


@pytest.fixture
def script():
    spec = importlib.util.spec_from_file_location("update_cloudflare_ranges", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_snapshot(path, published_at, version="2026-01-01", **published):
    document = {
        "schema_version": 1,
        "version": version,
        "published_at": published_at.isoformat(),
        **PUBLISHED,
        **published,
    }
    path.write_text(json.dumps(document, indent=2) + "\n")
    return path


def test_refresh_targets_the_snapshot_the_server_loads(script, monkeypatch):
    targets = []
    monkeypatch.setattr(script, "fetch_published_ranges", lambda: PUBLISHED)
    monkeypatch.setattr(
        script, "refresh_snapshot", lambda path, _published, _now: targets.append(path)
    )

    script.main()

    assert targets == [RANGE_PATH]


def test_fresh_unchanged_snapshot_is_left_untouched(script, tmp_path):
    path = write_snapshot(tmp_path / "ranges.json", NOW - timedelta(days=89))
    before = path.read_text()

    assert script.refresh_snapshot(path, PUBLISHED, NOW) is None
    assert path.read_text() == before


def test_changed_list_is_written_with_a_new_version_and_summarized(script, tmp_path):
    path = write_snapshot(tmp_path / "ranges.json", NOW - timedelta(days=1), ipv4=["8.8.4.0/24"])

    summary = script.refresh_snapshot(path, PUBLISHED, NOW)

    ranges = load_cloudflare_ranges(path, now=NOW)
    assert ranges.version == "2026-10-09"
    assert ranges.published_at == NOW
    assert [str(network) for network in ranges.networks] == ["8.8.8.0/24", "2001:4860::/32"]
    assert "Cloudflare's list changed" in summary
    assert "Added:\n- `8.8.8.0/24`" in summary
    assert "Removed:\n- `8.8.4.0/24`" in summary


def test_summary_of_an_addition_lists_no_removals(script, tmp_path):
    path = write_snapshot(tmp_path / "ranges.json", NOW - timedelta(days=1))
    grown = {"ipv4": ["8.8.8.0/24"], "ipv6": ["2001:4860::/32", "2606:4700::/32"]}

    summary = script.refresh_snapshot(path, grown, NOW)

    assert "Added:\n- `2606:4700::/32`" in summary
    assert "Removed" not in summary


def test_aging_unchanged_snapshot_is_redated_and_keeps_its_version(script, tmp_path):
    path = write_snapshot(tmp_path / "ranges.json", NOW - script.REFRESH_AGE)

    assert script.refresh_snapshot(path, PUBLISHED, NOW) == script.UNCHANGED_SUMMARY

    ranges = load_cloudflare_ranges(path, now=NOW)
    assert ranges.version == "2026-01-01"
    assert ranges.published_at == NOW
    assert script.refresh_snapshot(path, PUBLISHED, NOW) is None


def test_stale_snapshot_is_refreshed(script, tmp_path):
    path = write_snapshot(tmp_path / "ranges.json", NOW - timedelta(days=400))

    assert script.refresh_snapshot(path, PUBLISHED, NOW) == script.UNCHANGED_SUMMARY
    assert load_cloudflare_ranges(path, now=NOW).published_at == NOW
