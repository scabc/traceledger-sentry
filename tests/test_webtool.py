"""Unit tests for the web_fetch tool: URL normalisation, cache, retry policy."""

from __future__ import annotations

from agent_app.claims import CLAIMS, CLAIM_BY_ID
from agent_app.config import BUGGY_CONFIG, FIXED_CONFIG
from agent_app.fixtures import (
    SOURCE_API_TOOL_ERRORS,
    SOURCE_API_TOKEN_USAGE,
    SOURCE_DOCS_CACHING,
    SOURCE_LEGACY_COSTS,
    SOURCE_REPORT,
    FixtureBackend,
    normalize_url,
)
from agent_app.webtool import WebTool


def test_normalize_url_collapses_variants():
    variants = [
        "http://www.research.fixture.dev/reports/agent-observability-2026/?utm_source=newsletter#latency",
        "https://research.fixture.dev/reports/agent-observability-2026/",
        "https://www.research.fixture.dev/reports/agent-observability-2026#latency",
        "https://research.fixture.dev/reports//agent-observability-2026/?ref=digest&utm_medium=email",
    ]
    canon = {normalize_url(v) for v in variants}
    assert canon == {SOURCE_REPORT}


def test_fixed_cache_hit_and_transient_retry():
    backend = FixtureBackend()
    tool = WebTool(backend, FIXED_CONFIG, time_scale=0.0)

    first = tool.fetch(CLAIMS[0].cited_url, focus=CLAIMS[0].text)
    assert first.ok and not first.cache_hit and first.attempts == 1
    assert any("62%" in p for p in first.passages)
    assert first.claim_id == "C1"

    # same canonical page, different spelling -> served from the TTL cache
    second = tool.fetch(CLAIMS[1].cited_url, focus=CLAIMS[1].text)
    assert second.ok and second.cache_hit and second.attempts == 0
    assert any("7.4" in p for p in second.passages)
    assert second.claim_id == "C2"

    # permanent 404 -> fail fast, structured error, single attempt
    missing = tool.fetch(CLAIM_BY_ID["C4"].cited_url)
    assert not missing.ok and missing.attempts == 1
    assert missing.error_type == "http_404"
    assert missing.error["kind"] == "not_found"
    assert missing.error["retryable"] is False

    # 429 -> one retry, then 200
    limited = tool.fetch(CLAIM_BY_ID["C5"].cited_url, focus=CLAIM_BY_ID["C5"].text)
    assert limited.ok and limited.attempts == 2 and not limited.cache_hit
    assert any("18%" in p for p in limited.passages)

    # 503 -> one retry, then 200
    flaky = tool.fetch(CLAIM_BY_ID["C6"].cited_url, focus=CLAIM_BY_ID["C6"].text)
    assert flaky.ok and flaky.attempts == 2
    assert any("only 31%" in p.lower() for p in flaky.passages)


def test_fixed_partial_page_is_flagged_truncated():
    backend = FixtureBackend()
    tool = WebTool(backend, FIXED_CONFIG, time_scale=0.0)
    outcome = tool.fetch(SOURCE_DOCS_CACHING, focus=CLAIM_BY_ID["C3"].text)
    assert outcome.ok
    assert outcome.truncated is True
    joined = " ".join(outcome.passages).lower()
    assert "40%" not in joined  # the figure is not in the truncated preview


def test_buggy_blind_retry_on_permanent_404():
    backend = FixtureBackend()
    tool = WebTool(backend, BUGGY_CONFIG, time_scale=0.0)

    outcome = tool.fetch(SOURCE_LEGACY_COSTS)
    assert not outcome.ok
    assert outcome.attempts == 3  # blind retry: 3 attempts on a permanent 404
    assert outcome.error_type == "ToolExecutionError"
    assert "kind" not in outcome.error  # no structured classification

    # no URL normalisation and no cache -> two network calls for one canonical page
    a = tool.fetch(CLAIMS[0].cited_url)
    b = tool.fetch(CLAIMS[1].cited_url)
    assert a.ok and b.ok
    assert not a.cache_hit and not b.cache_hit
    assert a.attempts == 1 and b.attempts == 1
    assert tool.cache_size() == 0

    # transient errors are also retried (blindly) and succeed on attempt 2
    c = tool.fetch(SOURCE_API_TOKEN_USAGE)
    assert c.ok and c.attempts == 2
    d = tool.fetch(SOURCE_API_TOOL_ERRORS)
    assert d.ok and d.attempts == 2


def test_compact_result_is_smaller_than_full_page():
    backend = FixtureBackend()
    buggy_tool = WebTool(backend, BUGGY_CONFIG, time_scale=0.0)
    fixed_tool = WebTool(backend, FIXED_CONFIG, time_scale=0.0)

    full = buggy_tool.fetch(CLAIMS[0].cited_url)
    compact = fixed_tool.fetch(CLAIMS[0].cited_url, focus=CLAIMS[0].text)

    full_content = full.agent_content(compact=False)
    compact_content = compact.agent_content(compact=True)
    assert len(compact_content) < len(full_content) / 5
    assert "62%" in compact_content
    # the full-page payload carries the whole report body
    assert "Appendix G" in full_content
