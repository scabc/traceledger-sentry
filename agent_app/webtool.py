"""The ``web_fetch`` tool used by TraceLedger.

One class, two behaviours, switched by ``AgentConfig``:

* buggy profile  — no URL normalisation, no cache, blind retries on *any*
  non-200 status (including permanent 404s), generic error reporting, returns
  the whole raw page body to the model.
* fixed profile  — URL normalisation + TTL cache, retries only transient
  statuses (429 / 5xx) with exponential backoff and Retry-After support,
  fails fast on 404, structured error kinds, and returns only the passages
  relevant to the claim being checked.
"""

from __future__ import annotations

import json
import math
from copy import deepcopy
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .config import (
    LATENCY_MODEL_MS,
    TRANSIENT_HTTP_STATUSES,
    AgentConfig,
)
from .claims import CLAIM_BY_ID, claim_by_focus
from .fixtures import FixtureBackend, FixtureReply, extract_passages, normalize_url


@dataclass
class ToolOutcome:
    ok: bool
    requested_url: str
    canonical_url: str
    status: Optional[int]
    attempts: int
    cache_hit: bool
    truncated: bool
    latency_ms: float
    text: Optional[str] = None
    passages: List[str] = field(default_factory=list)
    content_chars: int = 0
    error: Optional[dict] = None
    error_type: Optional[str] = None          # low-cardinality value for span error.type
    claim_id: Optional[str] = None            # set when focus matches a claim from the memo

    # -- serialisation ------------------------------------------------------

    def agent_content(self, compact: bool) -> str:
        """The string handed back to the model as the tool result message."""
        if self.ok:
            if compact:
                payload = {
                    "ok": True,
                    "url": self.canonical_url,
                    "requested_url": self.requested_url,
                    "http_status": self.status,
                    "attempts": self.attempts,
                    "cache_hit": self.cache_hit,
                    "truncated_source": self.truncated,
                    "content_chars": self.content_chars,
                    "passages": self.passages,
                }
                if self.claim_id:
                    payload["claim_id"] = self.claim_id
                return json.dumps(payload, ensure_ascii=False)
            return json.dumps(
                {
                    "status": self.status,
                    "url": self.requested_url,
                    "body": self.text or "",
                },
                ensure_ascii=False,
            )

        if compact and self.error is not None:
            return json.dumps(
                {
                    "ok": False,
                    "url": self.canonical_url,
                    "requested_url": self.requested_url,
                    "http_status": self.status,
                    "attempts": self.attempts,
                    "error": self.error,
                },
                ensure_ascii=False,
            )
        # buggy profile: a plain, unclassified error string
        return self.error["message"] if self.error else "web_fetch failed"

    def span_attributes(self, compact: bool) -> Dict[str, object]:
        """Attributes placed on the ``execute_tool web_fetch`` span."""
        attrs: Dict[str, object] = {
            "url.full": self.requested_url,
            "http.request.method": "GET",
            "traceledger.cache.hit": self.cache_hit,
            "traceledger.http.attempts": self.attempts,
            "traceledger.url.canonical": self.canonical_url,
        }
        if self.status is not None:
            attrs["http.response.status_code"] = int(self.status)
        if self.claim_id:
            attrs["traceledger.claim.id"] = self.claim_id
        if self.ok:
            attrs["traceledger.source.truncated"] = bool(self.truncated)
        attrs["gen_ai.tool.call.result"] = self.agent_content(compact)
        if not self.ok and self.error_type:
            attrs["error.type"] = self.error_type
            attrs["sentry.status.message"] = (
                self.error["message"] if self.error else "web_fetch failed"
            )
            if self.error and self.error.get("kind"):
                attrs["traceledger.error.kind"] = self.error["kind"]
        return attrs


class WebTool:
    """``web_fetch`` tool backed by the bundled fixture corpus."""

    name = "web_fetch"
    description = (
        "Fetch a web page from the citation corpus and return its content. "
        "Arguments: url (required), focus (optional: the claim or question you "
        "want evidence for; returns the most relevant passages)."
    )

    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "URL to fetch"},
            "focus": {
                "type": "string",
                "description": "Optional claim/question used to select relevant passages",
            },
        },
        "required": ["url"],
    }

    def tool_definition(self, *, include_claim_id: bool = True) -> dict:
        parameters = deepcopy(self.parameters)
        if include_claim_id:
            parameters["properties"]["claim_id"] = {"type": "string", "enum": list(CLAIM_BY_ID), "description": "ID of the claim associated with this cited URL; preferred over rephrased focus."}
        return {
            "name": self.name,
            "description": self.description,
            "parameters": parameters,
        }

    def __init__(
        self,
        backend: FixtureBackend,
        config: AgentConfig,
        time_scale: float = 1.0,
    ) -> None:
        self.backend = backend
        self.config = config
        self.time_scale = time_scale
        # canonical_url -> (expires_at_monotonic, FixtureReply-like page)
        self._cache: Dict[str, Tuple[float, FixtureReply]] = {}

    # -- helpers -------------------------------------------------------------

    def _sleep_ms(self, ms: float) -> None:
        if self.time_scale > 0 and ms > 0:
            time.sleep((ms / 1000.0) * self.time_scale)

    def _bounded_delay(self, delay: float) -> float:
        if type(delay) not in (float, int) or (type(delay) is float and math.isnan(delay)):
            return 0.0
        return float(max(0.0, min(delay, self.config.max_retry_delay_ms)))

    def _canonical(self, url: str) -> str:
        return normalize_url(url) if self.config.normalize_urls else url

    def cache_size(self) -> int:
        return len(self._cache)

    # -- main entry point ----------------------------------------------------

    def fetch(self, url: str, focus: Optional[str] = None, claim_id: Optional[str] = None) -> ToolOutcome:
        try:
            if not isinstance(url, str) or not url:
                raise ValueError("missing or invalid 'url' argument")
            if focus is not None and not isinstance(focus, str):
                raise ValueError("'focus' must be a string")
            # Validate even in the deliberately naive fixture profile. URL
            # normalization still applies only to the fixed profile's cache.
            normalized = normalize_url(url)
            if claim_id is not None:
                if not isinstance(claim_id, str) or claim_id not in CLAIM_BY_ID:
                    raise ValueError("unknown or invalid claim_id")
                explicit = CLAIM_BY_ID[claim_id]
                if normalize_url(explicit.cited_url) != normalized:
                    raise ValueError("claim_id does not cite this URL")
                focus = explicit.text
            else:
                matched = claim_by_focus(focus)
                if matched is not None:
                    if normalize_url(matched.cited_url) != normalized:
                        raise ValueError("focus identifies a claim citing another URL")
                    focus = matched.text
        except (ValueError, TypeError) as exc:
            error = {"message": f"web_fetch failed: {exc}"}
            if self.config.classify_errors:
                error.update(kind="invalid_arguments", retryable=False)
            return ToolOutcome(
                ok=False, requested_url=str(url), canonical_url="", status=None,
                attempts=0, cache_hit=False, truncated=False, latency_ms=0.0,
                error=error,
                error_type="invalid_arguments" if self.config.classify_errors else "ToolExecutionError",
            )

        started = time.perf_counter()
        requested = url
        canonical = normalized if self.config.normalize_urls else url

        # 1. TTL cache lookup (fixed profile only: cache_ttl_s > 0)
        if self.config.cache_ttl_s > 0:
            entry = self._cache.get(canonical)
            if entry is not None and entry[0] > time.monotonic():
                cached = entry[1]
                self._sleep_ms(LATENCY_MODEL_MS["web_cache_hit_ms"])
                outcome = self._build_success(
                    requested, canonical, cached, attempts=0, cache_hit=True,
                    focus=focus, latency_ms=(time.perf_counter() - started) * 1000.0,
                )
                return outcome

        # 2. network path with the configured retry policy
        attempts = 0
        reply: Optional[FixtureReply] = None
        while attempts < self.config.max_attempts:
            attempts += 1
            reply = self.backend.fetch(canonical)
            size_kb = len(reply.body) / 1024.0
            self._sleep_ms(
                LATENCY_MODEL_MS["web_base_ms"]
                + size_kb * LATENCY_MODEL_MS["web_per_kb_ms"]
            )

            if 200 <= reply.status < 300:
                break

            if self.config.retry_mode == "transient_only":
                if reply.status not in TRANSIENT_HTTP_STATUSES:
                    break  # fail fast on permanent errors such as 404
                if attempts < self.config.max_attempts:
                    delay = reply.retry_after_ms
                    if delay is None:
                        delay = LATENCY_MODEL_MS["fixed_backoff_base_ms"] * (2 ** (attempts - 1))
                    self._sleep_ms(self._bounded_delay(delay))
            else:
                # blind retry: every non-200 is retried with a fixed sleep,
                # including permanent 404s, and Retry-After is ignored
                if attempts < self.config.max_attempts:
                    self._sleep_ms(self._bounded_delay(LATENCY_MODEL_MS["buggy_retry_sleep_ms"]))

        assert reply is not None
        latency_ms = (time.perf_counter() - started) * 1000.0

        if 200 <= reply.status < 300:
            if self.config.cache_ttl_s > 0:
                self._cache[canonical] = (time.monotonic() + self.config.cache_ttl_s, reply)
            return self._build_success(
                requested, canonical, reply, attempts=attempts, cache_hit=False,
                focus=focus, latency_ms=latency_ms,
            )

        return self._build_failure(
            requested, canonical, reply, attempts=attempts, latency_ms=latency_ms, focus=focus
        )

    # -- outcome builders ----------------------------------------------------

    def _build_success(
        self,
        requested: str,
        canonical: str,
        reply: FixtureReply,
        attempts: int,
        cache_hit: bool,
        focus: Optional[str],
        latency_ms: float,
    ) -> ToolOutcome:
        if self.config.compact_tool_result:
            passages = extract_passages(reply.body, focus)
            text = None
            matched_claim = claim_by_focus(focus)
            claim_id = matched_claim.id if matched_claim else None
        else:
            passages = []
            text = reply.body
            claim_id = None

        return ToolOutcome(
            ok=True,
            requested_url=requested,
            canonical_url=canonical,
            status=reply.status,
            attempts=attempts,
            cache_hit=cache_hit,
            truncated=reply.truncated,
            latency_ms=latency_ms,
            text=text,
            passages=passages,
            content_chars=len(reply.body),
            claim_id=claim_id,
        )

    def _build_failure(
        self,
        requested: str,
        canonical: str,
        reply: FixtureReply,
        attempts: int,
        latency_ms: float,
        focus: Optional[str] = None,
    ) -> ToolOutcome:
        status = reply.status
        if self.config.classify_errors:
            if status == 404:
                kind, retryable, error_type = "not_found", False, "http_404"
            elif status == 429:
                kind, retryable, error_type = "rate_limited", True, "http_429"
            elif 500 <= status < 600:
                kind, retryable, error_type = "server_error", True, "http_5xx"
            elif 400 <= status < 500:
                kind, retryable, error_type = "client_error", False, "http_4xx"
            else:
                kind, retryable, error_type = "network_error", True, "http_error"
            message = (
                f"HTTP {status} for {canonical} after {attempts} attempt(s) "
                f"[{kind}; {'retryable' if retryable else 'permanent, not retried'}]. "
                f"{reply.body.strip()[:200]}"
            )
            error = {
                "kind": kind,
                "retryable": retryable,
                "http_status": status,
                "attempts": attempts,
                "message": message,
            }
        else:
            error_type = "ToolExecutionError"
            message = (
                f"web_fetch failed after {attempts} attempts "
                f"(HTTP {status}): {reply.body.strip()[:160]}"
            )
            error = {"message": message, "http_status": status}

        matched_claim = claim_by_focus(focus)
        return ToolOutcome(
            ok=False,
            requested_url=requested,
            canonical_url=canonical,
            status=status,
            attempts=attempts,
            cache_hit=False,
            truncated=False,
            latency_ms=latency_ms,
            error=error,
            error_type=error_type,
            claim_id=matched_claim.id if matched_claim else None,
        )
