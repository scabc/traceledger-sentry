"""Tests for the optional live OpenAI-compatible client using a local mock server."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from agent_app.agent import TraceLedgerAgent
from agent_app.claims import CLAIMS
from agent_app.config import FIXED_CONFIG
from agent_app.fixtures import FixtureBackend
from agent_app.llm import LiveLLMClient
from agent_app.webtool import WebTool


class _MockOpenAIServer:
    def __init__(self, responder):
        self.requests = []
        self.responder = responder
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                outer.requests.append(
                    {"path": self.path, "headers": dict(self.headers), "body": body}
                )
                payload = outer.responder(len(outer.requests) - 1, body)
                data = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}/v1"

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def _tool_call_response():
    return {
        "id": "chatcmpl-test-1",
        "model": "test-model-2026",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "web_fetch",
                                "arguments": json.dumps({"url": "https://example.test/page"}),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 123, "completion_tokens": 45, "total_tokens": 168},
    }


def _final_response(text="Final answer."):
    return {
        "id": "chatcmpl-test-2",
        "model": "test-model-2026",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": "stop",
            }
        ],
        "usage": {"prompt_tokens": 200, "completion_tokens": 30, "total_tokens": 230},
    }


def test_live_client_request_and_response_parsing():
    server = _MockOpenAIServer(lambda idx, body: _tool_call_response())
    try:
        client = LiveLLMClient(api_key="test-key", base_url=server.base_url, model="test-model")
        tools = [
            {
                "name": "web_fetch",
                "description": "Fetch a page",
                "parameters": {"type": "object", "properties": {"url": {"type": "string"}}},
            }
        ]
        resp = client.chat(
            system="You are a test.",
            messages=[{"role": "user", "content": "hi"}],
            tools=tools,
            turn=0,
        )
        assert resp.text == ""
        assert len(resp.tool_calls) == 1
        assert resp.tool_calls[0].name == "web_fetch"
        assert resp.tool_calls[0].arguments == {"url": "https://example.test/page"}
        assert resp.input_tokens == 123 and resp.output_tokens == 45
        assert resp.finish_reason == "tool_calls"
        assert resp.response_id == "chatcmpl-test-1"
        assert resp.response_model == "test-model-2026"

        sent = server.requests[0]
        assert sent["path"] == "/v1/chat/completions"
        assert sent["headers"]["Authorization"] == "Bearer test-key"
        assert sent["body"]["model"] == "test-model"
        assert sent["body"]["messages"][0] == {"role": "system", "content": "You are a test."}
        assert sent["body"]["tools"][0]["type"] == "function"
        assert sent["body"]["tools"][0]["function"]["name"] == "web_fetch"
    finally:
        server.close()


def test_live_mode_agent_loop_end_to_end():
    def responder(idx, body):
        has_tool_result = any(m.get("role") == "tool" for m in body["messages"])
        if has_tool_result:
            return _final_response("C1 verified with citation.")
        return _tool_call_response_fetch_c1()

    server = _MockOpenAIServer(responder)
    try:
        llm = LiveLLMClient(api_key="test-key", base_url=server.base_url, model="test-model")
        backend = FixtureBackend()
        web_tool = WebTool(backend, FIXED_CONFIG, time_scale=0.0)
        agent = TraceLedgerAgent(
            config=FIXED_CONFIG,
            web_tool=web_tool,
            llm=llm,
            mode="live",
            model="test-model",
        )
        result = agent.run(conversation_id="pytest-live-agent-1")
        assert result.extra["model_answer"] == "C1 verified with citation."
        assert "C1 — SUPPORTED" in result.final_answer
        assert "C2 — NOT CHECKED" in result.final_answer
        assert result.verdict_summary["correct"] == 1
        assert result.finish_reason == "incomplete_evidence"
        assert result.turns == 2
        assert len(server.requests) == 2
        # turn 2 request carried the fetch result message back to the model
        second = server.requests[1]["body"]["messages"]
        assert any(m.get("role") == "tool" for m in second)
    finally:
        server.close()


def _tool_call_response_fetch_c1():
    return {
        "id": "chatcmpl-live-1",
        "model": "test-model-2026",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_live_1",
                            "type": "function",
                            "function": {
                                "name": "web_fetch",
                                "arguments": json.dumps(
                                    {"url": CLAIMS[0].cited_url, "focus": CLAIMS[0].text}
                                ),
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
    }

def test_live_explicit_claim_id_with_shared_source_and_paraphrased_focus():
    def responder(idx, body):
        if idx:
            return _final_response("Two citations checked.")
        response=_tool_call_response()
        calls=[]
        for i in range(2):
            calls.append({"id":f"claim_{i}","type":"function","function":{"name":"web_fetch","arguments":json.dumps({"url":CLAIMS[i].cited_url,"claim_id":CLAIMS[i].id,"focus":"a model paraphrase"})}})
        response["choices"][0]["message"]["tool_calls"]=calls
        return response
    server=_MockOpenAIServer(responder)
    try:
        client=LiveLLMClient(api_key="test-key",base_url=server.base_url,model="test-model")
        agent=TraceLedgerAgent(config=FIXED_CONFIG,web_tool=WebTool(FixtureBackend(),FIXED_CONFIG,time_scale=0),llm=client,mode="live",model="test-model")
        result=agent.run(conversation_id="pytest-live-shared-url")
        assert result.verdict_summary["correct"]==2
        assert result.verdict_summary["verdicts"]["C1"]=="supported"
        assert result.verdict_summary["verdicts"]["C2"]=="supported"
        assert "claim_id" in server.requests[0]["body"]["tools"][0]["function"]["parameters"]["properties"]
    finally:
        server.close()
