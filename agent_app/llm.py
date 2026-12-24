"""Model clients for TraceLedger.

* :class:`SimulatedLLM` — offline, deterministic scripted turns with a fixed
  latency model (zero API cost, no network).
* :class:`LiveLLMClient` — optional OpenAI-compatible ``/chat/completions``
  client using only the Python standard library (``urllib``), enabled with
  ``--mode live`` and ``OPENAI_API_KEY``.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .config import DEFAULT_MODEL, LATENCY_MODEL_MS
from .costs import estimate_tokens


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: Dict[str, Any]


@dataclass
class ModelResponse:
    text: str
    tool_calls: List[ToolCall]
    input_tokens: int
    output_tokens: int
    response_id: str
    response_model: str
    finish_reason: str
    latency_ms: float
    simulated: bool = False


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
    ) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required for --mode live")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout = timeout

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

        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = message.get("content") or ""
        tool_calls: List[ToolCall] = []
        for raw in message.get("tool_calls") or []:
            fn = raw.get("function") or {}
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

        usage = data.get("usage") or {}
        input_tokens = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        output_tokens = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)

        return ModelResponse(
            text=text,
            tool_calls=tool_calls,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            response_id=str(data.get("id") or f"chatcmpl-live-{turn + 1:02d}"),
            response_model=str(data.get("model") or self.model),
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
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                return json.loads(raw)
        except urllib.error.HTTPError as exc:  # pragma: no cover - network path
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise RuntimeError(f"LLM request failed with HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:  # pragma: no cover - network path
            raise RuntimeError(f"LLM request failed: {exc.reason}") from exc
