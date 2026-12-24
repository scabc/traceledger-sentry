"""Unit tests for token estimation, cost estimation and metric comparison."""

from __future__ import annotations

from agent_app.costs import estimate_cost_usd, estimate_tokens, pricing_for
from agent_app.metrics import compare_metrics, pct_change


def test_estimate_tokens_heuristic():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100
    assert estimate_tokens("a" * 401) == 101


def test_estimate_cost_usd_known_model():
    cost = estimate_cost_usd("gpt-4o-mini", 1_000_000, 1_000_000)
    assert cost["input_usd"] == 0.15
    assert cost["output_usd"] == 0.6
    assert cost["total_usd"] == 0.75
    assert cost["price_known"] is True


def test_versioned_and_unknown_model_pricing():
    price, known = pricing_for("gpt-4o-mini-2024-07-18")
    assert known and price["input"] == 0.15
    price, known = pricing_for("some-custom-model")
    assert known is False  # falls back to DEFAULT_PRICING
    cost = estimate_cost_usd("some-custom-model", 1000, 100)
    assert cost["price_known"] is False
    assert cost["total_usd"] > 0


def test_pct_change_and_comparison():
    assert pct_change(100, 50) == -50.0
    assert pct_change(0, 0) is None
    buggy = {
        "latency_ms": 1000.0, "input_tokens": 1000, "output_tokens": 100,
        "total_tokens": 1100, "estimated_cost_total_usd": 0.01,
        "tool_calls": 10, "failed_tool_calls": 3, "http_attempts": 18,
        "retry_attempts": 8, "duplicate_fetches": 5, "cache_hits": 0,
        "claims_correct": 3, "citations": 2,
    }
    fixed = dict(buggy, latency_ms=500.0, input_tokens=250, duplicate_fetches=0, cache_hits=1)
    comp = compare_metrics(buggy, fixed)
    assert comp["by_key"]["latency_ms"]["delta_pct"] == -50.0
    assert comp["by_key"]["input_tokens"]["delta_pct"] == -75.0
    assert comp["by_key"]["duplicate_fetches"]["delta_pct"] == -100.0
    assert comp["by_key"]["cache_hits"]["delta_pct"] is None
