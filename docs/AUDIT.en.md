# TraceLedger reliability toolkit

[简体中文](AUDIT.zh-CN.md) · [日本語](AUDIT.ja.md) · [한국어](AUDIT.ko.md)

TraceLedger retains the original Sentry citation-checking challenge and adds a reusable, offline reliability audit. The audit needs Python 3.10+ and no API key, database, network or third-party package.

## Quick start

```bash
python -m agent_app.audit_cli audit traces/buggy_spans.json traces/fixed_spans.json --json-out out/audit.json --html-out out/audit.html
python -m agent_app.audit_cli compare traces/buggy_spans.json traces/fixed_spans.json --same-workload --json-out out/gate.json --html-out out/gate.html
```

Open the HTML report in a browser. Filter findings by severity and expand the evidence span IDs and repair recommendations. The JSON is machine-readable for CI and other tools. The comparison gate returns 0 for pass, 1 for regression, 2 for invalid/inconclusive input. Only compare the same workload and evaluation criteria. Defaults: tokens and cost may increase at most 5%, latency 15%, recorded correctness must not drop. Override with `--max-token-growth`, `--max-cost-growth`, `--max-latency-growth` (fractions).

## Supported inputs

- TraceLedger capture (`spans`).
- Sentry-style span arrays or wrapped `items` with scalar or typed attributes.
- OTLP JSON (`resourceSpans[].scopeSpans[].spans[]`).

A file can contain multiple trace IDs; analysis isolates them. A comparison currently requires one trace per file. Model/tool operation and token attributes use GenAI conventions. Missing telemetry is explicitly unknown.

For external agents, optionally instrument:

| Attribute | Meaning |
|---|---|
| `traceledger.http.attempts` | Actual number of HTTP attempts for a tool span |
| `traceledger.cache.hit` | Boolean, whether result came from cache |
| `traceledger.request.identity` | Stable application-defined identity for idempotent GET reads; include auth scope, arguments and freshness semantics |
| `traceledger.evaluation.total` / `traceledger.evaluation.correct` | External evaluator's total/correct counts on the agent span |

The audit checks context expansion, oversized results, permanent HTTP failures with multiple attempts, repeated equivalent reads, repeated failed reads, tool failures, recorded quality gaps, incomplete execution, absent parents and missing token accounting. Findings link to span IDs and have machine-readable repair recipe identifiers. Recommendations are not automatic code modifications.

## Evidence and limits

The bundled simulated capture produces 12 findings before and 1 informational finding after; all four regression checks pass. Existing token and cost figures are from the original challenge, not a new 100× performance claim. The remaining failed source (HTTP 404) is expected. Rule-based signals do not prove hallucination, causal savings, or production readiness. Recorded correctness is external evidence, not independently evaluated by this audit. Raw sensitive data remain in original captures; the audit reports omit prompts, URLs, arguments and results. No data are transmitted. Review/export reports appropriately.

## Next steps

Integrate real agent traces, independent evaluations and paired workloads; use the gate in CI. More adapters and automated source-level repair are future work.

`python benchmark_audit.py --copies 1000`
