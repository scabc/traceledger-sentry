"""Portable HTML view of captured SDK spans. No server, JS, or CDN required."""

from __future__ import annotations

from html import escape
from typing import Any, Dict

from .claims import CLAIMS, EXPECTED_VERDICTS
from .metrics import CAPTURE_NOTICE, compare_metrics
from .reporting import _fmt, _fmt_delta


def _e(value: Any) -> str:
    return escape(str(value), quote=True)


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
            rows.append(f'<tr><th>{_e(row["label"])}</th><td>{_e(_fmt(row["before"],row["unit"]))}</td><td>{_e(_fmt(row["after"],row["unit"]))}</td><td>{_e(_fmt_delta(row["delta_pct"]))}</td></tr>')

    kpis = []
    selected = [("latency_ms", "Run time", "ms"), ("total_tokens", "Total tokens", ""), ("estimated_cost_total_usd", "Est. model cost", "USD"), ("claims_correct", "Correct verdicts", "")]
    for key,label,unit in selected:
        m = metrics.get("fixed", metrics[names[-1]])
        value = _fmt(m.get(key, 0), unit)
        if key == "claims_correct":
            value += f' / {m.get("claims_total", len(CLAIMS))}'
        change = comparison["by_key"].get(key) if comparison else None
        delta = _fmt_delta(change["delta_pct"]) + " vs before" if change and change["delta_pct"] is not None else "captured run"
        kpis.append(f'<article class="kpi"><span>{_e(label)}</span><strong>{_e(value)}</strong><small>{_e(delta)}</small></article>')

    lanes = []
    for name in names:
        capture = runs[name].capture
        spans = capture.get("spans", [])
        out = []
        for span in spans:
            attrs = span.get("attributes", {})
            op = attrs.get("gen_ai.operation.name", "")
            if op not in {"chat", "execute_tool", "invoke_agent"}:
                continue
            start = max(0.0, float(span.get("start_offset_ms", 0)))
            duration = max(0.0, float(span.get("duration_ms", 0)))
            left, width = min(100, start/peak*100), min(100, duration/peak*100)
            width = min(width, 100-left)
            kind = "failed" if span.get("status") == "error" else "model" if op == "chat" else "tool" if op == "execute_tool" else "root"
            meta = []
            if op == "chat":
                meta = [f'{attrs.get("gen_ai.usage.input_tokens",0):,} input tokens', f'{attrs.get("gen_ai.usage.output_tokens",0):,} output tokens']
            elif op == "execute_tool":
                meta = [f'{attrs.get("tracledger.http.attempts",0)} HTTP attempts', "cache hit" if attrs.get("tracledger.cache.hit") else "no cache hit"]
                if attrs.get("error.type"):
                    meta.append(str(attrs["error.type"]))
            short = span.get("name", op)
            out.append(f'<details class="span"><summary><span>{_e(short)}</span><span class="duration">{duration:,.0f} ms</span><span class="track"><span class="bar {kind}" style="left:{left:.4f}%;width:{width:.4f}%"></span></span></summary><div class="span-detail">{_e(" · ".join(meta))}<br>Span: <code>{_e(span.get("span_id",""))}</code><br>{_e(attrs.get("tracledger.url.canonical",""))}</div></details>')
        lanes.append(f'<section class="lane"><header><span class="eyebrow">{"01 / BEFORE" if name=="buggy" else "02 / AFTER"}</span><h3>{_e(name.title())}</h3><code>{_e(capture.get("trace_id",""))}</code></header><div class="scale"><span>0 ms</span><span>{peak:,.0f} ms</span></div>{"".join(out)}</section>')

    claims = []
    for claim in CLAIMS:
        statuses = "".join(f'<td>{_verdict(str(metrics[name].get("verdicts",{}).get(claim.id,"unverified")))}</td>' for name in names)
        claims.append(f'<tr><th><span class="claim-id">{_e(claim.id)}</span>{_e(claim.text)}</th><td>{_verdict(EXPECTED_VERDICTS[claim.id])}</td>{statuses}</tr>')
    heads = "".join(f"<th>{_e(n.title())}</th>" for n in names)
    reports = "".join(f'<details class="report"><summary>{_e(name.title())} citation report</summary><pre>{_e(run.result.final_answer)}</pre></details>' for name,run in runs.items())
    timeline_title = "One timeline, two profiles" if comparison else "Captured run timeline"
    table = f'<section class="panel"><div class="section-head"><span>03 / COMPARISON</span><h2>Measured changes</h2></div><div class="scroll"><table><thead><tr><th>Metric</th><th>Before</th><th>After</th><th>Change</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>' if rows else ""
    return f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>TraceLedger | Run intelligence</title><style>
:root{{--ink:#18252b;--muted:#52656c;--page:#f3f5f1;--line:#d9dfd9;--teal:#127565;--blue:#5577ad;--red:#b9463a}}*{{box-sizing:border-box}}body{{margin:0;background:var(--page);color:var(--ink);font:15px/1.55 system-ui,sans-serif}}main{{max-width:1260px;margin:auto;padding:42px 32px 70px}}.mast{{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding-bottom:14px}}.brand{{font-weight:750;letter-spacing:-.04em;font-size:24px}}.eyebrow,.section-head>span,.mode{{font:12px/1.4 ui-monospace,monospace;letter-spacing:.08em;color:var(--muted);text-transform:uppercase}}.hero{{padding:46px 0 28px}}h1{{font-size:clamp(34px,6vw,64px);line-height:1.02;letter-spacing:-.055em;margin:8px 0 16px;max-width:770px}}.hero p{{max-width:720px;color:var(--muted);margin:0}}.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin:0 0 30px}}.kpi,.panel,.lane{{border:1px solid var(--line);background:white;border-radius:12px}}.kpi{{padding:22px;min-width:0}}.kpi span,.kpi small{{display:block;color:var(--muted)}}.kpi strong{{font-size:clamp(21px,3vw,37px);letter-spacing:-.045em;display:block;margin:8px 0 4px}}.kpi small{{color:var(--teal)}}.panel{{margin:20px 0;padding:24px}}.section-head{{margin-bottom:20px}}h2{{font-size:26px;letter-spacing:-.035em;margin:4px 0}}h3{{font-size:21px;margin:4px 0}}.lanes{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}}.lane{{padding:17px;min-width:0}}.lane code{{font-size:10px;overflow-wrap:anywhere;color:var(--muted)}}.scale{{display:flex;justify-content:space-between;margin:16px 0 6px;color:var(--muted);font:10px ui-monospace,monospace}}.span{{padding:6px 0;border-bottom:1px solid #edf0ed}}summary{{cursor:pointer}}.span summary{{display:grid;grid-template-columns:1fr auto;gap:4px;font-size:12px;align-items:center}}.duration{{color:var(--muted);font:11px ui-monospace,monospace}}.track{{position:relative;height:9px;grid-column:1/-1;background:repeating-linear-gradient(to right,#f3f5f3 0,#f3f5f3 calc(25% - 1px),#dfe4df calc(25% - 1px),#dfe4df 25%);border-radius:3px;overflow:hidden}}.bar{{height:100%;position:absolute;min-width:1px;border-radius:2px}}.root{{background:#303f48}}.model{{background:var(--blue)}}.tool{{background:var(--teal)}}.failed{{background:var(--red)}}.span-detail{{font-size:11px;color:var(--muted);padding:8px 0;overflow-wrap:anywhere}}.scroll{{overflow-x:auto}}table{{width:100%;border-collapse:collapse;text-align:left;min-width:540px}}th,td{{padding:12px;border-bottom:1px solid var(--line);vertical-align:top}}thead th{{font-size:11px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}}tbody th{{font-weight:550}}td{{font-variant-numeric:tabular-nums}}.claim-id{{font:11px ui-monospace,monospace;display:block;color:var(--muted)}}.badge{{font-size:11px;padding:3px 7px;border-radius:5px;background:#ebefed;white-space:nowrap;display:inline-block}}.supported{{background:#e1f0e7;color:#126346}}.contradicted{{background:#fbe9e5;color:#9f312a}}.unsupported{{background:#fff2d4;color:#856014}}.unavailable,.unverified{{color:#506069}}.report{{margin-top:14px;padding:12px;border:1px solid var(--line);border-radius:8px}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;color:var(--muted);font:12px/1.6 ui-monospace,monospace}}footer{{font-size:12px;color:var(--muted);border-top:1px solid var(--line);padding-top:18px;margin-top:30px}}@media(max-width:800px){{main{{padding:22px 16px 45px}}.kpis{{grid-template-columns:repeat(2,1fr)}}.lanes{{grid-template-columns:1fr}}.panel{{padding:16px}}}}@media(prefers-reduced-motion:no-preference){{summary:focus-visible{{outline:2px solid var(--teal)}}}}
</style></head><body><main><div class="mast"><div class="brand">TraceLedger<span style="color:var(--teal)">.</span></div><div class="mode">{_e(mode)} · SDK capture</div></div>
<div class="hero"><div class="eyebrow">Citation integrity / run intelligence</div><h1>A trace is a story.<br>Evidence makes it true.</h1><p>Inspect the actual local Sentry SDK span captures. Compare resource use, trace tool failures, and examine each claim against the bundled fictional fixture corpus.</p></div>
<div class="kpis">{"".join(kpis)}</div>
<section class="panel"><div class="section-head"><span>01 / TRACE</span><h2>{timeline_title}</h2><p>Shared time scale · select any row for details · <span style="color:var(--blue)">■ model</span> <span style="color:var(--teal)">■ tool</span> <span style="color:var(--red)">■ error</span></p></div><div class="lanes">{"".join(lanes)}</div></section>
<section class="panel"><div class="section-head"><span>02 / CLAIM LEDGER</span><h2>Six claims, explicit verdicts</h2></div><div class="scroll"><table><thead><tr><th>Claim</th><th>Fixture truth</th>{heads}</tr></thead><tbody>{"".join(claims)}</tbody></table></div>{reports}</section>{table}
<footer>{_e(CAPTURE_NOTICE)}<br>Simulated mode uses scripted model calls and fictional fixture pages; token and cost figures are estimates. Live mode uses reported provider usage with the fixture corpus.</footer></main></body></html>'''
