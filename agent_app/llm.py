"""Model clients for TraceLedger.

* :class:`SimulatedLLM` — offline, deterministic scripted turns with a fixed
  latency model (zero API cost, no network).
* :class:`LiveLLMClient` — optional OpenAI-compatible ``/chat/completions``
  client using only the Python standard library (``urllib``), enabled with
  ``--mode live`` and ``OPENAI_API_KEY``.
"""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Protocol
from urllib.parse import urlsplit
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

from .config import DEFAULT_MODEL, LATENCY_MODEL_MS
from .costs import estimate_tokens
from .telemetry import usage_count


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class ModelResponse:
    text: str
    tool_calls: List[ToolCall]
    input_tokens: int | None
    output_tokens: int | None
    response_id: str
    response_model: str
    finish_reason: str
    latency_ms: float
    simulated: bool = False
    response_model_reported: bool = True


class LLMClient(Protocol):
    @property
    def is_simulated(self) -> bool: ...
    def chat(self, system: str, messages: List[dict], tools: List[dict], turn: int) -> ModelResponse: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Do not send provider authorization to a redirected origin."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _valid_base_url(url: str) -> str:
    if not isinstance(url,str) or any(ch.isspace() or ord(ch)<32 for ch in url):
        raise ValueError("base_url must be an absolute HTTP(S) URL")
    try:
        parts=urlsplit(url)
        if parts.scheme not in ("http","https") or not parts.hostname or parts.username is not None or parts.password is not None or parts.query or parts.fragment:
            raise ValueError
        _=parts.port
    except ValueError:
        raise ValueError("base_url must have HTTP(S) scheme and host, without credentials, query or fragment") from None
    return url.rstrip("/")


def _retry_delay(headers, attempt: int, cap: float) -> float | None:
    """Respect Retry-After as a minimum, not a value we may shorten.

    Return None when the server-required wait exceeds our retry budget.
    Invalid/missing headers fall back to bounded local exponential delay.
    """
    default=0.25 * (2 ** (attempt-1))
    raw=headers.get("Retry-After") if headers else None
    if raw is None or not str(raw).strip():
        return min(cap,default)
    try:
        delay=float(raw)
        if math.isnan(delay) or delay<0:
            return min(cap,default)
    except (TypeError,ValueError):
        try:
            when=parsedate_to_datetime(raw)
            if when.tzinfo is None: when=when.replace(tzinfo=timezone.utc)
            delay=max(0.0,(when-datetime.now(timezone.utc)).total_seconds())
        except (TypeError,ValueError,OverflowError):
            return min(cap,default)
    if delay>cap:
        return None
    return max(0.0,delay)


def compact_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def build_assistant_message(
    text: str, tool_calls: List[ToolCall]
) -> Dict[str, Any]:
    """Internal (OpenAI-style) assistant message stored in the transcript."""
    msg: Dict[str, Any] = {"role": "assistant", "content": text or ""}
    if tool_calls:
        msg["tool_calls"] = [
            {
                "id": tc.id,
                "type": "function",
                "function": {
                    "name": tc.name,
                    "arguments": compact_json(tc.arguments),
                },
            }
            for tc in tool_calls
        ]
    return msg


class SimulatedLLM:
    """Deterministic scripted model with a fixed latency model."""

    is_simulated = True

    def __init__(
        self,
        script: Callable[[int, List[dict]], Any],
        scenario: str,
        model: str = DEFAULT_MODEL,
        time_scale: float = 1.0,
    ) -> None:
        self.script = script
        self.scenario = scenario
        self.model = model
        self.time_scale = time_scale

    def chat(
        self,
        system: str,
        messages: List[dict],
        tools: List[dict],
        turn: int,
    ) -> ModelResponse:
        started = time.perf_counter()
        scripted = self.script(turn, messages)

        tool_calls = [
            ToolCall(
                id=f"call_{self.scenario}_{turn + 1:02d}_{idx + 1:02d}",
                name=name,
                arguments=dict(args),
            )
            for idx, (name, args) in enumerate(scripted.tool_calls)
        ]

        prompt_blob = compact_json({"system": system, "messages": messages, "tools": tools})
        input_tokens = estimate_tokens(prompt_blob)
        out_msg = build_assistant_message(scripted.text, tool_calls)
        output_tokens = estimate_tokens(compact_json(out_msg))

        delay_ms = (
            LATENCY_MODEL_MS["llm_base_ms"]
            + input_tokens * LATENCY_MODEL_MS["llm_per_input_token_ms"]
            + output_tokens * LATENCY_MODEL_MS["llm_per_output_token_ms"]
        )
        if self.time_scale > 0 and delay_ms > 0:
            time.sleep((delay_ms / 1000.0) * self.time_scale)

        return ModelResponse(
            text=scripted.text,
            tool_calls=tool_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            response_id=f"chatcmpl-sim-{self.scenario}-{turn + 1:02d}",
            response_model=self.model,
            finish_reason="tool_calls" if tool_calls else "stop",
            latency_ms=(time.perf_counter() - started) * 1000.0,
            simulated=True,
        )


class LiveLLMClient:
    """Minimal OpenAI-compatible ``/chat/completions`` client (stdlib only)."""

    is_simulated = False

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://api.openai.com/v1",
        model: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        max_attempts: int = 3,
        max_response_bytes: int = 4 * 1024 * 1024,
        max_retry_delay_s: float = 5.0,
    ) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required for --mode live")
        self.api_key = api_key
        self.base_url = _valid_base_url(base_url)
        self.model = model
        if type(timeout) not in (float,int) or not math.isfinite(timeout) or not 0<timeout<=300:
            raise ValueError("timeout must be finite and between 0 and 300 seconds")
        if type(max_attempts) is not int or not 1 <= max_attempts <= 5:
            raise ValueError("max_attempts must be between 1 and 5")
        if type(max_response_bytes) is not int or not 1 <= max_response_bytes <= 32*1024*1024:
            raise ValueError("max_response_bytes must be between 1 and 32 MiB")
        if type(max_retry_delay_s) not in (float,int) or not math.isfinite(max_retry_delay_s) or not 0 <= max_retry_delay_s <= 30:
            raise ValueError("max_retry_delay_s must be between 0 and 30 seconds")
        self.timeout = timeout
        self.max_attempts=max_attempts
        self.max_response_bytes=max_response_bytes
        self.max_retry_delay_s=max_retry_delay_s
        self._opener=urllib.request.build_opener(_NoRedirect())

    def chat(
        self,
        system: str,
        messages: List[dict],
        tools: List[dict],
        turn: int,
    ) -> ModelResponse:
        started = time.perf_counter()
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}] + list(messages),
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": t["name"],
                        "description": t.get("description", ""),
                        "parameters": t.get("parameters", {"type": "object", "properties": {}}),
                    },
                }
                for t in tools
            ],
            "tool_choice": "auto",
            "temperature": 0,
        }
        data = self._post_json("/chat/completions", body)
        latency_ms = (time.perf_counter() - started) * 1000.0

        choices=data.get("choices")
        if not isinstance(choices,list) or not choices or not isinstance(choices[0],dict):
            raise RuntimeError("LLM response has missing or invalid choices")
        choice=choices[0]
        message=choice.get("message")
        if not isinstance(message,dict):
            raise RuntimeError("LLM response has missing or invalid message")
        content=message.get("content")
        if content is not None and not isinstance(content,str):
            raise RuntimeError("LLM message content must be text or null")
        text=content or ""
        raw_calls=message.get("tool_calls")
        if raw_calls is None: raw_calls=[]
        if not isinstance(raw_calls,list):
            raise RuntimeError("LLM response has invalid tool_calls")
        tool_calls: List[ToolCall] = []
        for raw in raw_calls:
            if not isinstance(raw,dict) or not isinstance(raw.get("function"),dict):
                raise RuntimeError("LLM response has invalid tool call function")
            fn=raw["function"]
            if not isinstance(fn.get("name"),str) or not fn["name"].strip():
                raise RuntimeError("LLM response has missing tool call name")
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                if not isinstance(args, dict):
                    args = {"value": args}
            except (TypeError, ValueError):
                args = {"_raw": str(raw_args)}
            tool_calls.append(
                ToolCall(
                    id=str(raw.get("id") or f"call_live_{turn}_{len(tool_calls)}"),
                    name=str(fn.get("name") or ""),
                    arguments=args,
                )
            )

        if not text.strip() and not tool_calls:
            raise RuntimeError("LLM returned an empty assistant response")
        usage=data.get("usage")
        if not isinstance(usage,dict): usage={}
        input_tokens=usage_count(usage,"prompt_tokens","input_tokens")
        output_tokens=usage_count(usage,"completion_tokens","output_tokens")
        actual_model=data.get("model")
        reported=isinstance(actual_model,str) and bool(actual_model.strip())

        return ModelResponse(
            text=text,
            tool_calls=tool_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            response_id=str(data.get("id") or f"chatcmpl-live-{turn + 1:02d}"),
            response_model=actual_model if isinstance(actual_model,str) and actual_model.strip() else self.model,
            response_model_reported=reported,
            finish_reason=str(choice.get("finish_reason") or ("tool_calls" if tool_calls else "stop")),
            latency_ms=latency_ms,
            simulated=False,
        )

    def _post_json(self, path: str, payload: dict) -> dict:
        url = self.base_url + path
        request = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        for attempt in range(1,self.max_attempts+1):
            try:
                with self._opener.open(request, timeout=self.timeout) as response:
                    raw = response.read(self.max_response_bytes + 1)
                    if len(raw)>self.max_response_bytes:
                        raise RuntimeError("LLM response exceeded configured byte limit")
                    try:
                        data=json.loads(raw.decode("utf-8"))
                    except (UnicodeError,ValueError):
                        raise RuntimeError("LLM returned invalid JSON") from None
                    if not isinstance(data,dict):
                        raise RuntimeError("LLM response must be a JSON object")
                    return data
            except urllib.error.HTTPError as exc:
                code=exc.code
                # Discard provider body; error messages may contain API keys,
                # prompt contents or request URLs. Close without buffering.
                headers=exc.headers
                exc.close()
                if attempt<self.max_attempts and (code==429 or 500<=code<600):
                    delay=_retry_delay(headers,attempt,self.max_retry_delay_s)
                    if delay is None:
                        raise RuntimeError(f"LLM request failed with HTTP {code}: Retry-After exceeds retry wait budget") from None
                    time.sleep(delay)
                    continue
                raise RuntimeError(f"LLM request failed with HTTP {code} after {attempt} attempt(s)") from None
            except (urllib.error.URLError,TimeoutError,OSError):
                # Ambiguous transport failure may have completed a billable POST.
                # Do not automatically retry it or expose endpoint/error details.
                raise RuntimeError("LLM transport failed") from None
        raise RuntimeError("LLM retry budget exhausted")
