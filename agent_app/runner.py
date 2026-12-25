"""Glue for running one scenario and saving its captured trace + metrics."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .agent import RunResult, TraceLedgerAgent
from .config import AgentConfig, DEFAULT_MODEL, DEFAULT_PROVIDER, PROFILES
from .fixtures import FixtureBackend
from .llm import LiveLLMClient, SimulatedLLM
from .metrics import build_capture
from .scripts_sim import SCRIPTS
from .tracing import TraceRecorder, flush_tracing
from .webtool import WebTool


@dataclass
class ScenarioRun:
    result: RunResult
    capture: dict
    metrics: dict
    trace_path: Path


def make_llm(
    scenario: str,
    mode: str,
    model: str,
    time_scale: float,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
):
    if mode == "live":
        key = api_key or os.environ.get("OPENAI_API_KEY", "")
        if not key:
            raise SystemExit(
                "--mode live needs OPENAI_API_KEY (any OpenAI-compatible key). "
                "Use the default --mode simulated for a zero-cost offline run."
            )
        base = base_url or os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1"
        return LiveLLMClient(api_key=key, base_url=base, model=model)
    return SimulatedLLM(
        script=SCRIPTS[scenario],
        scenario=scenario,
        model=model,
        time_scale=time_scale,
    )


def run_scenario(
    scenario: str,
    *,
    mode: str = "simulated",
    model: str = DEFAULT_MODEL,
    time_scale: float = 1.0,
    recorder: TraceRecorder,
    capture_transport: str,
    out_dir: Path,
    api_key: Optional[str] = None,
    base_url: Optional[str] = None,
    conversation_id: Optional[str] = None,
    config_override: Optional[AgentConfig] = None,
) -> ScenarioRun:
    config = config_override if config_override is not None else PROFILES[scenario]
    if config.scenario != scenario:
        raise ValueError('Configuration scenario must match the planner scenario')
    backend = FixtureBackend()
    backend.reset()
    # In simulated mode the web tool sleeps for the latency model; in live mode
    # the bundled fixture lookup is instant and real LLM latency is measured.
    tool_time_scale = time_scale if mode == "simulated" else 0.0
    web_tool = WebTool(backend, config, time_scale=tool_time_scale)
    llm = make_llm(scenario, mode, model, time_scale, api_key=api_key, base_url=base_url)

    agent = TraceLedgerAgent(
        config=config,
        web_tool=web_tool,
        llm=llm,
        mode=mode,
        model=model,
        provider=DEFAULT_PROVIDER,
    )
    result = agent.run(conversation_id=conversation_id)
    flush_tracing(timeout=15.0)

    spans = recorder.spans_for_conversation(result.conversation_id)
    environment = f"traceledger-{mode}"
    capture = build_capture(
        spans,
        scenario=scenario,
        mode=mode,
        model=model,
        conversation_id=result.conversation_id,
        capture_transport=capture_transport,
        environment=environment,
    )

    traces_dir = Path(out_dir) / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)
    trace_path = traces_dir / f"{scenario}_spans.json"
    trace_path.write_text(json.dumps(capture, ensure_ascii=False, indent=2), encoding="utf-8")

    return ScenarioRun(
        result=result,
        capture=capture,
        metrics=capture["metrics"],
        trace_path=trace_path,
    )
