"""Configuration, pricing assumptions and the deterministic latency model.

Everything that could otherwise be a "magic number" in the BEFORE/AFTER
experiment lives here and is documented so a reader can audit the numbers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

APP_VERSION = "1.0.0"
AGENT_NAME = "TraceLedger"
PIPELINE_NAME = "traceledger-citation-check"
DEFAULT_PROVIDER = "openai"
DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_MAX_TURNS = 6  # safety stop for live mode when --scenario fixed has no budget

# ---------------------------------------------------------------------------
# Pricing assumptions (USD per 1M tokens)
# ---------------------------------------------------------------------------
# These are *assumed list prices* used to turn measured token counts into an
# estimated USD figure. They are NOT a quote from any provider and Sentry's
# own Model Cost widget uses its own pricing database (models.dev / OpenRouter).
# Edit this table if you want to use your provider's current rates.
PRICING_USD_PER_MILLION = {
    "gpt-4o-mini": {"input": 0.15, "output": 0.60},
}
DEFAULT_PRICING = {"input": 0.15, "output": 0.60}
PRICING_NOTE = (
    "Estimated list-price USD for measured token counts "
    "(assumption: gpt-4o-mini at $0.15 / 1M input tokens and $0.60 / 1M output "
    "tokens; not a provider quote)."
)


# ---------------------------------------------------------------------------
# Deterministic latency model for --mode simulated
# ---------------------------------------------------------------------------
# In simulated mode there is no network and no LLM API call. To make the
# before/after experiment meaningful (and the traces comparable run to run),
# each simulated operation sleeps for a deterministic amount of real time and
# the Sentry SDK measures that real wall-clock duration. The constants below
# are the whole model. ``--time-scale`` multiplies every sleep (1.0 = as
# listed, 0.0 = no sleep for fast tests).
LATENCY_MODEL_MS = {
    # LLM call: fixed overhead + prompt processing + output generation
    "llm_base_ms": 380.0,
    "llm_per_input_token_ms": 0.12,
    "llm_per_output_token_ms": 5.0,
    # web_fetch HTTP attempt: fixed overhead + body size
    "web_base_ms": 180.0,
    "web_per_kb_ms": 25.0,
    "web_cache_hit_ms": 1.5,
    # Retry waits
    "buggy_retry_sleep_ms": 300.0,   # buggy: fixed sleep, ignores Retry-After
    "fixed_backoff_base_ms": 120.0,  # fixed: exponential backoff when no Retry-After
}


# ---------------------------------------------------------------------------
# Agent profiles: the BEFORE (buggy) and AFTER (fixed) configurations
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AgentConfig:
    scenario: str

    # --- web_fetch tool ---------------------------------------------------
    normalize_urls: bool          # collapse host case / www / trailing slash / utm params / fragment
    cache_ttl_s: float            # 0 disables the response cache
    retry_mode: str               # "blind" (retry every non-200) | "transient_only" (429/5xx only)
    max_attempts: int             # HTTP attempts per web_fetch call
    compact_tool_result: bool     # return focus-relevant passages instead of the whole page
    classify_errors: bool         # structured, low-cardinality error kinds on tool spans

    # --- context & loop -----------------------------------------------------
    use_claim_ledger: bool        # planner works from an evidence ledger instead of a raw transcript
    max_turns: Optional[int]      # hard cap on model turns (None = no cap)
    token_budget: Optional[int]   # stop before another turn after summed tokens reach threshold (None = no cap)


BUGGY_CONFIG = AgentConfig(
    scenario="buggy",
    normalize_urls=False,
    cache_ttl_s=0.0,
    retry_mode="blind",
    max_attempts=3,
    compact_tool_result=False,
    classify_errors=False,
    use_claim_ledger=False,
    max_turns=None,
    token_budget=None,
)

FIXED_CONFIG = AgentConfig(
    scenario="fixed",
    normalize_urls=True,
    cache_ttl_s=300.0,
    retry_mode="transient_only",
    max_attempts=3,
    compact_tool_result=True,
    classify_errors=True,
    use_claim_ledger=True,
    max_turns=4,
    token_budget=8000,
)

PROFILES = {
    "buggy": BUGGY_CONFIG,
    "fixed": FIXED_CONFIG,
}

TRANSIENT_HTTP_STATUSES = (429, 500, 502, 503, 504)
