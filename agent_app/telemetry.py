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
