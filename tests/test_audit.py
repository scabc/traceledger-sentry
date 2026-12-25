import copy
import json
from pathlib import Path
import subprocess
import sys

from agent_app.audit import audit, compare
from agent_app.audit_cli import render_report

ROOT = Path(__file__).resolve().parents[1]

def fixture(name):
    return json.loads((ROOT/"traces"/f"{name}_spans.json").read_text())

def test_existing_demo_real_trace_and_gate():
    a,b = audit(fixture("buggy")),audit(fixture("fixed"))
    assert a["traces"][0]["summary"]["total_tokens"]==23667
    assert b["traces"][0]["summary"]["total_tokens"]==4592
    assert a["finding_counts"] == {"high":5,"medium":4,"info":3}
    assert b["finding_counts"] == {"info":1}
    assert compare(a,b)["status"]=="pass"
    assert compare(b,a)["status"]=="fail"

def test_otlp_preserves_trace_separation_and_missing_metrics():
    def span(trace, sid):
        return {"traceId":trace,"spanId":sid,"startTimeUnixNano":"1000000000","endTimeUnixNano":"1100000000","attributes":[{"key":"gen_ai.operation.name","value":{"stringValue":"chat"}},{"key":"gen_ai.usage.input_tokens","value":{"intValue":"12"}}]}
    x={"resourceSpans":[{"scopeSpans":[{"spans":[span("a"*32,"b"*16),span("c"*32,"d"*16)]}]}]}
    result=audit(x)
    assert len(result["traces"])==2
    for t in result["traces"]:
        assert t["summary"]["total_tokens"] is None
        assert t["summary"]["claims_total"] is None
        assert t["findings"][0]["rule"]=="missing-usage"

def test_raw_sentry_wrapped_attributes_and_secrets_not_exported():
    secret="<script>alert('abc')</script>"
    x={"items":[{"trace_id":"a"*32,"span_id":secret,"name":secret,"status":"error","start_timestamp":1,"end_timestamp":2,"attributes":{"gen_ai.operation.name":{"value":"execute_tool"},"gen_ai.tool.call.result":{"value":secret},"url.full":{"value":secret}}}]}
    r=audit(x)
    assert r["traces"][0]["summary"]["failed_tools"]==1
    assert secret not in json.dumps(r)
    assert secret not in render_report([r])

def test_no_duplicate_side_effect_or_unknown_request_identity():
    x={"spans":[{"trace_id":"a"*32,"span_id":str(i),"status":"ok","attributes":{"gen_ai.operation.name":"execute_tool","url.full":"https://example.com","http.request.method":"POST","tracledger.http.attempts":1}} for i in range(2)]}
    assert not audit(x)["traces"][0]["findings"]

def test_unknown_quality_gate_is_inconclusive():
    x={"spans":[{"span_id":"a"*16,"start_timestamp":1,"end_timestamp":2,"attributes":{"gen_ai.operation.name":"chat","gen_ai.usage.input_tokens":25,"gen_ai.usage.output_tokens":5,"gen_ai.cost.total_tokens":.001}}]}
    r=audit(x)
    assert compare(r,r)["status"]=="inconclusive"

def test_cli_roundtrip(tmp_path):
    dest=tmp_path/"audit.json"; html=tmp_path/"audit.html"
    cmd=[sys.executable,"-m","agent_app.audit_cli","compare",str(ROOT/"traces/buggy_spans.json"),str(ROOT/"traces/fixed_spans.json"),"--same-workload","--json-out",str(dest),"--html-out",str(html)]
    assert subprocess.run(cmd,cwd=ROOT).returncode==0
    assert json.loads(dest.read_text())["gate"]["status"]=="pass"
    assert "Regression gate" in html.read_text()
    assert subprocess.run(cmd[:3]+["compare",str(ROOT/"traces/fixed_spans.json"),str(ROOT/"traces/buggy_spans.json"),"--same-workload"],capture_output=True,cwd=ROOT).returncode==1

def test_malformed_input_fails_without_echoing_secret(tmp_path):
    bad=tmp_path/"invalid.json";bad.write_text('{"sensitive":"KEY-EXAMPLE"}')
    p=subprocess.run([sys.executable,"-m","agent_app.audit_cli","audit",str(bad)],capture_output=True,text=True,cwd=ROOT)
    assert p.returncode==2
    assert "KEY-EXAMPLE" not in p.stderr

def test_generic_explicit_request_key_supports_safe_duplicate_detection():
    x={"spans":[{"trace_id":"a"*32,"span_id":str(i),"status":"ok","attributes":{"gen_ai.operation.name":"execute_tool","traceledger.request.identity":"private-tenant+url","http.request.method":"GET","traceledger.http.attempts":1}} for i in range(2)]}
    r=audit(x)
    assert r["traces"][0]["findings"][0]["rule"]=="duplicate-read"
    assert "private-tenant" not in json.dumps(r)
