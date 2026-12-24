"""Scripted model turns for ``--mode simulated``.

In simulated mode there is no LLM call: each turn is a deterministic,
human-readable payload (text + tool calls) that mirrors what a model would
emit for the given profile. The payloads are realistic enough that the
before/after story is driven by real differences in the agent (retry policy,
cache, context growth, error classification), not by hand-waved numbers.

* buggy script: a naive prompt with no claim ledger. It fetches every
  footnote URL (including two spellings of the same report), retries the
  failed legacy URL again on later turns, and re-fetches pages it cannot
  tell apart. Its final reply covers only what fits in its summary window.
* fixed script: a ledger-driven planner that fetches exactly one source per
  claim with the claim as ``focus`` (so the tool returns only relevant
  passages), and derives every verdict from the tool results in its context.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import List, Tuple

from .claims import CLAIMS
from .verdict import assess_all_from_tool_messages, render_fixed_report, summarize_verdicts


@dataclass
class ScriptedTurn:
    text: str = ""
    tool_calls: List[Tuple[str, dict]] = field(default_factory=list)


# ---------------------------------------------------------------------------
# BUGGY profile script
# ---------------------------------------------------------------------------

_BUGGY_FETCH_TURNS = [
    # turn 0 — fetch four footnote URLs straight from the draft
    [
        ("web_fetch", {"url": CLAIMS[0].cited_url}),
        ("web_fetch", {"url": CLAIMS[1].cited_url}),
        ("web_fetch", {"url": CLAIMS[2].cited_url}),
        ("web_fetch", {"url": CLAIMS[3].cited_url}),
    ],
    # turn 1 — the legacy URL failed, so retry it; also fetch the two remaining footnotes
    [
        ("web_fetch", {"url": CLAIMS[3].cited_url}),
        ("web_fetch", {"url": CLAIMS[4].cited_url}),
        ("web_fetch", {"url": CLAIMS[5].cited_url}),
    ],
    # turn 2 — still no luck with the legacy URL; retry again and re-fetch sources
    # with different URL spellings "to be safe"
    [
        ("web_fetch", {"url": CLAIMS[3].cited_url}),
        ("web_fetch", {"url": "https://research.fixture.dev/reports/agent-observability-2026#latency"}),
        ("web_fetch", {"url": "https://docs.fixture.dev/guides/caching-best-practices/"}),
    ],
]

# The buggy final answer: a static summary that reflects what the naive prompt
# produced — it treats the truncated preview page as complete evidence and
# runs out of context before the last two claims.
_BUGGY_FINAL_ANSWER = """TraceLedger report (buggy profile — summary from the context window)

1. In 2026, 62% of teams running agents in production have distributed tracing enabled — SUPPORTED. Sources: [1], [2]
2. The median production agent run makes 7.4 tool calls — SUPPORTED. Sources: [1], [2]
3. Caching tool responses cuts agent token spend by 40% — SUPPORTED. Source: [3]
4. Agent cost dashboards were introduced in 2024 — source unavailable: the fetch failed after 3 retries.
5. 18% of retried model API requests are triggered by HTTP 429 rate limits — NOT CHECKED in this pass (context summary limit).
6. Most teams say tool errors are their top debugging pain — NOT CHECKED in this pass (context summary limit).

Sources:
[1] http://www.research.fixture.dev/reports/agent-observability-2026/?utm_source=newsletter#latency
[2] https://research.fixture.dev/reports/agent-observability-2026/
[3] https://docs.fixture.dev/guides/caching-best-practices
"""


def _buggy_verdicts() -> List[dict]:
    return [
        {
            "claim_id": "C1",
            "verdict": "supported",
            "confidence": 0.7,
            "source": CLAIMS[0].cited_url,
            "cited_url": CLAIMS[0].cited_url,
            "reason": "Summary cites sources [1] and [2].",
            "evidence": "",
        },
        {
            "claim_id": "C2",
            "verdict": "supported",
            "confidence": 0.7,
            "source": CLAIMS[1].cited_url,
            "cited_url": CLAIMS[1].cited_url,
            "reason": "Summary cites sources [1] and [2].",
            "evidence": "",
        },
        {
            "claim_id": "C3",
            "verdict": "supported",  # overconfident: preview page is truncated and has no 40% figure
            "confidence": 0.7,
            "source": CLAIMS[2].cited_url,
            "cited_url": CLAIMS[2].cited_url,
            "reason": "Preview page mentions caching lowers token spend.",
            "evidence": "",
        },
        {
            "claim_id": "C4",
            "verdict": "unavailable",
            "confidence": 0.0,
            "source": None,
            "cited_url": CLAIMS[3].cited_url,
            "reason": "Fetch failed after 3 retries.",
            "evidence": "",
        },
        {
            "claim_id": "C5",
            "verdict": "unverified",
            "confidence": 0.0,
            "source": None,
            "cited_url": CLAIMS[4].cited_url,
            "reason": "Not checked — context summary limit.",
            "evidence": "",
        },
        {
            "claim_id": "C6",
            "verdict": "unverified",
            "confidence": 0.0,
            "source": None,
            "cited_url": CLAIMS[5].cited_url,
            "reason": "Not checked — context summary limit.",
            "evidence": "",
        },
    ]


def buggy_turn(turn: int, messages: List[dict]) -> ScriptedTurn:
    if turn < len(_BUGGY_FETCH_TURNS):
        calls = _BUGGY_FETCH_TURNS[turn]
        return ScriptedTurn(text="", tool_calls=list(calls))
    return ScriptedTurn(text=_BUGGY_FINAL_ANSWER, tool_calls=[])


def buggy_final_state() -> dict:
    return summarize_verdicts(_buggy_verdicts())


# ---------------------------------------------------------------------------
# FIXED profile script
# ---------------------------------------------------------------------------

def fixed_turn(turn: int, messages: List[dict]) -> ScriptedTurn:
    if turn == 0:
        calls = [
            ("web_fetch", {"url": CLAIMS[0].cited_url, "focus": CLAIMS[0].text}),
            ("web_fetch", {"url": CLAIMS[1].cited_url, "focus": CLAIMS[1].text}),
            ("web_fetch", {"url": CLAIMS[2].cited_url, "focus": CLAIMS[2].text}),
        ]
        return ScriptedTurn(text="", tool_calls=calls)
    if turn == 1:
        calls = [
            ("web_fetch", {"url": CLAIMS[3].cited_url, "focus": CLAIMS[3].text}),
            ("web_fetch", {"url": CLAIMS[4].cited_url, "focus": CLAIMS[4].text}),
            ("web_fetch", {"url": CLAIMS[5].cited_url, "focus": CLAIMS[5].text}),
        ]
        return ScriptedTurn(text="", tool_calls=calls)

    # turn 2+: final answer is derived from the tool results present in context
    verdicts = assess_all_from_tool_messages(messages)
    report = render_fixed_report(verdicts)
    return ScriptedTurn(text=report, tool_calls=[])


def fixed_final_state(messages: List[dict]) -> dict:
    verdicts = assess_all_from_tool_messages(messages)
    return summarize_verdicts(verdicts)


SCRIPTS = {
    "buggy": buggy_turn,
    "fixed": fixed_turn,
}
