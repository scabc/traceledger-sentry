"""Write results/metrics.json, results/before_after_report.md and the CLI summary."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from .config import PRICING_NOTE
from .costs import TOKEN_ESTIMATOR_NOTE
from .metrics import CAPTURE_NOTICE, compare_metrics


def _fmt(value: Any, unit: str) -> str:
    if value is None:
        return "unknown"
    if isinstance(value, float):
        if unit == "USD":
            return f"${value:.6f}"
        if unit == "ms":
            return f"{value:,.0f} ms"
        return f"{value:.2f}"
    if unit == "USD":
        return f"${float(value):.6f}"
    if unit == "ms":
        return f"{int(value):,} ms"
    return f"{int(value):,}"


def _fmt_delta(delta_pct: Optional[float]) -> str:
    if delta_pct is None:
        return "n/a"
    sign = "+" if delta_pct > 0 else ""
    return f"{sign}{delta_pct:.1f}%"


def _fmt_change(row: Dict[str, Any]) -> str:
    """Use a percentage when defined, otherwise a signed absolute difference.

    Older report payloads lack delta_abs; their before/after values still
    allow the fallback. A count uses its unit so +1 is not mistaken for +1%.
    """
    if row["delta_pct"] is not None:
        return _fmt_delta(row["delta_pct"])
    if row.get("before") is None or row.get("after") is None:
        return "unknown"
    delta = row.get("delta_abs", row["after"] - row["before"])
    unit = row["unit"]
    sign = "+" if delta > 0 else ""
    if unit not in {"USD", "ms"} and isinstance(delta, float) and delta.is_integer():
        delta = int(delta)
    amount = _fmt(abs(delta), unit)
    if delta < 0:
        sign = "-"
    if unit not in {"USD", "ms", ""}:
        amount += f" {unit}"
    return f"{sign}{amount} (absolute)"


def write_results(runs: Dict[str, Any], out_dir: Path) -> Dict[str, Any]:
    out_dir = Path(out_dir)
    results_dir = out_dir / "results"
    results_dir.mkdir(parents=True, exist_ok=True)

    scenarios = {name: run.metrics for name, run in runs.items()}
    payload: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "notice": CAPTURE_NOTICE,
        "pricing_note": PRICING_NOTE,
        "token_estimator_note": TOKEN_ESTIMATOR_NOTE,
        "scenarios": scenarios,
        "traces": {
            name: str(Path(run.trace_path).relative_to(out_dir)) for name, run in runs.items()
        },
    }
    if "buggy" in scenarios and "fixed" in scenarios:
        payload["comparison"] = compare_metrics(scenarios["buggy"], scenarios["fixed"])

    metrics_path = results_dir / "metrics.json"
    metrics_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    if "comparison" in payload:
        report = render_markdown_report(payload)
        (results_dir / "before_after_report.md").write_text(report, encoding="utf-8")

    from .dashboard import render_dashboard
    dashboard = render_dashboard(runs)
    (results_dir / "dashboard.html").write_text(dashboard, encoding="utf-8")
    for name, run in runs.items():
        (results_dir / f"{name}_citation_report.txt").write_text(
            run.result.final_answer, encoding="utf-8"
        )
    return payload


def render_markdown_report(payload: Dict[str, Any]) -> str:
    comparison = payload["comparison"]
    buggy = payload["scenarios"]["buggy"]
    fixed = payload["scenarios"]["fixed"]
    lines = [
        "# TraceLedger before/after report",
        "",
        f"_Generated {payload['generated_at']} from local sentry-sdk trace captures "
        "(`traces/buggy_spans.json`, `traces/fixed_spans.json`)._",
        "",
        "> " + CAPTURE_NOTICE,
        "",
        "## Measured metrics",
        "",
        "| Metric | Buggy (before) | Fixed (after) | Change |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in comparison["rows"]:
        lines.append(
            "| {label} | {before} | {after} | {delta} |".format(
                label=row["label"],
                before=_fmt(row["before"], row["unit"]),
                after=_fmt(row["after"], row["unit"]),
                delta=_fmt_change(row),
            )
        )

    lines += [
        "",
        "## Per-turn context growth",
        "",
        "| Turn | Buggy input tokens | Fixed input tokens | Buggy turn latency | Fixed turn latency |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ]
    buggy_turns = buggy.get("tokens_by_turn", [])
    fixed_turns = fixed.get("tokens_by_turn", [])
    for i in range(max(len(buggy_turns), len(fixed_turns))):
        b = buggy_turns[i] if i < len(buggy_turns) else {}
        f = fixed_turns[i] if i < len(fixed_turns) else {}
        b_lat = f"{b['duration_ms']:.0f} ms" if "duration_ms" in b else "—"
        f_lat = f"{f['duration_ms']:.0f} ms" if "duration_ms" in f else "—"
        lines.append(
            f"| {i + 1} | {_fmt(b.get('input_tokens'), 'tokens')} | {_fmt(f.get('input_tokens'), 'tokens')} | "
            f"{b_lat} | {f_lat} |"
        )

    lines += [
        "",
        "## Verdicts",
        "",
        "| Claim | Expected | Buggy | Fixed |",
        "| --- | --- | --- | --- |",
    ]
    from .claims import EXPECTED_VERDICTS

    for cid, expected in EXPECTED_VERDICTS.items():
        lines.append(
            f"| {cid} | {expected} | {buggy.get('verdicts', {}).get(cid, '—')} | "
            f"{fixed.get('verdicts', {}).get(cid, '—')} |"
        )

    lines += [
        "",
        "## Notes",
        "",
        f"- {PRICING_NOTE}",
        f"- {TOKEN_ESTIMATOR_NOTE}",
        "- Latency is the wall-clock duration of the `invoke_agent` root span as "
        "measured by sentry-sdk from the recorded start/end timestamps.",
        "- Raw captures: `traces/buggy_spans.json` and `traces/fixed_spans.json`.",
        "",
    ]
    return "\n".join(lines)


def print_summary(runs: Dict[str, Any]) -> None:
    names = list(runs.keys())
    print("")
    print("TraceLedger — captured Sentry Agent Tracing spans")
    print("=" * 78)
    for name in names:
        m = runs[name].metrics
        print(f"[{name}] conversation_id={m['conversation_id']}  trace_id={m['trace_id']}")
        print(
            f"    latency={m['latency_ms']:.0f} ms  turns={m['turns']}  "
            f"chat_calls={m['chat_calls']}  tool_calls={m['tool_calls']}  "
            f"failed_tool_calls={m['failed_tool_calls']}"
        )
        print(
            f"    tokens: input={_fmt(m['input_tokens'], 'tokens')} output={_fmt(m['output_tokens'], 'tokens')} "
            f"total={_fmt(m['total_tokens'], 'tokens')}  est_cost={_fmt(m['estimated_cost_total_usd'], 'USD')}"
        )
        print(
            f"    http_attempts={m['http_attempts']}  retries={m['retry_attempts']}  "
            f"cache_hits={m['cache_hits']}  duplicate_fetches={m['duplicate_fetches']}  "
            f"wrong_or_missing_verdicts={m['claims_total'] - m['claims_correct']}"
        )
    if "buggy" in runs and "fixed" in runs:
        comp = compare_metrics(runs["buggy"].metrics, runs["fixed"].metrics)
        print("-" * 78)
        print("Before (buggy) -> After (fixed)")
        for row in comp["rows"]:
            print(
                f"    {row['label']:<26} {_fmt(row['before'], row['unit']):>16} -> "
                f"{_fmt(row['after'], row['unit']):>16}  ({_fmt_change(row)})"
            )
    print("=" * 78)
