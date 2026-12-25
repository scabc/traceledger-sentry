"""Bundled fixture web corpus for the TraceLedger demo.

The corpus is a fictional set of pages served by a local in-process "web"
(``FixtureBackend``). It reproduces behaviours a real research agent hits:

* a long, complete report page (``research.fixture.dev``) — 200 OK
* a truncated preview page (``docs.fixture.dev``) — 200 OK but PARTIAL
* a retired legacy page (``legacy.fixture.dev``) — permanent 404
* two API metric pages (``api.fixture.dev``) whose first attempt is a
  transient 429 (with Retry-After) or 503 and whose next attempt is 200.

The backend normalises the requested URL only for *lookup* (just like a real
web server resolves ``http://www.example.com/a/?utm=x#top`` and
``https://example.com/a`` to the same resource). Whether the client
normalises URLs for caching/deduplication is the agent's own choice — that is
exactly what differs between the buggy and fixed profiles.
"""

from __future__ import annotations

import re
from functools import lru_cache
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

# ---------------------------------------------------------------------------
# URL normalisation (shared by the fixed web_fetch tool and the metrics code)
# ---------------------------------------------------------------------------

_TRACKING_PARAM_PREFIXES = ("utm_",)
_TRACKING_PARAMS = {"ref", "fbclid", "gclid", "mc_cid", "mc_eid", "igshid"}


@lru_cache(maxsize=4096)
def _normalize_url_cached(url: str) -> str:
    """Return a canonical form of ``url`` for cache keys and dedupe checks.

    Rules: lowercase scheme and host, force https, drop a leading ``www.``,
    drop fragments, drop tracking parameters (utm_*, ref, fbclid, ...), sort
    the remaining query parameters, collapse repeated slashes in the path and
    strip a trailing slash (except for the root path).
    """
    raw = (url or "").strip()
    parts = urlsplit(raw)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise ValueError("expected absolute HTTP(S) URL")
    if parts.username is not None or parts.password is not None or any(ch.isspace() for ch in raw):
        raise ValueError("invalid URL credentials or whitespace")
    scheme = "https"
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    port = parts.port
    netloc = f"[{host}]" if ":" in host else host
    if port and port not in (80, 443):
        netloc = f"{netloc}:{port}"

    path = re.sub(r"/{2,}", "/", parts.path or "/")
    if path != "/":
        path = path.rstrip("/")
    if not path:
        path = "/"

    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not (k.lower() in _TRACKING_PARAMS or k.lower().startswith(_TRACKING_PARAM_PREFIXES))
    ]
    query_pairs.sort()
    query = urlencode(query_pairs)
    return urlunsplit((scheme, netloc, path, query, ""))


def normalize_url(url: str) -> str:
    """Normalize a URL for the known fictional fixture corpus.

    Avoid retaining arbitrary large URLs in the bounded cache. This is not a
    general network URL equivalence function.
    """
    if not isinstance(url, str):
        raise ValueError("expected URL string")
    if len(url) > 8192:
        raise ValueError("URL exceeds maximum length")
    return _normalize_url_cached(url)


def fixture_url_key(url: str) -> Optional[str]:
    """Only apply fixture equivalence to the four known fixture hosts."""
    try:
        host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
        if host not in {"research.fixture.dev", "docs.fixture.dev", "legacy.fixture.dev", "api.fixture.dev"}:
            return None
        return normalize_url(url)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Fixture page definitions
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FailureStep:
    """One scripted failure returned for an attempt before the page is served."""

    status: int
    body: str
    retry_after_ms: Optional[float] = None


@dataclass(frozen=True)
class FixturePage:
    url: str
    title: str
    body: str
    content_type: str = "text/html; charset=utf-8"
    truncated: bool = False
    failures: Tuple[FailureStep, ...] = ()
    permanent_status: Optional[int] = None


SOURCE_REPORT = "https://research.fixture.dev/reports/agent-observability-2026"
SOURCE_DOCS_CACHING = "https://docs.fixture.dev/guides/caching-best-practices"
SOURCE_LEGACY_COSTS = "https://legacy.fixture.dev/2024/agent-costs"
SOURCE_API_TOKEN_USAGE = "https://api.fixture.dev/metrics/token-usage"
SOURCE_API_TOOL_ERRORS = "https://api.fixture.dev/metrics/tool-errors"

_REPORT_BODY = """The 2026 State of Agent Observability
Fixture Research Cooperative — Report FR-2026-07
Published November 2026 · Fixture corpus, illustrative data only

Executive summary
This report summarizes a survey of 412 engineering teams that run AI agents in production. It covers tracing adoption, tool-call volume, retry behaviour, failure classification and cost visibility. The findings are drawn from a structured questionnaire, optional gateway telemetry and follow-up interviews with 24 platform teams. Where this report says "production", it means an agent that serves real users or real internal workflows at least weekly.

Methodology
We surveyed 412 teams between June and August 2026. Respondents were screened to confirm that they operated at least one agent in production. Telemetry was contributed voluntarily by teams in the pilot cohort, and all figures were reviewed by two independent analysts before publication. Survey questions were worded once and not changed mid-collection. The margin of error for the full sample is roughly plus or minus 4.5 percentage points at the 95% confidence level.

Key findings
1. Tracing adoption. Across 412 teams running agents in production, 62% report that they have distributed tracing enabled for agent runs. Adoption is highest among platform teams (74%) and lowest among solo builders (28%). Teams that trace agent runs are more likely to publish a written incident review after a failed run.
2. Tool-call volume. The median production agent run in our sample made 7.4 tool calls (interquartile range: 3 to 12). Runs that exceeded 20 tool calls were 3.1 times more likely to time out before producing an answer.
3. Retry behaviour. Teams that classify tool errors before retrying report 22% fewer failed runs. Most teams still retry every non-200 status with a fixed sleep, including statuses that are permanent by definition.
4. Cost visibility. Two thirds of teams estimate model cost from token totals on request logs rather than from per-span accounting, which makes it hard to attribute spend to a single tool loop.
5. Partial sources. One in five teams reports treating a truncated page as if it were complete, a failure mode that a citation check should catch.

Section 1 — How agents are deployed
Most production agents in the sample run inside an existing application process rather than as a standalone service. A typical agent loop plans a small number of steps, calls one or two tools per step, and stops when the model returns a final message. The most common tools are database lookups, ticket search, document retrieval and a generic web fetch. Fewer than half of the teams enforce a hard turn or token budget, and teams that do report fewer runaway sessions. Teams with a budget usually express it as a maximum number of model turns and a maximum number of total tokens per conversation.

Section 2 — What teams trace
Distributed tracing is the most common observability signal for agent runs, followed by structured logs and dashboards built from token counters. Teams that trace agent runs describe three benefits: they can see where a slow run spent its time, they can connect a failed tool call to the final answer it produced, and they can compare two configurations of the same agent on the same input. The remaining teams cite setup cost and privacy review as the main blockers.

Section 3 — Latency
Median end-to-end latency in the sample was strongly correlated with the number of model turns, not with the number of tools. Each additional model turn adds the cost of retransmitting the accumulated context. Teams that rewrite or compact context between turns report the largest latency wins, often by an order of magnitude on long sessions.

Section 4 — Retries and rate limits
Rate limits and transient server errors are common and should be retried with backoff. Permanent errors such as HTTP 404 are not transient and should not be retried. A fixed sleep between attempts is a poor substitute for a retry policy because it wastes time on permanent failures and does not use the server's Retry-After hint when one is present. The companion guide on caching and retries covers the recommended rules in more detail.

Section 5 — Tool reliability
Tool failures fall into a few buckets: bad arguments, missing resources, permission errors, timeouts and upstream outages. When every failure is reported as a single generic error class, dashboards cannot separate a permanent missing resource from an outage that will recover. Low-cardinality error codes let a team sort failures by kind and alert on the ones that are actionable.

Appendix A — Cost assumptions
Token counts in this report are derived from provider usage fields where available and from character-based estimates otherwise. Cost figures are list-price estimates and exclude cached-token discounts, batch pricing and negotiated rates. The report makes no recommendation about which provider to choose.

Appendix B — Glossary
Agent run: one invocation of an agent from task input to final answer. Turn: one model call. Tool call: one invocation of a tool requested by the model. Span: a timed unit of work with a name and attributes. Conversation: a sequence of AI spans sharing one conversation identifier. Trace: a tree of spans sharing one trace identifier.

Appendix C — Survey instrument
Respondents answered 38 questions across five sections: deployment, tracing, latency, reliability and cost. Likert items were converted to a 0-10 scale. Free-text answers were coded by two reviewers and disagreements were resolved by discussion. Teams could skip any question; percentages use the number of respondents who answered that question as the denominator.

Section 6 — Conversations and session grouping
Teams that group agent spans into conversations report that replaying a conversation is the fastest way to reproduce a bad answer. A conversation identifier shared by every model and tool span in a chat session lets a reviewer step through the exact messages, tool calls and tool results that produced the final reply. Teams without one fall back to grepping logs by request id, which usually fails when a run spans several background jobs.

Section 7 — What a good debugging story looks like
A good debugging story starts from a measurement, not from an opinion. The team captures a baseline trace, states what is wrong with it in numbers, changes one or two things, and captures the same scenario again. The most useful comparisons are latency, token totals, failed tool calls and repeated work. Teams that keep the scenario fixed between runs report that reviewers trust the result far more than an anecdote about a single slow session.

Section 8 — Context growth over turns
Every model turn in a typical loop retransmits the conversation so far. When tool results are pasted in full, context grows roughly linearly with the number of tool calls and can dominate the cost of a run. Several teams interviewed for this report said that trimming tool results to the passages relevant to the current question was the single easiest change they made. Others compacted the transcript into a structured ledger of open questions and answers.

Section 9 — Budgets and guardrails
A hard limit on turns and total tokens protects a service from a loop that never converges. Teams that enforce a budget generally set it a little above the p95 of a healthy run and log when a run stops because the budget is exhausted, so that an exhaustion event becomes a signal rather than a silent failure. Guardrails should be recorded on the trace itself, for example as an attribute on the root span, so that reviewers can tell a complete run from a truncated one.

Section 10 — Recommendations
Start by tracing one production-like run end to end. Name the model and tool spans consistently, record token usage on every model call, and attach a conversation identifier. Classify tool failures with a small fixed set of error kinds. Cache read-only tool results for a short time and normalise URLs before the cache lookup. Trim context between turns. Finally, re-run the same scenario before and after each change so that the improvement is visible in the traces.

Appendix D — Limitations
The sample skews toward teams that already have some observability practice, so adoption numbers should be read as an upper bound. Telemetry contributions are voluntary and therefore not a random sample. All data in this fixture report is illustrative and intended for software testing only.

Appendix E — Regional breakdown
Teams were grouped into four regions. Tracing adoption ranged from 54% to 68% across regions, and the differences were within the margin of error for each subgroup. Tool-call volume was stable across regions. No region differed from the full sample by more than six percentage points on any headline metric.

Appendix F — Survey wording
The tracing question read: does your team have distributed tracing enabled for agent runs in production? The tool-call question read: approximately how many tool calls does a typical production agent run make? The debugging-pain question asked respondents to select the single area that costs them the most debugging time from a list of five options.

Appendix G — Contacts
This is a fixture document served from the local TraceLedger corpus. It is not a real publication. For the exercise data only, contact the fixture desk at reports@research.fixture.dev.
"""

_CACHING_DOC_BODY = """Caching Best Practices for Agent Tools (Preview)
docs.fixture.dev/guides/caching-best-practices

PARTIAL CONTENT: This preview was truncated after Section 1. Sections 2 to 4, including the benchmark tables and the worked cost model, are not included in this page. Do not treat this page as complete.

Section 1 — What to cache, and what to retry
Tool results for read-only endpoints are good candidates for a short-lived cache. Teams that cache tool responses have reported lower token spend in early pilots, although the effect depends heavily on how often the same URL is requested within a session.

URL hygiene matters more than cache size: normalizing host case, trailing slashes, fragments and tracking parameters such as utm_* and ref before the cache lookup typically turns several seemingly different requests into one canonical entry.

Retry policy: HTTP 404 responses are permanent errors and must not be retried. Retry only HTTP 429 and 5xx responses, honor Retry-After when present, and cap attempts per call. Record a low-cardinality error kind on each failed tool span so dashboards can separate permanent misses from transient outages.

Trim what you send back to the model: return the few passages relevant to the current question instead of the whole page, and never re-send a page the model has already seen unless it is asked a new question about it.

[End of preview — Sections 2 to 4 omitted]
"""

_LEGACY_404_BODY = """404 Not Found
The retired legacy archive entry /2024/agent-costs is no longer available.
Legacy posts were removed during the 2025 archive migration. This is a permanent error; retrying will not return the page.
"""

_TOKEN_USAGE_BODY = """FIXTURE API /metrics/token-usage — report token-usage (2025)
Content-Type: text/plain
headline: Rate-limit retries in 2025

In 2025, 18% of retried model API requests were triggered by HTTP 429 rate limits.
The remaining retries followed HTTP 503 responses (11%) and network timeouts (5%).
Requests that honored Retry-After succeeded on the next attempt in 94% of cases.
Method: aggregated from 41 million model API requests routed through the fixture gateway.
Note: percentages are shares of all retried requests, not of all requests.
"""

_TOOL_ERRORS_BODY = """FIXTURE API /metrics/tool-errors — report tool-errors (2025)
Content-Type: text/plain
headline: How teams rank debugging pain

Only 31% of respondents named tool errors as their top debugging pain.
Latency (44%) and cost overruns (25%) ranked above tool errors in the same survey.
Tool failures were the least-reported concern in the survey.
Sample size: 980 respondents.
Note: this was a multiple choice question; percentages do not sum to 100.
"""


FIXTURE_PAGES: Dict[str, FixturePage] = {
    SOURCE_REPORT: FixturePage(
        url=SOURCE_REPORT,
        title="The 2026 State of Agent Observability",
        body=_REPORT_BODY,
    ),
    SOURCE_DOCS_CACHING: FixturePage(
        url=SOURCE_DOCS_CACHING,
        title="Caching Best Practices for Agent Tools (Preview)",
        body=_CACHING_DOC_BODY,
        truncated=True,
    ),
    SOURCE_LEGACY_COSTS: FixturePage(
        url=SOURCE_LEGACY_COSTS,
        title="404 Not Found",
        body=_LEGACY_404_BODY,
        permanent_status=404,
        content_type="text/plain; charset=utf-8",
    ),
    SOURCE_API_TOKEN_USAGE: FixturePage(
        url=SOURCE_API_TOKEN_USAGE,
        title="Report token-usage (2025)",
        body=_TOKEN_USAGE_BODY,
        content_type="text/plain; charset=utf-8",
        failures=(
            FailureStep(
                status=429,
                body="429 Too Many Requests: rate limit exceeded, retry after 150 ms",
                retry_after_ms=150.0,
            ),
        ),
    ),
    SOURCE_API_TOOL_ERRORS: FixturePage(
        url=SOURCE_API_TOOL_ERRORS,
        title="Report tool-errors (2025)",
        body=_TOOL_ERRORS_BODY,
        content_type="text/plain; charset=utf-8",
        failures=(
            FailureStep(
                status=503,
                body="503 Service Unavailable: fixture metrics backend is warming up",
            ),
        ),
    ),
}

FIXTURE_PAGES_BY_CANONICAL = {normalize_url(p.url): p for p in FIXTURE_PAGES.values()}


@dataclass
class FixtureReply:
    url: str
    status: int
    headers: Dict[str, str]
    body: str
    truncated: bool
    content_type: str
    retry_after_ms: Optional[float] = None


@dataclass
class FixtureBackend:
    """In-process fixture web server.

    Attempt counters are per-run state: call :meth:`reset` before each
    scenario so the 429/503 scripted failures replay identically.
    """

    pages_by_canonical: Dict[str, FixturePage] = field(
        default_factory=lambda: dict(FIXTURE_PAGES_BY_CANONICAL)
    )

    def __post_init__(self) -> None:
        self._attempts: Dict[str, int] = {}

    def reset(self) -> None:
        self._attempts.clear()

    def lookup(self, url: str) -> Optional[FixturePage]:
        return self.pages_by_canonical.get(normalize_url(url))

    def fetch(self, url: str) -> FixtureReply:
        page = self.lookup(url)
        if page is None:
            return FixtureReply(
                url=url,
                status=404,
                headers={},
                body=(
                    "404 Not Found\nNo fixture page is registered for this URL. "
                    "This is a permanent error; retrying will not return the page.\n"
                ),
                truncated=False,
                content_type="text/plain; charset=utf-8",
            )

        attempt_index = self._attempts.get(page.url, 0)
        self._attempts[page.url] = attempt_index + 1

        if page.permanent_status is not None:
            status = page.permanent_status
            body = page.body
            truncated = False
            content_type = page.content_type
            retry_after = None
            headers: Dict[str, str] = {"content-type": content_type}
            if status == 404:
                headers["x-fixture-error-kind"] = "permanent"
        elif attempt_index < len(page.failures):
            step = page.failures[attempt_index]
            status = step.status
            body = step.body
            truncated = False
            content_type = "text/plain; charset=utf-8"
            retry_after = step.retry_after_ms
            headers = {"content-type": content_type}
            if retry_after is not None:
                headers["retry-after"] = f"{retry_after / 1000:.3f}"
        else:
            status = 200
            body = page.body
            truncated = page.truncated
            content_type = page.content_type
            retry_after = None
            headers = {"content-type": content_type}
            if page.truncated:
                headers["x-fixture-truncated"] = "true"

        return FixtureReply(
            url=page.url,
            status=status,
            headers=headers,
            body=body,
            truncated=truncated,
            content_type=content_type,
            retry_after_ms=retry_after,
        )


# ---------------------------------------------------------------------------
# Focus-based passage extraction (used by the fixed web_fetch tool)
# ---------------------------------------------------------------------------

_STOPWORDS = {
    "the", "and", "for", "are", "but", "not", "you", "all", "any", "can",
    "had", "her", "was", "one", "our", "out", "has", "have", "that", "this",
    "with", "from", "they", "them", "their", "what", "when", "where", "which",
    "who", "will", "would", "there", "here", "into", "than", "then", "also",
    "been", "were", "does", "did", "doing", "about", "over", "under", "most",
    "more", "some", "such", "only", "very", "just", "its", "it's", "say",
    "says", "said", "make", "makes", "made", "by", "of", "in", "on", "to",
    "is", "as", "at", "be", "an", "or", "a", "it", "do", "if", "so", "we",
    "our", "us", "per", "via", "up", "no",
}


def _stem(word: str) -> str:
    w = word.lower()
    for suffix in ("ing", "ies", "es", "ed", "s", "e"):
        if len(w) > len(suffix) + 2 and w.endswith(suffix):
            return w[: -len(suffix)]
    return w


def _terms(text: str) -> set:
    words = re.findall(r"[A-Za-z0-9%][A-Za-z0-9%.\-]*", text.lower())
    out = set()
    for w in words:
        w = w.strip(".-")
        if not w or w in _STOPWORDS:
            continue
        if len(w) < 2:
            continue
        out.add(_stem(w))
    return out


def split_sentences(text: str) -> List[str]:
    """Split a document into candidate evidence sentences (line + punctuation aware)."""
    out: List[str] = []
    for line in text.splitlines():
        line = re.sub(r"\s+", " ", line).strip()
        if not line:
            continue
        parts = re.split(r"(?<=[.!?])\s+", line)
        out.extend(p.strip() for p in parts if p.strip())
    return out


@lru_cache(maxsize=128)
def _indexed_document(body: str) -> tuple[tuple[str, frozenset[str]], ...]:
    return tuple((s, frozenset(_terms(s))) for s in split_sentences(body))


def extract_passages(body: str, focus: Optional[str], max_passages: int = 2, max_chars: int = 600) -> List[str]:
    """Return the sentences of ``body`` most relevant to ``focus``.

    Deterministic keyword-overlap scoring: every sentence is scored by the
    number of distinct (stemmed) focus terms it contains, with exact numeric
    tokens (``62%``, ``7.4``) weighted double. The top ``max_passages``
    sentences with a positive score are returned in document order, capped at
    roughly ``max_chars`` characters in total.
    """
    if not body:
        return []
    indexed = _indexed_document(body) if len(body) <= 262144 else tuple((sent, frozenset(_terms(sent))) for sent in split_sentences(body))
    if not focus:
        return [sent for sent, _ in indexed[:max_passages]]

    focus_terms = _terms(focus)
    numeric = {t for t in focus_terms if any(ch.isdigit() for ch in t)}

    scored: List[Tuple[float, int, str]] = []
    for idx, (sent, sent_terms) in enumerate(indexed):
        shared = focus_terms & sent_terms
        if not shared:
            continue
        score = len(shared) + sum(1 for t in shared if t in numeric)
        scored.append((score, idx, sent))

    if not scored:
        return []
    scored.sort(key=lambda x: (-x[0], x[1]))
    best = scored[:max_passages]
    best.sort(key=lambda x: x[1])

    passages: List[str] = []
    used = 0
    for _, _, sent in best:
        if used + len(sent) > max_chars and passages:
            break
        if len(sent) > max_chars:
            sent = sent[: max_chars - 3].rstrip() + "..."
        passages.append(sent)
        used += len(sent)
    return passages
