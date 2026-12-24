"""TraceLedger — a citation-checking research agent instrumented with Sentry Agent Tracing.

The package is intentionally small and dependency-light: the only runtime
dependency is ``sentry-sdk`` (3.x) for Agent Tracing (``gen_ai.*`` spans).
``matplotlib`` is optional and only used to render charts from captured traces.
"""

__version__ = "1.0.0"

AGENT_NAME = "TraceLedger"
PIPELINE_NAME = "traceledger-citation-check"
