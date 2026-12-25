"""Turn captured Sentry spans into the before/after numbers.

Everything in this module reads only the JSON capture written by
:mod:`agent_app.tracing` (real ``sentry-sdk`` span payloads), so the numbers
in the report and the charts are derived from the same data a reader can
inspect in ``traces/*.json``.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import sentry_sdk

from .fixtures import fixture_url_key
from .telemetry import CAPTURE_SCHEMA, canonical_attrs, parse_bool

CAPTURE_NOTICE = (
    "Local capture of real sentry-sdk 3.x Agent Tracing envelopes via a custom "
    "Transport. This is NOT a Sentry UI screenshot."
)


def _plain_attrs(span: dict) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, raw in (span.get("attributes") or {}).items():
        if isinstance(raw, dict) and "value" in raw:
            out[key] = raw["value"]
        else:
            out[key] = raw
    return canonical_attrs(out)


def build_capture(
    raw_spans: List[dict],
    *,
    scenario: str,
    mode: str,
    model: str,
    conversation_id: str,
    capture_transport: str,
    environment: str,
) -> dict:
    """Normalise raw SDK span payloads into the on-disk capture document."""
    spans: List[dict] = []
    for raw in raw_spans:
        attrs = _plain_attrs(raw)
        start = float(raw.get("start_timestamp") or 0.0)
        end = float(raw.get("end_timestamp") or start)
        spans.append(
            {
                "trace_id": raw.get("trace_id"),
                "span_id": raw.get("span_id"),
                "parent_span_id": raw.get("parent_span_id"),
                "name": raw.get("name"),
                "status": raw.get("status"),
                "is_segment": bool(raw.get("is_segment")),
                "start_timestamp": start,
                "end_timestamp": end,
                "duration_ms": round(max(0.0, (end - start) * 1000.0), 3),
                "attributes": attrs,
            }
        )
    spans.sort(key=lambda s: (s["start_timestamp"], s["span_id"] or ""))

    root_start = min((s["start_timestamp"] for s in spans), default=0.0)
    for s in spans:
        s["start_offset_ms"] = round((s["start_timestamp"] - root_start) * 1000.0, 3)

    trace_id = spans[0]["trace_id"] if spans else None
    doc = {
        "schema": CAPTURE_SCHEMA,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "sentry_sdk_version": getattr(sentry_sdk, "VERSION", "unknown"),
        "mode": mode,
        "scenario": scenario,
        "model": model,
        "conversation_id": conversation_id,
        "trace_id": trace_id,
        "environment": environment,
        "capture_transport": capture_transport,
        "notice": CAPTURE_NOTICE,
        "spans": spans,
    }
    doc["metrics"] = compute_metrics(doc)
    return doc


def compute_metrics(capture: dict) -> Dict[str, Any]:
    spans: List[dict] = capture.get("spans") or []
    root = next((s for s in spans if s.get("is_segment")), None)

    chats = [s for s in spans if s["attributes"].get("gen_ai.operation.name") == "chat"]
    tools = [s for s in spans if s["attributes"].get("gen_ai.operation.name") == "execute_tool"]
    tools_sorted = sorted(tools, key=lambda s: s["start_timestamp"])

    # ---- latency ----------------------------------------------------------
    if root is not None:
        latency_ms = float(root["duration_ms"])
    elif spans:
        latency_ms = round(
            (max(s["end_timestamp"] for s in spans) - min(s["start_timestamp"] for s in spans)) * 1000.0,
            3,
        )
    else:
        latency_ms = 0.0
    model_latency_ms = round(sum(float(s["duration_ms"]) for s in chats), 3)
    tool_latency_ms = round(sum(float(s["duration_ms"]) for s in tools), 3)

    # ---- tool calls, retries, duplicates ----------------------------------
    failed_tools = [s for s in tools_sorted if s.get("status") == "error"]
    error_types = Counter(
        str(s["attributes"].get("error.type") or "unknown") for s in failed_tools
    )

    http_attempts = 0
    retry_attempts = 0
    cache_hits = 0
    duplicate_fetches = 0
    seen_canonical: set = set()
    network_calls = 0
    tool_result_chars = 0
    max_tool_result_chars = 0

    for s in tools_sorted:
        attrs = canonical_attrs(s["attributes"])
        attempts = int(attrs.get("traceledger.http.attempts") or 0)
        http_attempts += attempts
        retry_attempts += max(0, attempts - 1)
        is_cache_hit = parse_bool(attrs.get("traceledger.cache.hit")) is True
        if is_cache_hit:
            cache_hits += 1
        elif attempts > 0:
            network_calls += 1
            url = str(attrs.get("url.full") or attrs.get("traceledger.url.canonical") or "")
            try:
                canonical = fixture_url_key(url) or url
            except (TypeError, ValueError):
                canonical = None
            if canonical:
                if canonical in seen_canonical:
                    duplicate_fetches += 1
                seen_canonical.add(canonical)
        result_str = attrs.get("gen_ai.tool.call.result")
        if isinstance(result_str, str):
            tool_result_chars += len(result_str)
            max_tool_result_chars = max(max_tool_result_chars, len(result_str))

    # ---- tokens & cost ----------------------------------------------------
    input_tokens = 0
    output_tokens = 0
    cost_input = 0.0
    cost_output = 0.0
    cost_total = 0.0
    tokens_by_turn: List[dict] = []
    chat_inputs: List[int] = []
    for s in sorted(chats, key=lambda x: x["start_timestamp"]):
        attrs = canonical_attrs(s["attributes"])
        tin = int(attrs.get("gen_ai.usage.input_tokens") or 0)
        tout = int(attrs.get("gen_ai.usage.output_tokens") or 0)
        input_tokens += tin
        output_tokens += tout
        chat_inputs.append(tin)
        cost_input += float(attrs.get("traceledger.cost.input_usd") or 0.0)
        cost_output += float(attrs.get("traceledger.cost.output_usd") or 0.0)
        cost_total += float(attrs.get("traceledger.cost.total_usd") or 0.0)
        tokens_by_turn.append(
            {
                "turn": int(attrs.get("traceledger.turn") or len(tokens_by_turn) + 1),
                "span_id": s.get("span_id"),
                "input_tokens": tin,
                "output_tokens": tout,
                "duration_ms": s.get("duration_ms"),
            }
        )

    # ---- claims / verdicts ------------------------------------------------
    root_attrs = canonical_attrs(root["attributes"]) if root else {}
    verdicts_raw = root_attrs.get("traceledger.verdicts") or "{}"
    try:
        verdicts = json.loads(verdicts_raw) if isinstance(verdicts_raw, str) else dict(verdicts_raw)
    except ValueError:
        verdicts = {}

    metrics: Dict[str, Any] = {
        "scenario": capture.get("scenario"),
        "mode": capture.get("mode"),
        "model": capture.get("model"),
        "conversation_id": capture.get("conversation_id"),
        "trace_id": capture.get("trace_id"),
        "span_count": len(spans),
        "chat_calls": len(chats),
        "tool_calls": len(tools),
        "failed_tool_calls": len(failed_tools),
        "tool_error_types": dict(error_types),
        "http_attempts": http_attempts,
        "retry_attempts": retry_attempts,
        "network_tool_calls": network_calls,
        "cache_hits": cache_hits,
        "duplicate_fetches": duplicate_fetches,
        "unique_urls_fetched": len(seen_canonical),
        "latency_ms": round(latency_ms, 3),
        "model_latency_ms": round(model_latency_ms, 3),
        "tool_latency_ms": round(tool_latency_ms, 3),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "max_chat_input_tokens": max(chat_inputs) if chat_inputs else 0,
        "tokens_by_turn": tokens_by_turn,
        "estimated_cost_input_usd": round(cost_input, 6),
        "estimated_cost_output_usd": round(cost_output, 6),
        "estimated_cost_total_usd": round(cost_total, 6),
        "estimated_cost_per_1000_runs_usd": round(cost_total * 1000.0, 4),
        "total_tool_result_chars": tool_result_chars,
        "max_tool_result_chars": max_tool_result_chars,
        "claims_total": int(root_attrs.get("traceledger.claims.total") or 0),
        "claims_correct": int(root_attrs.get("traceledger.claims.correct") or 0),
        "citations": int(root_attrs.get("traceledger.citations") or 0),
        "verdicts": verdicts,
        "turns": int(root_attrs.get("traceledger.turns") or 0),
        "finish_reason": root_attrs.get("traceledger.finish_reason"),
    }
    return metrics


# ---------------------------------------------------------------------------
# Before / after comparison
# ---------------------------------------------------------------------------

COMPARISON_KEYS = [
    ("latency_ms", "End-to-end latency", "ms", True),
    ("input_tokens", "Input tokens", "tokens", True),
    ("output_tokens", "Output tokens", "tokens", True),
    ("total_tokens", "Total tokens", "tokens", True),
    ("estimated_cost_total_usd", "Estimated cost", "USD", True),
    ("tool_calls", "Tool calls", "calls", True),
    ("failed_tool_calls", "Failed tool calls", "calls", True),
    ("http_attempts", "HTTP attempts", "attempts", True),
    ("retry_attempts", "Retry attempts", "attempts", True),
    ("duplicate_fetches", "Duplicate fetches", "calls", True),
    ("cache_hits", "Cache hits", "calls", False),
    ("claims_correct", "Correct verdicts", "of 6", False),
    ("citations", "Distinct sources cited", "sources", False),
]


def pct_change(before: float, after: float) -> Optional[float]:
    if before == 0:
        return None
    return round((after - before) / before * 100.0, 1)


def compare_metrics(buggy: Dict[str, Any], fixed: Dict[str, Any]) -> Dict[str, Any]:
    rows = []
    for key, label, unit, lower_is_better in COMPARISON_KEYS:
        before = buggy.get(key, 0)
        after = fixed.get(key, 0)
        rows.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "before": before,
                "after": after,
                "delta_pct": pct_change(float(before), float(after)),
                "delta_abs": round(float(after) - float(before), 9),
                "lower_is_better": lower_is_better,
                "changed": before != after,
            }
        )
    return {
        "scenario": {"before": "buggy", "after": "fixed"},
        "rows": rows,
        "by_key": {r["key"]: r for r in rows},
    }
