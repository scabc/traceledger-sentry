"""The draft memo TraceLedger fact-checks.

The memo is a fictional draft written against a fictional fixture corpus
(``*.fixture.dev``). Nothing here is a real-world claim about Sentry or any
real organisation; the corpus is bundled with the repo so the demo runs
offline, deterministically, and at zero cost.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata
from typing import Optional


@dataclass(frozen=True)
class Claim:
    id: str
    text: str
    # URL exactly as it appears in the draft memo's footnotes (some are messy:
    # http vs https, www, trailing slash, utm_* parameters, fragments).
    cited_url: str
    # Terms that must all appear in the retrieved evidence for a "supported" verdict.
    support_terms: tuple[str, ...] = ()
    # Terms that, if present, flip the verdict to "contradicted".
    contradict_terms: tuple[str, ...] = ()


DRAFT_TITLE = "Draft memo — The State of AI Agent Observability (2026)"

DRAFT_MEMO = (
    "Editor's draft, 6 claims. Each claim has one footnote link copied from the "
    "source page. Verify each claim against its cited source and flag anything "
    "that cannot be supported by the citation."
)

CLAIMS: tuple[Claim, ...] = (
    Claim(
        id="C1",
        text=(
            "In 2026, 62% of teams running agents in production have distributed "
            "tracing enabled."
        ),
        cited_url=(
            "http://www.research.fixture.dev/reports/agent-observability-2026/"
            "?utm_source=newsletter#latency"
        ),
        support_terms=("62%", "distributed tracing"),
    ),
    Claim(
        id="C2",
        text="The median production agent run makes 7.4 tool calls.",
        cited_url="https://research.fixture.dev/reports/agent-observability-2026/",
        support_terms=("7.4", "tool calls"),
    ),
    Claim(
        id="C3",
        text="Caching tool responses cuts agent token spend by 40%.",
        cited_url="https://docs.fixture.dev/guides/caching-best-practices",
        support_terms=("40%",),
    ),
    Claim(
        id="C4",
        text="Agent cost dashboards were introduced in 2024.",
        cited_url="https://legacy.fixture.dev/2024/agent-costs",
        support_terms=("2024", "cost dashboard"),
    ),
    Claim(
        id="C5",
        text=(
            "18% of retried model API requests are triggered by HTTP 429 "
            "rate limits."
        ),
        cited_url="https://api.fixture.dev/metrics/token-usage",
        support_terms=("18%", "http 429"),
    ),
    Claim(
        id="C6",
        text="Most teams say tool errors are their top debugging pain.",
        cited_url="https://api.fixture.dev/metrics/tool-errors",
        support_terms=("most teams", "top debugging pain"),
        contradict_terms=("only 31%",),
    ),
)

# Ground truth used only to score the final report (metrics + tests).
EXPECTED_VERDICTS = {
    "C1": "supported",
    "C2": "supported",
    "C3": "unsupported",
    "C4": "unavailable",
    "C5": "supported",
    "C6": "contradicted",
}

CLAIM_BY_ID = {c.id: c for c in CLAIMS}


def _focus_key(focus: str) -> str:
    # Normalize formatting only, not semantic paraphrases or numbers.
    normalized = unicodedata.normalize("NFKC", focus).casefold()
    normalized = re.sub(r"(?<!\d)\.(?!\d)|[^\w.%]+", " ", normalized)
    return " ".join(normalized.split()).strip(".")


def claim_by_focus(focus: Optional[str]) -> Optional[Claim]:
    """Return only an unambiguous claim after conservative normalization."""
    if not isinstance(focus, str) or not focus.strip():
        return None
    key = _focus_key(focus)
    matches = [c for c in CLAIMS if _focus_key(c.text) == key]
    return matches[0] if len(matches) == 1 else None
