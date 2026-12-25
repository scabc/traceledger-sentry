"""Regressions for out-of-order, wrong-source and incomplete live evidence."""

import json

import pytest

from agent_app.agent import TraceLedgerAgent
from agent_app.claims import CLAIMS, CLAIM_BY_ID
from agent_app.config import BUGGY_CONFIG, FIXED_CONFIG
from agent_app.fixtures import FixtureBackend, SOURCE_REPORT
from agent_app.llm import ModelResponse
from agent_app.verdict import assess_all_from_tool_messages, assess_claim
from agent_app.webtool import WebTool


def message(payload):
    return {"role": "tool", "name": "web_fetch", "content": json.dumps(payload)}


def outcome_message(tool, claim):
    return message(json.loads(tool.fetch(claim.cited_url, claim.text).agent_content(True)))


def verdicts(messages):
    return {v["claim_id"]: v for v in assess_all_from_tool_messages(messages)}


def test_out_of_order_evidence_never_uses_transcript_position():
    tool = WebTool(FixtureBackend(), FIXED_CONFIG, time_scale=0)
    messages = [outcome_message(tool, claim) for claim in reversed(CLAIMS)]
    actual = verdicts(messages)
    assert actual["C4"]["verdict"] == "unavailable"
    assert actual["C5"]["verdict"] == "supported"
    assert actual["C6"]["verdict"] == "contradicted"
    assert actual["C1"]["verdict"] == actual["C2"]["verdict"] == "supported"


def test_wrong_citation_cannot_support_claim_even_with_matching_terms():
    result = {"ok": True, "url": CLAIM_BY_ID["C5"].cited_url, "claim_id": "C1",
              "passages": ["62% of teams use distributed tracing."]}
    actual = verdicts([message(result)])
    assert all(v["verdict"] == "unverified" for v in actual.values())


def test_ambiguous_shared_url_without_focus_is_not_assigned_by_order():
    result = {"ok": True, "url": SOURCE_REPORT, "passages": ["62% distributed tracing"]}
    actual = verdicts([message(result)])
    assert actual["C1"]["verdict"] == actual["C2"]["verdict"] == "unverified"


def test_success_is_not_erased_by_later_failure_for_same_claim():
    tool = WebTool(FixtureBackend(), FIXED_CONFIG, time_scale=0)
    c = CLAIM_BY_ID["C5"]
    good = outcome_message(tool, c)
    failed = message({"ok": False, "url": c.cited_url, "claim_id": c.id,
                      "error": {"kind": "rate_limited"}})
    assert verdicts([good, failed])["C5"]["verdict"] == "supported"


@pytest.mark.parametrize("url,focus", [
    ("https://research.fixture.dev:bad/a", None),
    ("not-a-url", None),
    ("file:///etc/passwd", None),
    ("https://research.fixture.dev/a", 42),
])
def test_malformed_tool_arguments_fail_without_http_attempts(url, focus):
    tool = WebTool(FixtureBackend(), FIXED_CONFIG, time_scale=0)
    outcome = tool.fetch(url, focus)
    assert not outcome.ok and outcome.attempts == 0
    assert outcome.error_type == "invalid_arguments"
    assert outcome.error["retryable"] is False


def test_numeric_terms_are_not_substring_matches():
    c = CLAIM_BY_ID["C3"]
    result = {"ok": True, "url": c.cited_url, "passages": ["Token spend falls by 140%."]}
    assert assess_claim(c, result)["verdict"] == "unsupported"


@pytest.mark.parametrize("config", [BUGGY_CONFIG, FIXED_CONFIG])
def test_live_model_cannot_claim_success_without_tool_evidence(config):
    class Fake:
        def chat(self, **kwargs):
            return ModelResponse("All claims verified!", [], 10, 5, "fake", "mock", "stop", 0)

    agent = TraceLedgerAgent(config, WebTool(FixtureBackend(), config, time_scale=0), Fake(),
                             "live", "mock")
    result = agent.run()
    assert result.verdict_summary["correct"] == 0
    assert set(result.verdict_summary["verdicts"].values()) == {"unverified"}
    assert result.finish_reason == "incomplete_evidence"
    assert "All claims verified!" not in result.final_answer
    assert result.extra["model_answer"] == "All claims verified!"


def test_conflicting_requested_and_canonical_urls_are_rejected():
    payload = {"ok": True, "url": CLAIM_BY_ID["C5"].cited_url,
               "requested_url": CLAIM_BY_ID["C4"].cited_url,
               "passages": ["18% of HTTP 429 requests"], "claim_id": "C5"}
    assert verdicts([message(payload)])["C5"]["verdict"] == "unverified"
