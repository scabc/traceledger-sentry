"""Regression coverage for P0/P1 audit and provider boundaries."""
from dataclasses import replace
from pathlib import Path
from io import BytesIO
import json
import urllib.error

import pytest

from agent_app.audit import audit, AuditInputError
from agent_app.audit_cli import main as audit_main
from agent_app.claims import CLAIMS, claim_by_focus
from agent_app.config import BUGGY_CONFIG, FIXED_CONFIG
from agent_app.fixtures import FixtureBackend, FixtureReply, normalize_url, _normalize_url_cached, _indexed_document, extract_passages
from agent_app.llm import LiveLLMClient
from agent_app.metrics import compute_metrics, compare_metrics, pct_change
from agent_app.telemetry import canonical_attrs, parse_bool
from agent_app.tracing import TraceRecorder, make_tee_transport
from agent_app.verdict import assess_all_from_tool_messages, evidence_messages_for_outcome
from agent_app.webtool import WebTool

ROOT=Path(__file__).resolve().parents[1]

def capture(name):
    return json.loads((ROOT/"traces"/f"{name}_spans.json").read_text())

def test_legacy_capture_aliases_preserve_benchmark():
    for name in ("buggy","fixed"):
        old=capture(name);recomputed=compute_metrics(old)
        for key in ("total_tokens","estimated_cost_total_usd","duplicate_fetches","claims_correct","finish_reason"):
            assert recomputed[key]==old["metrics"][key]
        renamed=json.loads(json.dumps(old))
        renamed["schema"]="traceledger.trace_capture.v2"
        for s in renamed["spans"]:s["attributes"]=canonical_attrs(s["attributes"])
        assert audit(old)==audit(renamed)
        assert compute_metrics(renamed)==recomputed

def test_alias_canonical_false_and_zero_take_precedence():
    a=canonical_attrs({"tracledger.cache.hit":True,"traceledger.cache.hit":False,
                        "gen_ai.cost.total_tokens":.1,"traceledger.cost.total_usd":0.0})
    assert a == {"traceledger.cache.hit":False,"traceledger.cost.total_usd":0.0}
    assert parse_bool("false") is False and parse_bool("TRUE") is True
    assert parse_bool("maybe") is None

def test_cache_false_string_is_network_read():
    x=capture("buggy")
    for s in x["spans"]:
        if "tracledger.cache.hit" in s["attributes"]:s["attributes"]["tracledger.cache.hit"]="false"
    assert audit(x)["finding_counts"]==audit(capture("buggy"))["finding_counts"]
    assert compute_metrics(x)["duplicate_fetches"]==5

def test_external_urls_not_collapsed_even_when_capture_claims_fixture_schema():
    spans=[]
    for i,url in enumerate(("http://www.example.test/foo","https://example.test/foo")):
        spans.append({"trace_id":"a"*32,"span_id":str(i+1),"status":"ok","attributes":{"gen_ai.operation.name":"execute_tool","http.request.method":"GET","url.full":url,"traceledger.http.attempts":1,"traceledger.cache.hit":"false"}})
    for schema in ("traceledger.trace_capture.v2","external"):
        r=audit({"schema":schema,"spans":spans})
        assert not r["traces"][0]["findings"]

@pytest.mark.parametrize("overrides",[
    {"max_attempts":0},{"max_attempts":-1},{"max_attempts":1.5},
    {"cache_ttl_s":-1},{"cache_ttl_s":float("inf")},{"max_retry_delay_ms":-1},{"max_turns":0},
])
def test_config_rejects_invalid_bounds(overrides):
    with pytest.raises(ValueError):replace(FIXED_CONFIG,**overrides)
    assert BUGGY_CONFIG.max_turns==6

def test_tool_retry_after_is_bounded_and_transient_retries(monkeypatch):
    tool=WebTool(FixtureBackend(),replace(FIXED_CONFIG,max_retry_delay_ms=10),time_scale=0)
    calls=[]
    replies=iter([
        FixtureReply("x",429,{},"retry",False,"text/html",10**1000),
        FixtureReply("x",503,{},"retry",False,"text/html",-100),
        FixtureReply("x",200,{},"result",False,"text/html"),
    ])
    monkeypatch.setattr(tool.backend,"fetch",lambda _:next(replies))
    monkeypatch.setattr(tool,"_sleep_ms",calls.append)
    outcome=tool.fetch(CLAIMS[0].cited_url)
    assert outcome.ok and outcome.attempts==3
    assert calls[1]==10 and calls[3]==0

def test_explicit_claim_id_disambiguates_shared_url_and_normalized_focus():
    tool=WebTool(FixtureBackend(),FIXED_CONFIG,time_scale=0)
    formatted="  "+CLAIMS[0].text.upper().replace(",","，").replace(" ","  ")+"  "
    assert claim_by_focus(formatted)==CLAIMS[0]
    r1=tool.fetch(CLAIMS[0].cited_url,focus=formatted)
    r2=tool.fetch(CLAIMS[1].cited_url,focus="please find the typical number of calls",claim_id="C2")
    assert r1.claim_id=="C1" and r2.claim_id=="C2"
    assert r2.cache_hit
    results=assess_all_from_tool_messages(evidence_messages_for_outcome(r1)+evidence_messages_for_outcome(r2))
    assert [r["verdict"] for r in results[:2]]==["supported","supported"]
    bad=tool.fetch(CLAIMS[0].cited_url,claim_id="C4")
    assert not bad.ok and bad.attempts==0 and bad.error["kind"]=="invalid_arguments"
    assert tool.tool_definition()["parameters"]["properties"]["claim_id"]["type"]=="string"

@pytest.mark.parametrize("url",["file:///tmp/x","ftp://example.test","https:///missing","https://user:pass@example.test/v1","https://example.test:99999/v1","https://example.test/v1?secret=x","https://example.test/\nfoo"])
def test_invalid_live_base_urls(url):
    with pytest.raises(ValueError):LiveLLMClient("dummy",base_url=url)

class _Response(BytesIO):
    pass

class _Opener:
    def __init__(self, results):
        self.results=iter(results);self.calls=0
    def open(self, request, timeout):
        self.calls+=1
        val=next(self.results)
        if isinstance(val,Exception):raise val
        return val

def _error(code,body=b"API_KEY_PRIVATE",retry_after="10000000000"):
    return urllib.error.HTTPError("https://example.test",code,"error",{"Retry-After":retry_after},BytesIO(body))

def test_live_retries_transient_failures_but_caps_delay(monkeypatch):
    client=LiveLLMClient("dummy",base_url="https://example.test",max_retry_delay_s=.01)
    opener=_Opener([_error(429,retry_after=".01"),_error(503,retry_after=".01"),_Response(b'{"ok":true}')])
    client._opener=opener;waits=[]
    monkeypatch.setattr("agent_app.llm.time.sleep",waits.append)
    assert client._post_json("/chat/completions",{})=={"ok":True}
    assert opener.calls==3 and waits==[.01,.01]

def test_live_error_redaction_and_non_retry():
    client=LiveLLMClient("dummy",base_url="https://example.test")
    opener=_Opener([_error(401)]);client._opener=opener
    with pytest.raises(RuntimeError,match="HTTP 401") as e:client._post_json("/chat/completions",{})
    assert "API_KEY_PRIVATE" not in str(e.value) and opener.calls==1

def test_live_response_size_limit():
    client=LiveLLMClient("dummy",base_url="https://example.test",max_response_bytes=16)
    stream=_Response(b"x"*1000);client._opener=_Opener([stream])
    with pytest.raises(RuntimeError,match="byte limit"):client._post_json("/chat/completions",{})

def test_transport_separate_recorders(monkeypatch):
    class FakeHttp:
        def __init__(self,options):self.envelopes=[]
        def capture_envelope(self,envelope):self.envelopes.append(envelope)
    monkeypatch.setattr("agent_app.tracing.HttpTransport",FakeHttp)
    a,b=TraceRecorder(),TraceRecorder()
    cls_a,cls_b=make_tee_transport(a),make_tee_transport(b)
    first,second=cls_a({"dsn":None}),cls_b({"dsn":None})
    class Envelope:
        items=[]
    first.capture_envelope(Envelope());second.capture_envelope(Envelope());second.capture_envelope(Envelope())
    assert a.envelope_count==1 and b.envelope_count==2
    assert len(first.http.envelopes)==1 and len(second.http.envelopes)==2

def test_validation_and_cli_field_errors(tmp_path,capsys):
    for doc in [{"resourceSpans":[{}]},{"resourceSpans":[{"scopeSpans":[{"spans":[{"attributes":123}]}]}]}, {"spans":[{"attributes":[{"key":1}]}]}]:
        with pytest.raises(AuditInputError):audit(doc)
    p=tmp_path/"bad.json";p.write_text(json.dumps({"resourceSpans":[{"scopeSpans":"SECRET"}]}))
    assert audit_main(["audit",str(p)])==2
    err=capsys.readouterr().err
    assert "scopeSpans" in err and "SECRET" not in err

def test_zero_baseline_absolute_delta_and_bounded_caches():
    assert pct_change(0,0) is None and pct_change(0,1) is None
    row=compare_metrics({"cache_hits":0},{"cache_hits":2})["by_key"]["cache_hits"]
    assert row["delta_abs"]==2 and row["delta_pct"] is None
    _normalize_url_cached.cache_clear();_indexed_document.cache_clear()
    for _ in range(2):
        normalize_url(CLAIMS[0].cited_url)
        extract_passages("one unique sentence. Two test sentences.", "test")
    assert _normalize_url_cached.cache_info().hits==1
    assert _indexed_document.cache_info().hits==1

@pytest.mark.parametrize("status", ["deadline_exceeded","permission_denied","resource_exhausted","unavailable","internal_error","data_loss",{"code":2},{"code":"STATUS_CODE_ERROR"}])
def test_sentry_failure_status_is_counted_without_http(status):
    r=audit({"spans":[{"trace_id":"a"*32,"span_id":"c"*16,"status":status,"attributes":{"gen_ai.operation.name":"execute_tool"}}]})
    assert r["traces"][0]["summary"]["failed_tools"]==1
    assert any(f["rule"]=="tool-failure" for f in r["traces"][0]["findings"])


@pytest.mark.parametrize("status", [None,"unknown","cancelled","ok",{"code":0},{"code":1}])
def test_sentry_nonfailure_status_not_guessed(status):
    r=audit({"spans":[{"trace_id":"a"*32,"span_id":"c"*16,"status":status,"attributes":{"gen_ai.operation.name":"execute_tool"}}]})
    assert r["traces"][0]["summary"]["failed_tools"]==0


def test_live_retry_after_above_budget_never_retries_early(monkeypatch):
    from datetime import datetime, timedelta, timezone
    from email.utils import format_datetime
    for header in ("60","1e999",format_datetime(datetime.now(timezone.utc)+timedelta(minutes=2),usegmt=True)):
        client=LiveLLMClient("dummy",base_url="https://example.test",max_retry_delay_s=5)
        opener=_Opener([_error(429,retry_after=header)])
        client._opener=opener
        waits=[]
        monkeypatch.setattr("agent_app.llm.time.sleep",waits.append)
        with pytest.raises(RuntimeError,match="Retry-After exceeds retry wait budget"):
            client._post_json("/chat/completions",{})
        assert opener.calls==1 and waits==[]


def test_raw_sentry_transaction_does_not_silently_lose_root():
    with pytest.raises(AuditInputError,match="transaction envelope"):
        audit({"type":"transaction","contexts":{"trace":{"trace_id":"a"*32}},"spans":[{"span_id":"b"*16}]})


def test_missing_metrics_do_not_show_zero_or_pct_change():
    from agent_app.reporting import _fmt_change
    row=compare_metrics({"total_tokens":500},{"total_tokens":None})["by_key"]["total_tokens"]
    assert row["delta_abs"] is None and row["delta_pct"] is None
    assert _fmt_change(row)=="unknown"

def test_chart_unknown_resource_measurement_is_rendered(tmp_path):
    from agent_app.charts import make_before_after_chart
    b,c=capture("buggy"),capture("fixed")
    c["metrics"]["input_tokens"]=None
    c["metrics"]["estimated_cost_total_usd"]=None
    result=make_before_after_chart(b,c,tmp_path/"unknown.png")
    assert result.exists() and result.stat().st_size>0
