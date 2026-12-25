"""Portable HTML view of captured SDK spans. No server, JS, or CDN required."""

from __future__ import annotations

from typing import Any, Dict

from .claims import CLAIMS, EXPECTED_VERDICTS
from .metrics import CAPTURE_NOTICE, compare_metrics
from .reporting import _fmt, _fmt_change
from .html_ui import DASHBOARD_CSS, DOCUMENT_END, document_start, escape_html as _e
from .telemetry import canonical_attrs, parse_bool, span_failed, usage_count


def _verdict(value: str) -> str:
    label = value.replace("_", " ").title()
    style = value if value in {"supported", "contradicted", "unsupported", "unavailable", "unverified"} else "unverified"
    return f'<span class="badge {style}">{_e(label)}</span>'


def render_dashboard(runs: Dict[str, Any]) -> str:
    """Use only the completed captures/metrics; do not invent benchmark data."""
    names = list(runs)
    if not names:
        raise ValueError("at least one captured run is required")
    metrics = {name: run.metrics for name, run in runs.items()}
    comparison = compare_metrics(metrics["buggy"], metrics["fixed"]) if {"buggy", "fixed"} <= metrics.keys() else None
    peak = max((float(m.get("latency_ms", 0)) for m in metrics.values()), default=0.0) or 1.0
    mode = "/".join(dict.fromkeys(str(m.get("mode", "unknown")) for m in metrics.values()))
    rows = []
    if comparison:
        for row in comparison["rows"]:
            rows.append(f'<tr><th>{_e(row["label"])}</th><td>{_e(_fmt(row["before"],row["unit"]))}</td><td>{_e(_fmt(row["after"],row["unit"]))}</td><td>{_e(_fmt_change(row))}</td></tr>')

    kpis = []
    selected = [("latency_ms", "Run time", "ms"), ("total_tokens", "Total tokens", ""), ("estimated_cost_total_usd", "Est. model cost", "USD"), ("claims_correct", "Correct verdicts", "")]
    for key,label,unit in selected:
        m = metrics.get("fixed", metrics[names[-1]])
        value = _fmt(m.get(key, 0), unit)
        if key == "claims_correct":
            value += f' / {m.get("claims_total", len(CLAIMS))}'
        change = comparison["by_key"].get(key) if comparison else None
        delta = _fmt_change(change) + " vs before" if change else "captured run"
        kpis.append(f'<article class="kpi"><span>{_e(label)}</span><strong>{_e(value)}</strong><small>{_e(delta)}</small></article>')

    lanes = []
    for name in names:
        capture = runs[name].capture
        spans = capture.get("spans", [])
        out = []
        for span in spans:
            attrs = canonical_attrs(span.get("attributes", {}))
            op = attrs.get("gen_ai.operation.name", "")
            if op not in {"chat", "execute_tool", "invoke_agent"}:
                continue
            start = max(0.0, float(span.get("start_offset_ms", 0)))
            duration = max(0.0, float(span.get("duration_ms", 0)))
            left, width = min(100, start/peak*100), min(100, duration/peak*100)
            width = min(width, 100-left)
            kind = "failed" if span_failed(span.get("status"), attrs.get("http.response.status_code")) else "model" if op == "chat" else "tool" if op == "execute_tool" else "root"
            meta = []
            if op == "chat":
                meta = [f'{_fmt(usage_count(attrs,"gen_ai.usage.input_tokens","gen_ai.usage.prompt_tokens"),"tokens")} input tokens', f'{_fmt(usage_count(attrs,"gen_ai.usage.output_tokens","gen_ai.usage.completion_tokens"),"tokens")} output tokens']
            elif op == "execute_tool":
                meta = [f'{attrs.get("traceledger.http.attempts",0)} HTTP attempts', "cache hit" if parse_bool(attrs.get("traceledger.cache.hit")) else "no cache hit"]
                if attrs.get("error.type"):
                    meta.append(str(attrs["error.type"]))
            short = span.get("name", op)
            out.append(f'<details class="span"><summary><span>{_e(short)}</span><span class="duration">{duration:,.0f} ms</span><span class="track"><span class="bar {kind}" style="left:{left:.4f}%;width:{width:.4f}%"></span></span></summary><div class="span-detail">{_e(" · ".join(meta))}<br>Span: <code>{_e(span.get("span_id",""))}</code><br>{_e(attrs.get("traceledger.url.canonical",""))}</div></details>')
        lanes.append(f'<section class="lane"><header><span class="eyebrow">{"01 / BEFORE" if name=="buggy" else "02 / AFTER"}</span><h3>{_e(name.title())}</h3><code>{_e(capture.get("trace_id",""))}</code></header><div class="scale"><span>0 ms</span><span>{peak:,.0f} ms</span></div>{"".join(out)}</section>')

    claims = []
    for claim in CLAIMS:
        statuses = "".join(f'<td>{_verdict(str(metrics[name].get("verdicts",{}).get(claim.id,"unverified")))}</td>' for name in names)
        claims.append(f'<tr><th><span class="claim-id">{_e(claim.id)}</span>{_e(claim.text)}</th><td>{_verdict(EXPECTED_VERDICTS[claim.id])}</td>{statuses}</tr>')
    heads = "".join(f"<th>{_e(n.title())}</th>" for n in names)
    reports = "".join(f'<details class="report"><summary>{_e(name.title())} citation report</summary><pre>{_e(run.result.final_answer)}</pre></details>' for name,run in runs.items())
    timeline_title = "One timeline, two profiles" if comparison else "Captured run timeline"
    table = f'<section class="panel"><div class="section-head"><span>03 / COMPARISON</span><h2>Measured changes</h2></div><div class="scroll"><table><thead><tr><th>Metric</th><th>Before</th><th>After</th><th>Change</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>' if rows else ""
    return document_start("TraceLedger | Run intelligence", DASHBOARD_CSS) + f'''<main><div class="mast"><div class="brand">TraceLedger<span style="color:var(--teal)">.</span></div><div class="mode">{_e(mode)} · SDK capture</div></div>
<div class="hero"><div class="eyebrow">Citation integrity / run intelligence</div><h1>A trace is a story.<br>Evidence makes it true.</h1><p>Inspect the actual local Sentry SDK span captures. Compare resource use, trace tool failures, and examine each claim against the bundled fictional fixture corpus.</p></div>
<div class="kpis">{"".join(kpis)}</div>
<section class="panel"><div class="section-head"><span>01 / TRACE</span><h2>{timeline_title}</h2><p>Shared time scale · select any row for details · <span style="color:var(--blue)">■ model</span> <span style="color:var(--teal)">■ tool</span> <span style="color:var(--red)">■ error</span></p></div><div class="lanes">{"".join(lanes)}</div></section>
<section class="panel"><div class="section-head"><span>02 / CLAIM LEDGER</span><h2>Six claims, explicit verdicts</h2></div><div class="scroll"><table><thead><tr><th>Claim</th><th>Fixture truth</th>{heads}</tr></thead><tbody>{"".join(claims)}</tbody></table></div>{reports}</section>{table}
<footer>{_e(CAPTURE_NOTICE)}<br>Simulated mode uses scripted model calls and fictional fixture pages; token and cost figures are estimates. Live mode uses reported provider usage with the fixture corpus.</footer></main>''' + DOCUMENT_END
