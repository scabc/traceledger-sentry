"""End-to-end tests: real sentry-sdk spans, schema, metrics, before/after."""

from __future__ import annotations

import json

from agent_app.metrics import compare_metrics

VALID_ROLES = {"user", "assistant", "tool", "system"}
VALID_PART_TYPES = {"text", "reasoning", "tool_call", "tool_call_response"}


def _by_op(spans, op):
    return [s for s in spans if s["attributes"].get("gen_ai.operation.name") == op]


def _root(spans):
    roots = [s for s in spans if s.get("is_segment")]
    assert len(roots) == 1
    return roots[0]


def test_capture_files_and_notice(both_runs):
    for scenario, run in both_runs.items():
        assert run.trace_path.exists()
        doc = json.loads(run.trace_path.read_text(encoding="utf-8"))
        assert doc["schema"] == "traceledger.trace_capture.v2"
        assert doc["scenario"] == scenario
        assert "NOT a Sentry UI screenshot" in doc["notice"]
        assert doc["sentry_sdk_version"].startswith("3.")
        assert doc["spans"], "expected captured spans"


def test_span_tree_and_conversation_correlation(both_runs):
    for scenario, run in both_runs.items():
        spans = run.capture["spans"]
        root = _root(spans)
        trace_ids = {s["trace_id"] for s in spans}
        assert len(trace_ids) == 1
        assert root["attributes"]["gen_ai.conversation.id"] == run.capture["conversation_id"]
        for s in spans:
            assert s["attributes"]["gen_ai.conversation.id"] == run.capture["conversation_id"]
        for s in spans:
            if s is root:
                continue
            assert s["parent_span_id"] == root["span_id"], s["name"]
            assert s["trace_id"] == root["trace_id"]


def test_gen_ai_schema_on_agent_and_chat_spans(both_runs):
    for scenario, run in both_runs.items():
        spans = run.capture["spans"]
        root = _root(spans)

        a = root["attributes"]
        assert root["name"] == "invoke_agent TraceLedger"
        assert a["sentry.op"] == "gen_ai.invoke_agent"
        assert a["gen_ai.operation.name"] == "invoke_agent"
        assert a["gen_ai.agent.name"] == "TraceLedger"
        assert a["gen_ai.pipeline.name"] == "traceledger-citation-check"
        assert json.loads(a["gen_ai.input.messages"])
        out_msgs = json.loads(a["gen_ai.output.messages"])
        assert out_msgs[0]["role"] == "assistant"
        assert "traceledger.verdicts" in a and json.loads(a["traceledger.verdicts"])
        assert a["traceledger.scenario"] == scenario

        chats = _by_op(spans, "chat")
        assert len(chats) == run.metrics["chat_calls"] >= 3
        for span in chats:
            c = span["attributes"]
            assert c["sentry.op"] == "gen_ai.chat"
            assert c["gen_ai.operation.name"] == "chat"
            assert c["gen_ai.provider.name"] == "openai"
            assert c["gen_ai.request.model"] == "gpt-4o-mini"
            assert c["gen_ai.response.model"]
            assert c["gen_ai.agent.name"] == "TraceLedger"
            assert c["gen_ai.system_instructions"]
            tool_defs = json.loads(c["gen_ai.tool.definitions"])
            assert tool_defs[0]["name"] == "web_fetch"
            json.loads(c["gen_ai.response.finish_reasons"])

            in_msgs = json.loads(c["gen_ai.input.messages"])
            assert isinstance(in_msgs, list) and in_msgs
            for msg in in_msgs:
                assert msg["role"] in VALID_ROLES
                assert isinstance(msg["parts"], list) and msg["parts"]
                for part in msg["parts"]:
                    assert part["type"] in VALID_PART_TYPES
                    if part["type"] == "tool_call":
                        assert part["id"] and part["name"]
                        assert isinstance(part["arguments"], dict)
                    if part["type"] == "tool_call_response":
                        assert part["id"] and "content" in part

            out_msgs = json.loads(c["gen_ai.output.messages"])
            assert out_msgs[0]["role"] == "assistant"
            assert any(p["type"] in {"text", "tool_call"} for p in out_msgs[0]["parts"])

            tin = c["gen_ai.usage.input_tokens"]
            tout = c["gen_ai.usage.output_tokens"]
            assert isinstance(tin, int) and tin > 0
            assert isinstance(tout, int) and tout > 0
            assert c["gen_ai.usage.total_tokens"] == tin + tout
            assert c["traceledger.cost.total_usd"] > 0
            assert abs(
                c["traceledger.cost.total_usd"]
                - (c["traceledger.cost.input_usd"] + c["traceledger.cost.output_usd"])
            ) < 1e-9


def test_gen_ai_schema_on_tool_spans(both_runs):
    for scenario, run in both_runs.items():
        spans = run.capture["spans"]
        tools = _by_op(spans, "execute_tool")
        assert len(tools) == run.metrics["tool_calls"]
        for span in tools:
            t = span["attributes"]
            assert t["sentry.op"] == "gen_ai.execute_tool"
            assert t["gen_ai.operation.name"] == "execute_tool"
            assert t["gen_ai.agent.name"] == "TraceLedger"
            assert t["gen_ai.tool.name"] == "web_fetch"
            assert t["gen_ai.tool.description"]
            json.loads(t["gen_ai.tool.call.arguments"])
            assert isinstance(t["gen_ai.tool.call.result"], str) and t["gen_ai.tool.call.result"]
            assert t["url.full"]
            assert isinstance(t["http.response.status_code"], int)
            assert isinstance(t["traceledger.http.attempts"], int)
            assert isinstance(t["traceledger.cache.hit"], bool)
            if span["status"] == "error":
                assert t["error.type"]
                assert t["sentry.status.message"]

        errors = [s for s in tools if s["status"] == "error"]
        assert len(errors) == run.metrics["failed_tool_calls"]
        for span in errors:
            if scenario == "fixed":
                assert span["attributes"]["error.type"] == "http_404"
                assert span["attributes"]["traceledger.error.kind"] == "not_found"
                result = json.loads(span["attributes"]["gen_ai.tool.call.result"])
                assert result["ok"] is False
                assert result["error"]["retryable"] is False
            else:
                assert span["attributes"]["error.type"] == "ToolExecutionError"


def test_buggy_context_grows_with_full_pages(both_runs):
    buggy_spans = both_runs["buggy"].capture["spans"]
    fixed_spans = both_runs["fixed"].capture["spans"]

    buggy_chats = sorted(_by_op(buggy_spans, "chat"), key=lambda s: s["start_offset_ms"])
    fixed_chats = sorted(_by_op(fixed_spans, "chat"), key=lambda s: s["start_offset_ms"])

    buggy_last_inputs = json.loads(buggy_chats[-1]["attributes"]["gen_ai.input.messages"])
    fixed_last_inputs = json.loads(fixed_chats[-1]["attributes"]["gen_ai.input.messages"])

    buggy_tool_msgs = [m for m in buggy_last_inputs if m["role"] == "tool"]
    fixed_tool_msgs = [m for m in fixed_last_inputs if m["role"] == "tool"]
    assert len(buggy_tool_msgs) == 10  # 4 + 3 + 3 tool calls replayed in full every turn
    assert len(fixed_tool_msgs) == 6

    # the buggy transcript carries the whole raw report page twice
    buggy_text = json.dumps(buggy_last_inputs)
    assert buggy_text.count("Appendix G") >= 2
    # the fixed transcript carries only the focus passages
    fixed_text = json.dumps(fixed_last_inputs)
    assert "Appendix G" not in fixed_text

    assert buggy_chats[-1]["attributes"]["gen_ai.usage.input_tokens"] > 5000
    assert fixed_chats[-1]["attributes"]["gen_ai.usage.input_tokens"] < 3000


def test_before_after_metrics(both_runs):
    buggy = both_runs["buggy"].metrics
    fixed = both_runs["fixed"].metrics

    assert buggy["turns"] == 4 and fixed["turns"] == 3
    assert buggy["chat_calls"] == 4 and fixed["chat_calls"] == 3
    assert buggy["tool_calls"] == 10 and fixed["tool_calls"] == 6
    assert buggy["failed_tool_calls"] == 3 and fixed["failed_tool_calls"] == 1
    assert buggy["http_attempts"] == 18 and fixed["http_attempts"] == 7
    assert buggy["retry_attempts"] == 8 and fixed["retry_attempts"] == 2
    assert buggy["cache_hits"] == 0 and fixed["cache_hits"] == 1
    assert buggy["duplicate_fetches"] == 5 and fixed["duplicate_fetches"] == 0
    assert buggy["claims_correct"] == 3 and fixed["claims_correct"] == 6
    assert buggy["citations"] == 2 and fixed["citations"] == 4

    assert fixed["input_tokens"] < buggy["input_tokens"] / 5
    assert fixed["total_tokens"] < buggy["total_tokens"] / 4
    assert fixed["estimated_cost_total_usd"] < buggy["estimated_cost_total_usd"]
    assert fixed["latency_ms"] < buggy["latency_ms"]

    assert buggy["verdicts"]["C3"] == "supported"  # overconfident from partial page
    assert fixed["verdicts"] == {
        "C1": "supported",
        "C2": "supported",
        "C3": "unsupported",
        "C4": "unavailable",
        "C5": "supported",
        "C6": "contradicted",
    }

    comp = compare_metrics(buggy, fixed)
    row = comp["by_key"]["input_tokens"]
    assert row["delta_pct"] is not None and row["delta_pct"] < -80
    assert comp["by_key"]["duplicate_fetches"]["delta_pct"] == -100.0


def test_metrics_match_span_attributes(both_runs):
    for run in both_runs.values():
        spans = run.capture["spans"]
        chats = _by_op(spans, "chat")
        tools = _by_op(spans, "execute_tool")
        m = run.metrics
        assert m["input_tokens"] == sum(
            s["attributes"]["gen_ai.usage.input_tokens"] for s in chats
        )
        assert m["output_tokens"] == sum(
            s["attributes"]["gen_ai.usage.output_tokens"] for s in chats
        )
        assert m["http_attempts"] == sum(
            s["attributes"]["traceledger.http.attempts"] for s in tools
        )
        assert m["latency_ms"] == _root(spans)["duration_ms"]
        assert len(m["tokens_by_turn"]) == len(chats)
