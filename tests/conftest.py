"""Shared pytest fixtures for the TraceLedger test suite."""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent_app.runner import run_scenario  # noqa: E402
from agent_app.tracing import TraceRecorder, init_tracing  # noqa: E402


@pytest.fixture(scope="session")
def tracer() -> TraceRecorder:
    recorder = TraceRecorder()
    init_tracing(recorder, mode="simulated", dsn="")
    return recorder


@pytest.fixture
def run_scenario_fn(tracer, tmp_path):
    """Run one scenario with a tiny time scale and a temporary out dir."""
    counter = {"n": 0}

    def _run(scenario: str, *, time_scale: float = 0.02, mode: str = "simulated",
             model: str = "gpt-4o-mini", **kwargs):
        counter["n"] += 1
        out_dir = tmp_path / f"run_{scenario}_{counter['n']}"
        out_dir.mkdir(parents=True, exist_ok=True)
        conversation_id = kwargs.pop(
            "conversation_id", f"pytest-{scenario}-{uuid.uuid4().hex[:10]}"
        )
        return run_scenario(
            scenario,
            mode=mode,
            model=model,
            time_scale=time_scale,
            recorder=tracer,
            capture_transport="pytest local capture",
            out_dir=out_dir,
            conversation_id=conversation_id,
            **kwargs,
        )

    return _run


@pytest.fixture
def both_runs(run_scenario_fn):
    buggy = run_scenario_fn("buggy")
    fixed = run_scenario_fn("fixed")
    return {"buggy": buggy, "fixed": fixed}
