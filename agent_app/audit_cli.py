"""Offline Audit and regression gate CLI; Python standard library only."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from .audit import AuditInputError, audit, compare
from .html_ui import AUDIT_CSS, DOCUMENT_END, document_start, escape_html as _e

def render_report(reports, gate=None):
    traces = [t for report in reports for t in report["traces"]]
    counts = Counter(f["severity"] for t in traces for f in t["findings"])
    trace_panels=[]
    for t in traces:
        cards=[]
        for f in t["findings"]:
            impact=" · ".join(f"{k.replace('_',' ')}: {v:,}" for k,v in f["impact"].items())
            cards.append(f'<details class="finding" data-level="{_e(f["severity"])}"><summary><span class="level {_e(f["severity"])}">{_e(f["severity"])}</span><b>{_e(f["title"])}</b><span class="count">{len(f["span_ids"])} spans</span></summary><p>{_e(f["detail"])}</p><p><strong>Recommended repair</strong><br>{_e(f["action"])}</p><p>{_e(impact)}</p><code>{_e(" · ".join(f["span_ids"]))}</code></details>')
        stats="".join(f'<div class="stat"><small>{_e(k.replace("_"," "))}</small><b>{_e("—" if v is None else format(v,","))}</b></div>' for k,v in t["summary"].items())
        trace_panels.append(f'<section class="panel"><header><div class="overline">Trace / {_e(t["trace_id"])}</div><h2>{len(cards)} findings</h2><div class="stats">{stats}</div></header>{"".join(cards) or "<p>No configured rule triggered. This does not certify reliability.</p>"}</section>')
    checks=""
    if gate:
        rows="".join(f'<tr><th>{_e(x["metric"])}</th><td>{_e(x["baseline"])}</td><td>{_e(x["candidate"])}</td><td>{_e(x["state"])}</td><td>{_e(x["reason"])}</td></tr>' for x in gate["checks"])
        checks=f'<section class="panel"><div class="overline">Regression gate</div><h2>{_e(gate["status"].upper())}</h2><p>{_e(gate["notice"])}</p><div class="scroll"><table><thead><tr><th>Metric</th><th>Baseline</th><th>Candidate</th><th>Result</th><th>Rule</th></tr></thead><tbody>{rows}</tbody></table></div></section>'
    return document_start("TraceLedger / Reliability Audit", AUDIT_CSS) + f'''<main><nav><span class="brand">TraceLedger<span style="color:var(--green)">.</span></span><span class="overline">Local / no model required</span></nav><div class="hero"><h1>Reliability audit.</h1><p>Evidence-linked findings, repair recommendations and regression checks from captured spans. Missing metrics are marked unknown, never zero.</p><div class="summary"><div class="stat"><small>Traces</small><b>{len(traces)}</b></div><div class="stat"><small>High</small><b>{counts["high"]}</b></div><div class="stat"><small>Medium</small><b>{counts["medium"]}</b></div><div class="stat"><small>Info</small><b>{counts["info"]}</b></div></div></div>{checks}<div class="filters" aria-label="Filter findings"><button data-filter="all" aria-pressed="true">All</button><button data-filter="high">High</button><button data-filter="medium">Medium</button><button data-filter="info">Info</button></div>{"".join(trace_panels)}<footer>Reports omit raw prompts, URLs, tool arguments and results. Rule-based findings are not proof of hallucination or causal waste. Only the fixture adapter assumes fixture URL equivalence.</footer></main><script>document.querySelectorAll('[data-filter]').forEach(b=>b.addEventListener('click',()=>{{document.querySelectorAll('[data-filter]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));document.querySelectorAll('[data-level]').forEach(x=>x.hidden=b.dataset.filter!=='all'&&x.dataset.level!==b.dataset.filter)}}));</script>''' + DOCUMENT_END

def load(path):
    with Path(path).open(encoding="utf-8") as fp: return audit(json.load(fp))

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    a=sub.add_parser("audit",help="Audit one or more captured JSON files")
    a.add_argument("inputs",nargs="+")
    a.add_argument("--json-out",type=Path)
    a.add_argument("--html-out",type=Path)
    g=sub.add_parser("compare",help="Regression gate for equivalent runs")
    g.add_argument("baseline");g.add_argument("candidate")
    g.add_argument("--same-workload",action="store_true",required=True,help="Confirm identical workload and evaluation criteria")
    g.add_argument("--max-token-growth",type=float,default=.05)
    g.add_argument("--max-latency-growth",type=float,default=.15)
    g.add_argument("--max-cost-growth",type=float,default=.05)
    g.add_argument("--json-out",type=Path);g.add_argument("--html-out",type=Path)
    args=parser.parse_args(argv)
    try:
        if args.command=="audit":
            reports=[load(p) for p in args.inputs]
            result={"schema":"traceledger.audit.batch.v1","reports":reports}
            gate=None
        else:
            import math
            limits=[args.max_token_growth,args.max_latency_growth,args.max_cost_growth]
            if any(not math.isfinite(x) or x<0 for x in limits):raise AuditInputError("Growth tolerances must be finite and non-negative")
            reports=[load(args.baseline),load(args.candidate)]
            gate=compare(*reports,max_token_growth=limits[0],max_latency_growth=limits[1],max_cost_growth=limits[2])
            result={"schema":"traceledger.regression.v1","gate":gate,"reports":reports}
        output=json.dumps(result,ensure_ascii=False,indent=2)+"\n"
        if args.json_out:
            args.json_out.parent.mkdir(parents=True,exist_ok=True);args.json_out.write_text(output,encoding="utf-8")
        else:print(output,end="")
        if args.html_out:
            args.html_out.parent.mkdir(parents=True,exist_ok=True);args.html_out.write_text(render_report(reports,gate),encoding="utf-8")
        return 0 if not gate or gate["status"]=="pass" else 1 if gate["status"]=="fail" else 2
    except json.JSONDecodeError as exc:
        print(f"TraceLedger: invalid JSON at line {exc.lineno}, column {exc.colno}",file=sys.stderr);return 2
    except AuditInputError as exc:
        print(f"TraceLedger: {exc}",file=sys.stderr);return 2
    except (ValueError, OSError):
        # Unexpected input conversion or filesystem details may contain secrets.
        print("TraceLedger: invalid trace value or unreadable/unwritable file",file=sys.stderr);return 2

if __name__=="__main__":
    raise SystemExit(main())
