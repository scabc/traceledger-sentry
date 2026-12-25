"""The TraceLedger agent loop.

One loop implementation drives both profiles. What changes between the
buggy (BEFORE) and fixed (AFTER) runs is the :class:`AgentConfig` — retry
policy, cache, tool-result compaction, error classification and budgets —
plus the scripted planner that responds to what is in its context.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional

import sentry_sdk

from .claims import CLAIMS, DRAFT_MEMO, DRAFT_TITLE
from .config import (
    AGENT_NAME,
    DEFAULT_MAX_TURNS,
    DEFAULT_PROVIDER,
    PIPELINE_NAME,
    AgentConfig,
)
from .costs import estimate_cost_usd, pricing_for
from .llm import LLMClient, ModelResponse, ToolCall, build_assistant_message, compact_json
from .scripts_sim import buggy_final_state, fixed_final_state
from .tracing import response_to_sentry_output, to_sentry_messages
from .webtool import WebTool
from .verdict import assess_all_from_tool_messages, evidence_messages_for_outcome, render_fixed_report, summarize_verdicts

SYSTEM_PROMPT = (
    "You are TraceLedger, a citation-checking research agent. "
    "You are given a draft memo made of numbered claims; each claim cites one source URL. "
    "Verify every claim against its cited source using the web_fetch tool, then write a short report. "
    "Rules: cite only sources you actually fetched successfully; never treat a truncated or partial "
    "page as complete evidence; if a cited source is missing (for example HTTP 404), mark the claim as "
    "unavailable and do not invent evidence; give each claim one verdict: supported, contradicted, "
    "unsupported, or unavailable."
)


def build_user_message() -> str:
    lines = [f'Draft memo: "{DRAFT_TITLE}"', "", DRAFT_MEMO, ""]
    for claim in CLAIMS:
        lines.append(f"{claim.id}. {claim.text}")
        lines.append(f"   Cited source: {claim.cited_url}")
        lines.append("")
    return "\n".join(lines).strip()


@dataclass
class RunResult:
    scenario: str
    mode: str
    model: str
    conversation_id: str
    trace_id: str
    final_answer: str
    verdict_summary: dict
    finish_reason: str
    turns: int
    total_tokens: int | None
    capture_kind: str
    started_at: str
    ended_at: str
    duration_ms: float
    span_count: int = 0
    extra: dict = field(default_factory=dict)


class TraceLedgerAgent:
    def __init__(
        self,
        config: AgentConfig,
        web_tool: WebTool,
        llm: LLMClient,
        mode: str,
        model: str,
        provider: str = DEFAULT_PROVIDER,
    ) -> None:
        self.config = config
        self.web_tool = web_tool
        self.llm = llm
        self.mode = mode
        self.model = model
        self.provider = provider

    # ------------------------------------------------------------------ run

    def run(self, conversation_id: Optional[str] = None) -> RunResult:
        conversation_id = conversation_id or (
            f"traceledger-{self.config.scenario}-{uuid.uuid4().hex[:8]}"
        )
        system = SYSTEM_PROMPT
        user_content = build_user_message()
        messages: List[dict] = [{"role": "user", "content": user_content}]
        tool_defs = [self.web_tool.tool_definition(include_claim_id=self.mode == "live")]

        started_wall = time.time()
        started_at = datetime.now(timezone.utc).isoformat()
        total_tokens: int | None = 0
        turns = 0
        final_answer = ""
        verdict_summary: Dict[str, object] = {}
        finish_reason = "turn_budget"
        max_turns = self.config.max_turns if self.config.max_turns is not None else DEFAULT_MAX_TURNS
        live_evidence: List[dict] = []
        extra = {}

        input_messages_sentry = json.dumps(
            [{"role": "user", "parts": [{"type": "text", "content": user_content}]}],
            ensure_ascii=False,
        )

        root_attributes = {
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": AGENT_NAME,
            "gen_ai.pipeline.name": PIPELINE_NAME,
            "gen_ai.system_instructions": system,
            "gen_ai.tool.definitions": json.dumps(tool_defs, ensure_ascii=False),
            "gen_ai.input.messages": input_messages_sentry,
            "traceledger.scenario": self.config.scenario,
            "traceledger.mode": self.mode,
            "traceledger.model": self.model,
            "traceledger.max_turns": max_turns,
            **({"traceledger.token_budget": self.config.token_budget} if self.config.token_budget is not None else {}),
        }

        with sentry_sdk.new_scope() as scope:
            # Each run is its own trace and its own conversation: reset the
            # propagation context and attach the conversation id on the scope.
            sentry_sdk.new_trace()
            scope.set_attribute("gen_ai.conversation.id", conversation_id)
            scope.set_user({"id": "traceledger-demo-user", "username": "traceledger-demo"})

            with sentry_sdk.start_span(
                name=f"invoke_agent {AGENT_NAME}", attributes=root_attributes
            ) as root_span:
                trace_id = root_span.trace_id or ""

                for turn in range(max_turns):
                    if self.config.token_budget is not None:
                        if total_tokens is None:
                            finish_reason = "usage_unknown"
                            break
                        if total_tokens >= self.config.token_budget:
                            finish_reason = "token_budget"
                            break

                    turns += 1
                    chat_attributes = {
                        "sentry.op": "gen_ai.chat",
                        "gen_ai.operation.name": "chat",
                        "gen_ai.provider.name": self.provider,
                        "gen_ai.request.model": self.model,
                        "gen_ai.agent.name": AGENT_NAME,
                        "gen_ai.request.temperature": 0.0,
                        "gen_ai.system_instructions": system,
                        "gen_ai.tool.definitions": json.dumps(tool_defs, ensure_ascii=False),
                        "gen_ai.input.messages": json.dumps(
                            to_sentry_messages(messages), ensure_ascii=False
                        ),
                        "traceledger.turn": turn + 1,
                    }

                    with sentry_sdk.start_span(
                        name=f"chat {self.model}", attributes=chat_attributes
                    ) as chat_span:
                        try:
                            response: ModelResponse = self.llm.chat(
                                system=system, messages=messages, tools=tool_defs, turn=turn
                            )
                        except RuntimeError:
                            if self.mode != "live":
                                raise
                            # Preserve the provider failure as a failed span and
                            # return an incomplete evidence report, not a false stop.
                            chat_span.status = "error"
                            chat_span.set_attribute("error.type", "model_response_error")
                            chat_span.set_attribute("traceledger.usage.complete", False)
                            total_tokens = None
                            finish_reason = "model_error"
                            break
                        self._finish_chat_span(chat_span, response, turn)

                    if total_tokens is not None and response.input_tokens is not None and response.output_tokens is not None:
                        total_tokens += response.input_tokens + response.output_tokens
                    else:
                        total_tokens = None
                    messages.append(build_assistant_message(response.text, response.tool_calls))

                    if response.tool_calls:
                        for tool_call in response.tool_calls:
                            content = self._execute_tool(tool_call, live_evidence if self.mode == "live" else None)
                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tool_call.id,
                                    "name": tool_call.name,
                                    "content": content,
                                }
                            )
                    else:
                        final_answer = response.text
                        finish_reason = "complete" if response.finish_reason == "stop" else "model_incomplete"
                        break

                if self.mode == "live":
                    # Never score the live model using the scripted baseline.
                    # The authoritative report derives from actual fetched evidence.
                    verdicts = assess_all_from_tool_messages(live_evidence)
                    verdict_summary = summarize_verdicts(verdicts)
                    extra["model_answer"] = final_answer
                    final_answer = render_fixed_report(verdicts, self.config.scenario)
                    if finish_reason == "complete" and "unverified" in verdict_summary["verdicts"].values():
                        finish_reason = "incomplete_evidence"
                elif self.config.scenario == "buggy":
                    verdict_summary = buggy_final_state()
                else:
                    verdict_summary = fixed_final_state(messages)
                    if not final_answer:
                        final_answer = render_fixed_report(assess_all_from_tool_messages(messages))

                if finish_reason == "model_error":
                    root_span.status = "error"
                self._finish_root_span(
                    root_span,
                    final_answer=final_answer,
                    finish_reason=finish_reason,
                    turns=turns,
                    total_tokens=total_tokens,
                    verdict_summary=verdict_summary,
                )

        ended_wall = time.time()
        return RunResult(
            scenario=self.config.scenario,
            mode=self.mode,
            model=self.model,
            conversation_id=conversation_id,
            trace_id=trace_id,
            final_answer=final_answer,
            verdict_summary=verdict_summary,
            finish_reason=finish_reason,
            turns=turns,
            total_tokens=total_tokens,
            capture_kind="",
            started_at=started_at,
            ended_at=datetime.now(timezone.utc).isoformat(),
            duration_ms=(ended_wall - started_wall) * 1000.0,
            extra=extra,
        )

    # ------------------------------------------------------------- span attrs

    def _finish_chat_span(self, span, response: ModelResponse, turn: int) -> None:
        # Use the reported response model, not the requested alias. An
        # unknown price or incomplete usage is not a zero-cost invocation.
        _, price_known = pricing_for(response.response_model)
        price_known = price_known and response.response_model_reported
        usage_complete = response.input_tokens is not None and response.output_tokens is not None
        span.set_attribute("gen_ai.response.id", response.response_id)
        span.set_attribute("gen_ai.response.model", response.response_model)
        span.set_attribute(
            "gen_ai.response.finish_reasons",
            json.dumps([response.finish_reason]),
        )
        span.set_attribute("gen_ai.response.streaming", False)
        span.set_attribute(
            "gen_ai.output.messages",
            json.dumps(response_to_sentry_output(response), ensure_ascii=False),
        )
        if response.input_tokens is not None:
            span.set_attribute("gen_ai.usage.input_tokens", response.input_tokens)
        if response.output_tokens is not None:
            span.set_attribute("gen_ai.usage.output_tokens", response.output_tokens)
        span.set_attribute("traceledger.usage.complete", usage_complete)
        span.set_attribute("traceledger.cost.price_known", price_known)
        if response.input_tokens is not None and response.output_tokens is not None:
            span.set_attribute("gen_ai.usage.total_tokens", response.input_tokens + response.output_tokens)
            if price_known:
                cost = estimate_cost_usd(response.response_model, response.input_tokens, response.output_tokens)
                span.set_attribute("traceledger.cost.input_usd", float(cost["input_usd"]))
                span.set_attribute("traceledger.cost.output_usd", float(cost["output_usd"]))
                span.set_attribute("traceledger.cost.total_usd", float(cost["total_usd"]))
        span.set_attribute("traceledger.turn", turn + 1)

    def _finish_root_span(
        self,
        span,
        final_answer: str,
        finish_reason: str,
        turns: int,
        total_tokens: int | None,
        verdict_summary: Dict[str, object],
    ) -> None:
        span.set_attribute(
            "gen_ai.output.messages",
            json.dumps(
                [
                    {
                        "role": "assistant",
                        "parts": [{"type": "text", "content": final_answer}],
                    }
                ],
                ensure_ascii=False,
            ),
        )
        span.set_attribute("traceledger.finish_reason", finish_reason)
        span.set_attribute("traceledger.turns", int(turns))
        span.set_attribute("traceledger.usage.complete", total_tokens is not None)
        if total_tokens is not None:
            span.set_attribute("traceledger.tokens.total", total_tokens)
        span.set_attribute("traceledger.claims.total", int(verdict_summary.get("total", 0)))
        span.set_attribute("traceledger.claims.correct", int(verdict_summary.get("correct", 0)))
        span.set_attribute("traceledger.citations", int(verdict_summary.get("citations", 0)))
        span.set_attribute(
            "traceledger.verdicts",
            json.dumps(verdict_summary.get("verdicts", {}), ensure_ascii=False),
        )

    def _execute_tool(self, tool_call: ToolCall, evidence_messages: Optional[List[dict]] = None) -> str:
        args = tool_call.arguments if isinstance(tool_call.arguments, dict) else {}
        compact = self.config.compact_tool_result

        attributes = {
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.agent.name": AGENT_NAME,
            "gen_ai.tool.name": tool_call.name,
            "gen_ai.tool.description": self.web_tool.description,
            "gen_ai.tool.call.arguments": json.dumps(args, ensure_ascii=False),
        }

        with sentry_sdk.start_span(
            name=f"execute_tool {tool_call.name}", attributes=attributes
        ) as span:
            if tool_call.name != self.web_tool.name:
                message = f"unknown tool: {tool_call.name}"
                result = json.dumps(
                    {"ok": False, "error": {"kind": "unknown_tool", "message": message}}
                )
                span.status = "error"
                span.set_attribute("error.type", "unknown_tool")
                span.set_attribute("sentry.status.message", message)
                span.set_attribute("gen_ai.tool.call.result", result)
                return result

            outcome = self.web_tool.fetch(args.get("url"), focus=args.get("focus"), claim_id=args.get("claim_id"))
            if evidence_messages is not None:
                evidence_messages.extend(evidence_messages_for_outcome(outcome))
            for key, value in outcome.span_attributes(compact).items():
                span.set_attribute(key, value)
            if not outcome.ok:
                span.status = "error"
            return outcome.agent_content(compact)
