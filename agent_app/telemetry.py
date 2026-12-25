"""Canonical trace attributes and backward-compatible v1 reader aliases.

Writers emit only traceledger.*. Readers normalize legacy telemetry without
changing the archived source documents; canonical keys win even if zero/false.
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CAPTURE_SCHEMA = "traceledger.trace_capture.v2"
LEGACY_CAPTURE_SCHEMAS = frozenset({"tracledger.trace_capture.v1", "traceledger.trace_capture.v1"})
_COST_ALIASES = {
    "gen_ai.cost.input_tokens": "traceledger.cost.input_usd",
    "gen_ai.cost.output_tokens": "traceledger.cost.output_usd",
    "gen_ai.cost.total_tokens": "traceledger.cost.total_usd",
}

def canonical_attrs(attrs: Mapping[str, Any]) -> dict[str, Any]:
    out = dict(attrs)
    for key, value in attrs.items():
        target = "traceledger." + key[len("tracledger."):] if key.startswith("tracledger.") else _COST_ALIASES.get(key)
        if target:
            out.setdefault(target, value)
            out.pop(key, None)
    return out

def is_fixture_capture(schema: Any) -> bool:
    return isinstance(schema,str) and (schema == CAPTURE_SCHEMA or schema in LEGACY_CAPTURE_SCHEMAS)

def parse_bool(value: Any) -> bool | None:
    if isinstance(value,bool):
        return value
    if isinstance(value,str):
        normalized=value.strip().casefold()
        if normalized in {"true","1"}: return True
        if normalized in {"false","0"}: return False
    if type(value) in (int,float) and value in (0,1):
        return bool(value)
    return None

# Explicit Sentry failure statuses (not cancelled/unknown/unset, which are
# ambiguous or intentional). OTLP status code 2 denotes ERROR.
_ERROR_STATUSES = frozenset({
    "error", "unknown_error", "invalid_argument", "deadline_exceeded",
    "not_found", "already_exists", "permission_denied", "resource_exhausted",
    "failed_precondition", "aborted", "out_of_range", "unimplemented",
    "internal", "internal_error", "unavailable", "data_loss", "unauthenticated",
    "status_code_error",
})

def span_failed(status: Any, http_status: Any = None) -> bool:
    if isinstance(status,Mapping):
        status=status.get("code")
    if isinstance(status,str):
        if status.strip().casefold() in _ERROR_STATUSES or status.strip()=="2":
            return True
    elif type(status) is int and status==2:
        return True
    n = nonnegative_number(http_status)
    return n is not None and 400 <= n <= 599


def nonnegative_number(value: Any) -> float | None:
    import math
    if value is None or isinstance(value,bool):
        return None
    try:
        n=float(value)
    except (TypeError,ValueError,OverflowError):
        return None
    return n if math.isfinite(n) and n>=0 else None


def token_count(value: Any) -> int | None:
    """An explicitly reported non-negative integral count, including real 0."""
    if type(value) is int:
        return value if 0<=value<=2**53-1 else None
    n=nonnegative_number(value)
    return int(n) if n is not None and n.is_integer() and n<=2**53-1 else None


def usage_count(attrs: Mapping[str, Any], primary: str, alternative: str) -> int | None:
    # A canonical explicit 0 is not false/missing. If the primary field is
    # present but invalid, report unknown rather than guess from conflicting data.
    return token_count(attrs[primary] if primary in attrs else attrs.get(alternative))


def reported_cost(attrs: Mapping[str, Any], key: str) -> float | None:
    # Legacy captures have no price-known flag; keep their recorded estimate.
    if "traceledger.cost.price_known" in attrs and parse_bool(attrs.get("traceledger.cost.price_known")) is not True:
        return None
    return nonnegative_number(attrs.get(key))
