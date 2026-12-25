#!/usr/bin/env python3
"""TraceLedger demo — run the citation-checking agent with Sentry Agent Tracing.

Examples
--------
    python run_demo.py --scenario both                 # simulated, offline, zero cost
    python run_demo.py --scenario buggy                # BEFORE only
    python run_demo.py --scenario fixed                # AFTER only
    SENTRY_DSN=https://... python run_demo.py --scenario both   # also ships spans to Sentry
    OPENAI_API_KEY=sk-... python run_demo.py --mode live --scenario fixed

By default (``--mode simulated``) no network and no LLM API calls are made:
the model turns are scripted and the web content comes from bundled fixture
pages. Real ``sentry-sdk`` 3.x spans (``gen_ai.*``) are emitted, measured and
captured to ``traces/<scenario>_spans.json``. If ``SENTRY_DSN`` is set, the
same envelopes are also sent to Sentry through the SDK's own transport, so the
run shows up under Dashboards -> AI Agents, the AI Spans view and Conversations.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import sentry_sdk

from agent_app.config import DEFAULT_MODEL
from agent_app.reporting import print_summary, write_results
from agent_app.runner import run_scenario
from agent_app.tracing import TraceRecorder, init_tracing


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="run_demo.py",
        description="TraceLedger — citation-checking research agent traced with Sentry Agent Tracing",
    )
    parser.add_argument(
        "--scenario",
        choices=["buggy", "fixed", "both"],
        default="both",
        help="run the BEFORE (buggy) profile, the AFTER (fixed) profile, or both (default: both)",
    )
    parser.add_argument(
        "--mode",
        choices=["simulated", "live"],
        default="simulated",
        help="simulated = offline scripted model + fixture web (default, zero cost); "
        "live = real OpenAI-compatible LLM calls (needs OPENAI_API_KEY)",
    )
    parser.add_argument(
        "--model",
        default=os.environ.get("TRACELEDGER_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or DEFAULT_MODEL,
        help=f"model id used on chat spans (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--time-scale",
        type=float,
        default=float(os.environ.get("TRACELEDGER_TIME_SCALE", "1.0")),
        help="multiplier for the simulated latency model sleeps (default 1.0; 0 = no sleep)",
    )
    parser.add_argument(
        "--out-dir",
        default=str(Path.cwd()),
        help="directory for traces/, results/, screenshots/ (default: the current working directory)",
    )
    parser.add_argument(
        "--no-charts",
        action="store_true",
        help="skip rendering the PNG charts (matplotlib)",
    )
    parser.add_argument(
        "--openai-base-url",
        default=os.environ.get("OPENAI_BASE_URL") or None,
        help="base URL for --mode live (default: https://api.openai.com/v1)",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    out_dir = Path(args.out_dir).resolve()
    mode = args.mode

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if mode == "live" and not api_key:
        print(
            "error: --mode live needs OPENAI_API_KEY (any OpenAI-compatible key).\n"
            "       Use the default --mode simulated for a zero-cost offline run.",
            file=sys.stderr,
        )
        return 2

    recorder = TraceRecorder()
    capture_transport = init_tracing(recorder, mode=mode)

    print(f"TraceLedger demo · mode={mode} · model={args.model} · sentry-sdk={sentry_sdk.VERSION}")
    print(f"capture transport: {capture_transport}")
    if capture_transport.startswith("local-capture + sentry-ingest"):
        print("SENTRY_DSN is set → the same envelopes are sent to your Sentry project "
              "(Dashboards → AI Agents / AI Spans / Conversations).")
    else:
        print("SENTRY_DSN is not set → spans are captured to local JSON only (no network).")

    scenarios = ["buggy", "fixed"] if args.scenario == "both" else [args.scenario]
    runs = {}
    for scenario in scenarios:
        run = run_scenario(
            scenario,
            mode=mode,
            model=args.model,
            time_scale=args.time_scale,
            recorder=recorder,
            capture_transport=capture_transport,
            out_dir=out_dir,
            api_key=api_key or None,
            base_url=args.openai_base_url,
        )
        runs[scenario] = run
        print(
            f"  [{scenario}] conversation_id={run.result.conversation_id} "
            f"trace_id={run.result.trace_id} → {run.trace_path}"
        )

    write_results(runs, out_dir)

    if "buggy" in runs and "fixed" in runs and not args.no_charts:
        try:
            from agent_app.charts import generate_all_charts

            charts = generate_all_charts(out_dir / "traces", out_dir / "screenshots")
            for chart in charts:
                print(f"  chart: {chart}")
        except ImportError:
            print("  matplotlib is not installed — skipping charts "
                  "(pip install matplotlib to regenerate screenshots/*.png)")

    print_summary(runs)

    if "buggy" in runs and "fixed" in runs:
        print(f"Report: {out_dir / 'results' / 'before_after_report.md'}")
    print(f"Metrics: {out_dir / 'results' / 'metrics.json'}")
    print(f"Dashboard: {out_dir / 'results' / 'dashboard.html'}")
    if mode == "live" and any(run.result.finish_reason != "complete" for run in runs.values()):
        print("Live run incomplete; inspect the captured report.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
