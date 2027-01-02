"""Tests for the community Wiki generator."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
import urllib.error

import pytest

SCRIPT_PATH = (
    Path(__file__).resolve().parents[1] / "scripts" / "generate_community_wiki.py"
)
SPEC = importlib.util.spec_from_file_location("generate_community_wiki", SCRIPT_PATH)
assert SPEC is not None and SPEC.loader is not None
generator = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = generator
SPEC.loader.exec_module(generator)


def http_error(code: int) -> urllib.error.HTTPError:
    """Build a minimal HTTPError for retry tests."""
    return urllib.error.HTTPError("https://example.invalid", code, "error", {}, None)


def fail_fetch(_topic_id: int) -> dict:
    """Simulate a Cloudflare 403 on a Discourse topic."""
    raise http_error(403)


def sample_wiki_data() -> dict:
    """Return minimal Wiki data with one forum topic."""
    return {
        "schema": 1,
        "config": {
            "platforms": [{"name": "Test", "files": []}],
            "github_users": {},
            "forums": [
                {
                    "topic_id": 123,
                    "name": "Topic",
                    "url": "https://community.home-assistant.io/t/topic/123",
                    "start_post": 0,
                    "platforms": ["Test"],
                }
            ],
            "issues": {
                "repository": "home-assistant/core",
                "label": "integration: daikin",
                "max_issues": 10,
                "open_limit": 5,
                "recent_closed_limit": 5,
                "platform_keywords": {},
            },
        },
        "state": {"topics": {}, "issues": {}},
    }


def make_wiki_page(tmp_path: Path) -> Path:
    """Create a minimal Wiki page with a valid hidden data block."""
    block = generator.render_hidden_data(sample_wiki_data())
    path = tmp_path / "Community-and-Maintenance.md"
    path.write_text(
        block + "# PyDaikin - Community and Maintenance\n", encoding="utf-8"
    )
    return path


def test_fetch_topic_retries_and_alternates_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A transient 403 is retried against the alternate JSON endpoint."""
    calls = []

    def fake_fetch_json(url: str, headers: dict[str, str] | None = None) -> dict:
        calls.append(url)
        if len(calls) == 1:
            raise http_error(403)
        return {"highest_post_number": 7, "details": {"participants": []}}

    monkeypatch.setattr(generator, "fetch_json", fake_fetch_json)
    monkeypatch.setattr(generator.time, "sleep", lambda _: None)
    monkeypatch.setattr(generator.random, "uniform", lambda _a, _b: 0.0)

    result = generator.fetch_topic(123)
    assert result["highest_post_number"] == 7
    assert calls == [
        "https://community.home-assistant.io/t/123.json",
        "https://community.home-assistant.io/t/123/1.json",
    ]


def test_fetch_topic_does_not_retry_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Non-retryable HTTP errors fail fast."""
    calls = []

    def fake_fetch_json(url: str, headers: dict[str, str] | None = None) -> dict:
        calls.append(url)
        raise http_error(404)

    monkeypatch.setattr(generator, "fetch_json", fake_fetch_json)
    monkeypatch.setattr(
        generator.time, "sleep", lambda _: pytest.fail("should not sleep")
    )

    with pytest.raises(urllib.error.HTTPError):
        generator.fetch_topic(123)
    assert len(calls) == 1


def test_topic_snapshot_marks_previous_state_stale(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed refresh retains the saved snapshot and marks it stale."""
    config = {"topic_id": 123, "name": "Topic", "url": "https://example.invalid/t/123"}
    monkeypatch.setattr(generator, "fetch_topic", fail_fetch)
    monkeypatch.setattr(generator.time, "sleep", lambda _: None)
    previous = {
        "topics": {
            "123": {
                "last_post_number": 9,
                "posts_count": 9,
                "participants": [{"username": "alice", "posts": 3}],
            }
        }
    }
    snapshot, refreshed = generator.topic_snapshot(config, previous)
    assert refreshed is False
    assert snapshot["last_post_number"] == 9
    assert snapshot["participants"] == [{"username": "alice", "posts": 3}]
    assert str(snapshot["status"]).startswith("stale:")


def test_render_page_includes_general_about_text() -> None:
    """The generated page explains the purpose and hidden configuration block."""
    page = generator.render_page(
        sample_wiki_data(),
        platforms=[],
        topics=[],
        issues=[],
        issues_refreshed=True,
    )
    assert "## About this page" in page
    assert "pydaikin-wiki-data" in page
    assert "Platform contributors" in page


def test_main_skips_output_on_total_forum_outage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Total Discourse outage leaves the page untouched and returns exit code 2."""
    wiki_path = make_wiki_page(tmp_path)
    original = wiki_path.read_text(encoding="utf-8")
    output_path = tmp_path / "output.md"

    monkeypatch.setattr(generator, "fetch_topic", fail_fetch)
    monkeypatch.setattr(generator.time, "sleep", lambda _: None)
    monkeypatch.setattr(generator, "collect_platforms", lambda _config: [])
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "generate_community_wiki.py",
            "--wiki",
            str(wiki_path),
            "--output",
            str(output_path),
        ],
    )

    assert generator.main() == generator.EXIT_FORUM_OUTAGE
    assert not output_path.exists()
    assert wiki_path.read_text(encoding="utf-8") == original
