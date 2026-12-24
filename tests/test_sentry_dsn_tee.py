"""Verify that a SENTRY_DSN makes the SDK transport also send spans to Sentry."""

from __future__ import annotations

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import sentry_sdk

from agent_app.runner import run_scenario
from agent_app.tracing import TraceRecorder, flush_tracing, init_tracing


class _MockIngest:
    def __init__(self):
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                outer.requests.append(
                    {"path": self.path, "headers": dict(self.headers), "body": body}
                )
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def test_dsn_set_sends_envelopes_via_sdk_http_transport(monkeypatch, tmp_path, tracer):
    server = _MockIngest()
    try:
        monkeypatch.setenv("SENTRY_DSN", f"http://public@127.0.0.1:{server.port}/1")
        recorder = TraceRecorder()
        capture_kind = init_tracing(recorder, mode="simulated")
        assert "sentry-ingest" in capture_kind

        run = run_scenario(
            "fixed",
            mode="simulated",
            model="gpt-4o-mini",
            time_scale=0.001,
            recorder=recorder,
            capture_transport=capture_kind,
            out_dir=Path(tmp_path),
            conversation_id="pytest-dsn-tee-1",
        )
        flush_tracing(timeout=10.0)
        deadline = time.time() + 5.0
        while not server.requests and time.time() < deadline:
            time.sleep(0.05)

        # local capture still worked
        assert len(run.capture["spans"]) == 10
        assert run.metrics["conversation_id"] == "pytest-dsn-tee-1"
        # and the SDK's HttpTransport posted at least one envelope to the DSN endpoint
        assert server.requests, "expected the SDK transport to POST an envelope"
        assert "/api/1/envelope/" in server.requests[0]["path"]
        assert server.requests[0]["headers"].get("Content-Type") == "application/x-sentry-envelope"
        assert len(server.requests[0]["body"]) > 100
    finally:
        client = sentry_sdk.get_client()
        try:
            client.close(timeout=2.0)
        except Exception:
            pass
        monkeypatch.delenv("SENTRY_DSN", raising=False)
        init_tracing(tracer, mode="simulated", dsn="")
        server.close()
