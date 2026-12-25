"""Offline, deterministic diagnosis for TraceLedger, Sentry and OTLP JSON spans.

Only derived counters, validated span IDs and static findings are exported.
No trace prompts, arguments, URLs, results or secrets are embedded in reports.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
import math
import re
from typing import Any, TypedDict

from .fixtures import fixture_url_key
from .telemetry import canonical_attrs, is_fixture_capture, parse_bool, span_failed, usage_count, reported_cost

class NormalizedSpan(TypedDict):
    id: str
    parent: str
    op: str
    start: float | None
    duration: float | None
    error: bool
    http: float | None
    attrs: dict[str, Any]
    source: str


class Finding(TypedDict):
    rule: str
    severity: str
    title: str
    detail: str
    span_ids: list[str]
    action: str
    recipe: str
    impact: dict[str, int | float]


class AuditInputError(ValueError):
    """Safe field-level validation failure: no raw source values in messages."""


SCHEMA = "traceledger.audit.v1"
RULES = {
    "persistent-retry": ("high", "Permanent HTTP failure retried", "Stop retrying permanent 4xx responses (except transient cases such as 408/429); propagate a typed terminal error.", "retry_policy"),
    "duplicate-read": ("medium", "Repeated network read", "Cache successful idempotent reads using a request-aware key and TTL; preserve freshness and authorization boundaries.", "read_cache"),
    "repeated-failure": ("high", "Repeated read of a failing resource", "Use bounded failure caching and switch sources after terminal failures.", "failure_cache"),
    "context-expansion": ("medium", "Input context expands sharply", "Keep bounded tool excerpts and a compact evidence ledger; preserve original evidence out of band.", "context_budget"),
    "large-result": ("medium", "Large tool result", "Return relevant bounded excerpts with source references instead of entire documents.", "result_budget"),
    "tool-failure": ("info", "Tool execution failed", "Inspect the typed error and distinguish expected unavailable evidence from recoverable errors.", "tool_failure"),
    "quality-gap": ("high", "Recorded evaluation is below full correctness", "Require verified evidence for claims, and add independent expected outcomes to regression tests.", "evidence_gate"),
    "incomplete": ("high", "Agent declares incomplete execution", "Expose incomplete status, enforce budgets and prevent partial work from being described as successful.", "completion_gate"),
    "orphan": ("info", "Parent span absent from export", "Check sampling or export completeness; do not infer the missing parent failed.", "trace_completeness"),
    "missing-usage": ("info", "Token accounting incomplete", "Instrument input and output token counts for every model span.", "usage_instrumentation"),
}
_HEX = re.compile(r"^[0-9a-fA-F]{16,32}$")

def _id(value: Any) -> str:
    value = str(value or "")
    return value.lower() if _HEX.fullmatch(value) else ("id-" + hashlib.sha256(value.encode(errors="replace")).hexdigest()[:16] if value else "")

def _number(value: Any) -> float | None:
    try:
        n = float(value) if not isinstance(value, bool) and value is not None else None
        return n if n is not None and math.isfinite(n) and n >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None

def _attr_value(value, depth=0):
    if depth>16:
        raise AuditInputError("Span attribute nesting exceeds limit")
    if isinstance(value, dict):
        for k in ("value", "stringValue", "intValue", "doubleValue", "boolValue"):
            if k in value:
                return value[k]
        if "arrayValue" in value:
            array = value["arrayValue"]
            if not isinstance(array,dict) or not isinstance(array.get("values",[]),list):
                raise AuditInputError("Invalid span attribute arrayValue.values")
            return [_attr_value(x,depth+1) for x in array.get("values",[])]
    return value

def _attrs(raw):
    if raw is None: return {}
    if isinstance(raw, dict):
        return canonical_attrs({str(k): _attr_value(v) for k,v in raw.items()})
    if isinstance(raw, list):
        if any(not isinstance(x,dict) or not isinstance(x.get("key"),str) for x in raw):
            raise AuditInputError("span.attributes entries require string keys")
        return canonical_attrs({x["key"]: _attr_value(x.get("value")) for x in raw})
    raise AuditInputError("span.attributes must be an object or OTLP key/value array")

def _timestamp(raw):
    n = _number(raw)
    if n is not None:
        return n
    if isinstance(raw, str):
        try:
            return datetime.fromisoformat(raw.replace("Z","+00:00")).timestamp()
        except (ValueError,OverflowError,OSError):
            pass
    return None

def _array(obj, field):
    if not isinstance(obj,dict) or not isinstance(obj.get(field),list):
        raise AuditInputError(f"{field} must be an array")
    return obj[field]

def _span_rows(doc):
    if isinstance(doc,list): return doc
    if not isinstance(doc,dict):
        raise AuditInputError("Trace input must be a JSON object or span array")
    if "resourceSpans" in doc:
        rows=[]
        for r in _array(doc,"resourceSpans"):
            for scope in _array(r,"scopeSpans"):
                rows.extend(_array(scope,"spans"))
        return rows
    if "spans" in doc:
        if doc.get("type")=="transaction" or (isinstance(doc.get("contexts"),dict) and isinstance(doc["contexts"].get("trace"),dict)):
            raise AuditInputError("Sentry transaction envelope is not a complete span array; export root and child spans with trace IDs")
        return _array(doc,"spans")
    if "items" in doc: return _array(doc,"items")
    raise AuditInputError("Unsupported trace JSON: expected spans, items or OTLP resourceSpans")

def normalize(doc: Any) -> dict[str, list[NormalizedSpan]]:
    groups: dict[str, list[NormalizedSpan]] = defaultdict(list)
    source = "traceledger" if isinstance(doc,dict) and is_fixture_capture(doc.get("schema")) else "otlp" if isinstance(doc,dict) and "resourceSpans" in doc else "span-json"
    seen = set()
    for i, s in enumerate(_span_rows(doc)):
        if not isinstance(s,dict): raise AuditInputError(f"Span {i} is not an object")
        a = _attrs(s.get("attributes",s.get("data")))
        tid = _id(s.get("trace_id",s.get("traceId"))) or (_id(doc.get("trace_id")) if isinstance(doc,dict) else "") or "unknown"
        sid = _id(s.get("span_id",s.get("spanId"))) or f"local-{i}"
        if (tid,sid) in seen: continue
        seen.add((tid,sid))
        parent = _id(s.get("parent_span_id",s.get("parentSpanId")))
        op = a.get("gen_ai.operation.name") or a.get("sentry.op") or s.get("op") or ""
        op = str(op).removeprefix("gen_ai.")
        if op in {"chat","generate_content","text_completion","completion"}: op = "chat"
        elif op in {"execute_tool","tool","tool_call"}: op = "tool"
        elif op in {"invoke_agent","create_agent"} or parse_bool(s.get("is_segment")) is True: op = "agent"
        else: op = "other"
        start, end = _timestamp(s.get("start_timestamp")), _timestamp(s.get("end_timestamp",s.get("timestamp")))
        if "startTimeUnixNano" in s:
            start, end = _number(s.get("startTimeUnixNano")), _number(s.get("endTimeUnixNano"))
            start = start / 1e9 if start is not None else None
            end = end / 1e9 if end is not None else None
        duration = _number(s.get("duration_ms"))
        if duration is None and start is not None and end is not None and end >= start: duration = (end-start)*1000
        status = s.get("status")
        if isinstance(status,dict): status = status.get("code")
        http = _number(a.get("http.response.status_code",a.get("http.status_code")))
        error = span_failed(status,http)
        groups[tid].append({"id":sid,"parent":parent,"op":op,"start":start,"duration":duration,"error":error,"http":http,"attrs":a,"source":source})
    if not groups: raise AuditInputError("No spans in input")
    return groups

def _request_key(a, source):
    # Application-supplied identity is preferred for external data; raw
    # external URL spelling never proves identity or auth equivalence.
    if a.get("http.request.method") != "GET": return None
    identity = a.get("traceledger.request.identity")
    if isinstance(identity,str) and identity:
        return "app:"+hashlib.sha256(identity.encode(errors="replace")).hexdigest()
    if source != "traceledger": return None
    url = a.get("url.full") or a.get("traceledger.url.canonical")
    if not isinstance(url,str): return None
    return fixture_url_key(url)

def audit_trace(tid: str, spans: list[NormalizedSpan]):
    findings: list[Finding] = []
    def add(rule, ids, detail, impact=None):
        severity,title,action,recipe=RULES[rule]
        findings.append({"rule":rule,"severity":severity,"title":title,"detail":detail,"span_ids":list(dict.fromkeys(ids)),"action":action,"recipe":recipe,"impact":impact or {}})
    ordered = sorted(spans,key=lambda s:(s["start"] is None,s["start"] or 0,s["id"]))
    chats = [s for s in ordered if s["op"]=="chat"]
    tools = [s for s in ordered if s["op"]=="tool"]
    roots = [s for s in ordered if s["op"]=="agent"]
    ids={s["id"] for s in ordered}
    orphans=[s["id"] for s in ordered if s["parent"] and s["parent"] not in ids]
    if orphans: add("orphan",orphans,f"{len(orphans)} spans reference an absent parent.")
    tokens=[]; missing=[]
    for s in chats:
        a=s["attrs"]; i=usage_count(a,"gen_ai.usage.input_tokens","gen_ai.usage.prompt_tokens"); o=usage_count(a,"gen_ai.usage.output_tokens","gen_ai.usage.completion_tokens")
        if i is None or o is None or parse_bool(a.get("traceledger.usage.complete")) is False: missing.append(s["id"])
        tokens.append((s,i,o))
    if missing: add("missing-usage",missing,f"{len(missing)} model spans lack complete usage.")
    if len(tokens)>=2 and tokens[0][1] is not None and tokens[0][1]>0:
        expanded=[(s,i) for s,i,_ in tokens[1:] if i is not None and i>=max(tokens[0][1]*3,tokens[0][1]+2000)]
        if expanded:
            peak=max(i for _,i in expanded)
            add("context-expansion",[tokens[0][0]["id"]]+[s["id"] for s,_ in expanded],f"Peak input is {peak/tokens[0][1]:.1f}× the first turn ({int(peak):,} tokens). Growth is a diagnostic signal, not proven waste.",{"peak_input_tokens":int(peak)})
    attempts: list[float | None] = []
    successes: dict[str, list[str]] = defaultdict(list)
    failures: dict[str, list[str]] = defaultdict(list)
    large: list[tuple[str,int]] = []
    for s in tools:
        a=s["attrs"]; n=_number(a.get("traceledger.http.attempts")); attempts.append(n)
        if s["error"]:
            add("tool-failure",[s["id"]],f"HTTP {int(s['http'])}." if s["http"] is not None else "Span has error status.")
            if n is not None and n>1 and s["http"] is not None and 400<=s["http"]<500 and s["http"] not in (408,409,425,429):
                add("persistent-retry",[s["id"]],f"{int(n)} attempts ended with HTTP {int(s['http'])}; inspect attempt history before removing retries.",{"extra_attempts":int(n-1)})
        key = _request_key(a,s["source"])
        if key and n and parse_bool(a.get("traceledger.cache.hit")) is not True:
            (failures if s["error"] else successes)[key].append(s["id"])
        result=a.get("gen_ai.tool.call.result")
        if isinstance(result,str) and len(result)>4000: large.append((s["id"],len(result)))
    for rows in successes.values():
        if len(rows)>1:add("duplicate-read",rows,f"{len(rows)} network reads with the same recorded request identity.",{"potential_duplicate_calls":len(rows)-1})
    for rows in failures.values():
        if len(rows)>1:add("repeated-failure",rows,f"{len(rows)} failed reads with the same recorded request identity.",{"potential_duplicate_calls":len(rows)-1})
    if large:add("large-result",[i for i,_ in large],f"{len(large)} tool results exceed 4,000 characters.",{"max_chars":max(n for _,n in large)})
    # Root evaluation must be explicitly supplied; never equate missing with zero.
    qtotal=qcorrect=None
    if len(roots)==1:
        a=roots[0]["attrs"]
        qtotal, qcorrect=_number(a.get("traceledger.claims.total",a.get("traceledger.evaluation.total"))),_number(a.get("traceledger.claims.correct",a.get("traceledger.evaluation.correct")))
        if qtotal is None or qcorrect is None or qtotal<=0 or qcorrect>qtotal or not qtotal.is_integer() or not qcorrect.is_integer(): qtotal=qcorrect=None
        if qtotal is not None and qcorrect is not None and qcorrect<qtotal:add("quality-gap",[roots[0]["id"]],f"Recorded evaluation: {int(qcorrect)}/{int(qtotal)} correct.")
        if a.get("traceledger.finish_reason") not in (None,"complete"): add("incomplete",[roots[0]["id"]],"Trace explicitly reports a non-complete finish reason.")
    starts=[s["start"] for s in ordered if s["start"] is not None and s["duration"] is not None]
    ends=[s["start"]+s["duration"]/1000 for s in ordered if s["start"] is not None and s["duration"] is not None]
    latency=round((max(ends)-min(starts))*1000,3) if len(starts)==len(ordered) else None
    if len(roots)==1 and roots[0]["duration"] is not None:latency=roots[0]["duration"]
    costs=[reported_cost(s["attrs"],"traceledger.cost.total_usd") for s in chats]
    summary={"spans":len(spans),"model_calls":len(chats),"tool_calls":len(tools),"failed_tools":sum(s["error"] for s in tools),"latency_ms":latency,"total_tokens":int(sum(i+o for _,i,o in tokens if i is not None and o is not None)) if chats and not missing else None,"cost_usd":round(sum(c for c in costs if c is not None),8) if chats and all(c is not None for c in costs) else None,"http_attempts":int(sum(n for n in attempts if n is not None)) if tools and all(n is not None for n in attempts) else None,"claims_correct":int(qcorrect) if qcorrect is not None else None,"claims_total":int(qtotal) if qtotal is not None else None}
    findings.sort(key=lambda f:({"high":0,"medium":1,"info":2}[f["severity"]],f["rule"],f["span_ids"]))
    return {"trace_id":tid,"summary":summary,"findings":findings}

def audit(doc):
    traces=[audit_trace(tid,spans) for tid,spans in sorted(normalize(doc).items())]
    return {"schema":SCHEMA,"traces":traces,"finding_counts":dict(Counter(f["severity"] for t in traces for f in t["findings"]))}

def compare(baseline, candidate, *, max_token_growth=0.05, max_latency_growth=0.15, max_cost_growth=0.05):
    """Compare single-run captures; require explicit comparable workloads."""
    if len(baseline["traces"])!=1 or len(candidate["traces"])!=1:
        raise AuditInputError("Regression comparison requires one trace per file with the same evaluation workload")
    b,c=(x["traces"][0]["summary"] for x in (baseline,candidate))
    checks=[]
    def check(metric, state, reason):
        checks.append({"metric":metric,"state":state,"reason":reason,"baseline":b.get(metric),"candidate":c.get(metric)})
    for m,limit in (("total_tokens",max_token_growth),("latency_ms",max_latency_growth),("cost_usd",max_cost_growth)):
        x,y=b[m],c[m]
        if x is None or y is None: check(m,"unknown","Missing measurement in one or both traces")
        else:check(m,"pass" if y<=x*(1+limit) else "fail",f"Maximum allowed increase: {limit:.0%}")
    if b["claims_total"] is None or b["claims_total"]!=c["claims_total"]:
        check("claims_correct","unknown","Missing or inconsistent evaluation denominators")
    else:check("claims_correct","pass" if c["claims_correct"]>=b["claims_correct"] else "fail","Correctness must not regress")
    status="fail" if any(x["state"]=="fail" for x in checks) else "inconclusive" if any(x["state"]=="unknown" for x in checks) else "pass"
    return {"status":status,"checks":checks,"notice":"Only compare equivalent workload and evaluation criteria. Duration varies; recorded costs and correctness are not independently verified."}
