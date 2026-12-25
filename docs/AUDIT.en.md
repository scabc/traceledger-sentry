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

## V3: Verified repair lab

```bash
pip install -r requirements.txt
python run_repair.py --out-dir repair-output
git apply --check repair-output/validated.patch
```

This runnable repair adapter deliberately starts from a degraded **source policy** (`repair_lab/policy.py`), not the original challenge's buggy planner. It uses the same fixed planner, six claims, simulated model and fresh fixture backend for both executions. The baseline audit links findings to predefined, allowlisted literal edits: canonical read caching, transient-only retry/error classification, and focused tool excerpts. Candidate text is parsed as data; never imported, executed, or used to run commands. A separate temporary working directory and subprocess without provider credentials runs each replay; this is process isolation, not a general untrusted-code sandbox.

The patch is only labeled validated if every targeted actionable finding disappears, no new high/medium finding appears, all six independently specified fixture verdicts match, the run completes, and token/cost/latency/quality comparison passes. Reports include evidence span IDs, source and candidate hashes, raw fictional captures, an escaped HTML report and a unified diff. The original source remains unchanged. Existing output directories are refused. Review the diff and source digest before applying it yourself. The adapter does not automatically repair arbitrary repositories or publish changes. Exit 0 validated, 1 rejected, 2 no applicable patch/error. Time scale defaults to 0.1; timing varies.

## V4 review hardening

New writes use `traceledger.trace_capture.v2`, `traceledger.*` and `traceledger.cost.{input,output,total}_usd`. V1 misspellings and USD aliases are normalized by all local readers; archived captures remain unchanged. Live calls accept optional explicit `claim_id`, normalized formatting for focus, and do not guess semantic paraphrases. Validate base URLs, cap response bytes and retry delays, reject redirects, and omit provider error bodies. Install via `pip install .`; use optional `.[charts]` and `.[dev,charts]`. See [remediation checklist](REMEDIATION.md) for verification and pending publication steps.

## V4.1 independent review follow-up

Missing or invalid model usage remains unknown in the capture, report and gate; explicit zero is preserved. A budgeted live agent stops before another model turn if usage is unknown. Estimated USD is omitted if the response model/price is unknown. Standard Sentry failure statuses (including deadline exceeded) are recognized; whole Sentry transaction envelopes must be exported as root and child spans first. Retry-After greater than the delay budget aborts the retry instead of shortening the server wait. Malformed/empty model replies produce an incomplete error report. For a custom `--policy` file, check the report's `source` and `patch_base` and apply the patch from that working directory or from the selected policy's parent as indicated.
