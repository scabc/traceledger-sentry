"""Token estimation and cost calculation.

Token counts in ``--mode simulated`` are estimates from the exact prompt and
response text using the common ~4-characters-per-token heuristic. In
``--mode live`` the provider's reported ``usage`` fields are used instead.
Cost figures are *estimated list-price USD* for the measured token counts, as
documented in :mod:`agent_app.config`.
"""

from __future__ import annotations

import math
import re
from typing import Dict, Tuple

from .config import DEFAULT_PRICING, PRICING_NOTE, PRICING_USD_PER_MILLION

TOKEN_ESTIMATOR_NOTE = (
    "Character-based token estimate (~4 characters per token) applied to the "
    "exact prompt/response text sent in simulated mode."
)


def estimate_tokens(text: str) -> int:
    """Estimate tokens with a documented ~4 characters/token heuristic."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 4.0))


def pricing_for(model: str) -> Tuple[Dict[str, float], bool]:
    """Return (price dict, is_known_model) for a model identifier."""
    if model in PRICING_USD_PER_MILLION:
        return PRICING_USD_PER_MILLION[model], True
    # allow versioned names such as gpt-4o-mini-2024-07-18 to match the base id
    for known, price in PRICING_USD_PER_MILLION.items():
        if re.fullmatch(re.escape(known)+r"-[0-9]{4}-[0-9]{2}-[0-9]{2}", model):
            return price, True
    return DEFAULT_PRICING, False


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int) -> Dict[str, float]:
    price, known = pricing_for(model)
    input_usd = round(input_tokens * price["input"] / 1_000_000.0, 6)
    output_usd = round(output_tokens * price["output"] / 1_000_000.0, 6)
    return {
        "input_usd": input_usd,
        "output_usd": output_usd,
        "total_usd": round(input_usd + output_usd, 6),
        "price_known": known,
    }


__all__ = [
    "estimate_tokens",
    "estimate_cost_usd",
    "pricing_for",
    "PRICING_NOTE",
    "TOKEN_ESTIMATOR_NOTE",
]
