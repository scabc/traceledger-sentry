"""Sentry Agent Tracing setup and local trace capture for TraceLedger.

The instrumentation is the real ``sentry-sdk`` 3.x Agent Tracing schema
(``gen_ai.invoke_agent`` / ``gen_ai.chat`` / ``gen_ai.execute_tool`` spans,
``gen_ai.usage.*`` token attributes, ``gen_ai.conversation.id`` on the scope).

Transport behaviour:

* ``SENTRY_DSN`` unset -> a custom ``LocalCaptureTransport`` receives the real
  SDK envelopes and records every span to JSON locally (no network at all).
* ``SENTRY_DSN`` set   -> ``TeeTransport`` records the same spans locally AND
  forwards the unmodified SDK envelopes to Sentry through the SDK's own
  ``HttpTransport``, so the run shows up in Dashboards -> AI Agents, the AI
  Spans view and Conversations.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional

import sentry_sdk
from sentry_sdk.transport import HttpTransport, Transport

from .config import APP_VERSION


# ---------------------------------------------------------------------------
# Internal message transcript -> Sentry AI span message format
# ---------------------------------------------------------------------------

def _arguments_to_obj(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return {"_raw": raw}
    return {}


def to_sentry_messages(messages: List[dict]) -> List[dict]:
    """Convert the internal OpenAI-style transcript to Sentry's message format.

    Sentry expects ``{"role": ..., "parts": [{"type": "text" | "tool_call" |
    "tool_call_response", ...}]}`` objects; see the Agent Tracing manual
    instrumentation docs for ``gen_ai.input.messages``.
    """
    out: List[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "user":
            out.append(
                {"role": "user", "parts": [{"type": "text", "content": m.get("content") or ""}]}
            )
        elif role == "assistant":
            parts: List[dict] = []
            content = m.get("content") or ""
            if content:
                parts.append({"type": "text", "content": content})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                parts.append(
                    {
                        "type": "tool_call",
                        "id": tc.get("id"),
                        "name": fn.get("name"),
                        "arguments": _arguments_to_obj(fn.get("arguments")),
                    }
                )
            out.append({"role": "assistant", "parts": parts})
        elif role == "tool":
            out.append(
                {
                    "role": "tool",
                    "parts": [
                        {
                            "type": "tool_call_response",
                            "id": m.get("tool_call_id"),
                            "name": m.get("name") or "web_fetch",
                            "content": m.get("content") or "",
                        }
                    ],
                }
            )
    return out


def response_to_sentry_output(response: Any) -> List[dict]:
    """Convert a :class:`ModelResponse` into ``gen_ai.output.messages``."""
    parts: List[dict] = []
    if response.text:
        parts.append({"type": "text", "content": response.text})
    for tc in response.tool_calls:
        parts.append(
            {
                "type": "tool_call",
                "id": tc.id,
                "name": tc.name,
                "arguments": tc.arguments,
            }
        )
    return [{"role": "assistant", "parts": parts}]


# ---------------------------------------------------------------------------
# Trace recorder & transports
# ---------------------------------------------------------------------------

class TraceRecorder:
    """Thread-safe in-memory collector of envelopes captured from sentry-sdk."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.envelope_count = 0
        self.spans: List[dict] = []
        self.other_items: List[dict] = []

    def record_envelope(self, envelope: Any) -> None:
        with self._lock:
            self.envelope_count += 1
            for item in envelope.items:
                try:
                    item_type = item.headers.get("type")
                    payload = item.payload.json
                except Exception:  # pragma: no cover - defensive
                    continue
                if item_type == "span" and isinstance(payload, dict):
                    for span in payload.get("items", []):
                        self.spans.append(span)
                else:
                    safe_payload = payload if isinstance(payload, (dict, list, str)) else str(payload)
                    self.other_items.append({"type": item_type, "payload": safe_payload})

    def reset(self) -> None:
        with self._lock:
            self.envelope_count = 0
            self.spans = []
            self.other_items = []

    def spans_for_conversation(self, conversation_id: str) -> List[dict]:
        with self._lock:
            return [
                s
                for s in self.spans
                if str(attr_value(s, "gen_ai.conversation.id")) == str(conversation_id)
            ]

    def spans_for_trace(self, trace_id: str) -> List[dict]:
        with self._lock:
            return [s for s in self.spans if s.get("trace_id") == trace_id]


def attr_value(span: dict, key: str) -> Any:
    """Read the unwrapped value of a serialized span attribute."""
    attrs = span.get("attributes") or {}
    raw = attrs.get(key)
    if isinstance(raw, dict) and "value" in raw:
        return raw["value"]
    return raw


class LocalCaptureTransport(Transport):
    """Transport that records real SDK envelopes to memory (no network)."""

    def __init__(self, recorder: TraceRecorder, options: Optional[dict] = None) -> None:
        super().__init__(options if options is not None else {"dsn": None})
        self.recorder = recorder

    def capture_envelope(self, envelope: Any) -> None:
        self.recorder.record_envelope(envelope)


class TeeTransport(Transport):
    """Record locally and forward, bound to a specific recorder instance."""

    def __init__(self, recorder: TraceRecorder, options: Optional[dict] = None) -> None:
        super().__init__(options)
        self.http = HttpTransport(options)
        self._recorder = recorder

    def capture_envelope(self, envelope: Any) -> None:
        try:
            if self._recorder is not None:
                self._recorder.record_envelope(envelope)
        finally:
            self.http.capture_envelope(envelope)

    def flush(self, timeout: float, callback: Optional[Any] = None) -> None:
        return self.http.flush(timeout, callback)

    def kill(self) -> None:
        self.http.kill()

    def is_healthy(self) -> bool:
        return self.http.is_healthy()

    def record_lost_event(self, reason: str, data_category: Optional[str] = None,
                          item: Optional[Any] = None, *, quantity: int = 1) -> None:
        self.http.record_lost_event(
            reason, data_category=data_category, item=item, quantity=quantity
        )


def make_tee_transport(recorder: TraceRecorder):
    """Create a transport class with a recorder bound in its own closure.

    Each Sentry SDK client can instantiate its own factory without sharing a
    mutable class attribute. Global SDK initialization itself remains global.
    """
    class BoundTeeTransport(TeeTransport):
        def __init__(self, options: Optional[dict] = None) -> None:
            super().__init__(recorder, options)
    return BoundTeeTransport


def init_tracing(
    recorder: TraceRecorder,
    mode: str = "simulated",
    dsn: Optional[str] = None,
    environment: Optional[str] = None,
    release: Optional[str] = None,
) -> str:
    """Initialise sentry-sdk with Agent Tracing and the capture transport.

    Returns a short description of the capture path used.
    """
    if dsn is None:
        dsn = (os.environ.get("SENTRY_DSN") or "").strip() or None

    common = dict(
        dsn=dsn,
        traces_sample_rate=1.0,
        release=release or f"traceledger@{APP_VERSION}",
        environment=environment or f"traceledger-{mode}",
        auto_enabling_integrations=False,
        default_integrations=False,
        data_collection={"gen_ai": {"inputs": True, "outputs": True}},
    )

    if dsn:
        sentry_sdk.init(transport=make_tee_transport(recorder), **common)
        return "local-capture + sentry-ingest (SENTRY_DSN set)"
    sentry_sdk.init(transport=LocalCaptureTransport(recorder), **common)
    return "local-capture only (SENTRY_DSN not set)"


def flush_tracing(timeout: float = 10.0) -> None:
    sentry_sdk.flush(timeout=timeout)
