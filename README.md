# TraceLedger — a citation-checking research agent traced with Sentry Agent Tracing

[English](docs/AUDIT.en.md) · [简体中文](docs/AUDIT.zh-CN.md) · [日本語](docs/AUDIT.ja.md) · [한국어](docs/AUDIT.ko.md)

## V3: Verified source-policy repair

TraceLedger now includes a concrete, trace-driven repair adapter for the bundled fixture research agent. It diagnoses a deliberately degraded source policy, generates a reviewable patch, replays the same six-claim workload in separate credential-free subprocesses, and validates the patch against evidence, quality and resource-regression checks. The candidate policy is parsed, never executed, and the original policy remains unchanged.

```bash
pip install -r requirements.txt
python run_repair.py --out-dir repair-output
git apply --check repair-output/validated.patch
```

The [sample repair report](results/repair-example/repair-report.html), [machine-readable verdict](results/repair-example/repair-report.json), and [validated diff](results/repair-example/validated.patch) demonstrate the loop. The sample uses the **same fixed planner** on both sides, with an intentionally degraded tool policy. It is a real SDK trace of a simulated fixture workload, not arbitrary source repair or a live-model benchmark.

## New: Offline reliability audit

Beyond the original challenge, TraceLedger can now diagnose captured Agent traces and check for regressions without a model or network. Supports local TraceLedger/Sentry-style spans and OTLP JSON, with trace-scoped findings, evidence span IDs, repair recommendations and portable HTML/JSON reports.

```bash
python -m agent_app.audit_cli audit traces/buggy_spans.json traces/fixed_spans.json --html-out out/audit.html --json-out out/audit.json
python -m agent_app.audit_cli compare traces/buggy_spans.json traces/fixed_spans.json --same-workload --html-out out/gate.html --json-out out/gate.json
```

The existing captures produce **12 findings → 1 informational finding**, with all four comparison checks passing. The [sample reliability report](results/reliability-audit.html) is generated from those checked-in traces; download/open locally. Missing telemetry is unknown, not zero. The audit does not automatically alter code or certify correctness. See the [integration guide](docs/AUDIT.en.md).

## Explore the demo

- [Interactive overview](index.html) — static preview, ready for a Pages deployment.
- [Captured trace report](results/dashboard.html) · [Reliability audit](results/reliability-audit.html) · [Verified repair](results/repair-example/repair-report.html).

![Before/after trace waterfall from actual local SDK captures](screenshots/01_trace_waterfall_comparison.png)

![Measured token and latency comparison](screenshots/02_token_latency_before_after.png)

## V4.1: Independent review follow-up

Missing, malformed, or incomplete provider usage is now **unknown**, not zero. The live agent stops before another paid model turn if its token budget can no longer be enforced; reports and regression gates preserve unknown token/cost values. Explicitly measured zero remains zero. An estimated USD price is recorded only when the response model and pricing are known. Standard Sentry failure statuses (including deadline exceeded) are recognized; unsupported full transaction envelopes are rejected instead of silently losing the root span. A server-required Retry-After longer than the delay budget ends the request instead of retrying early, and invalid/empty model replies produce an incomplete error result, and incomplete live CLI runs write reports then exit nonzero. Custom repair diffs now identify the selected source relative to the appropriate application directory; source files are never modified automatically.

## Compatibility and hardening

New captures use `traceledger.trace_capture.v2` and `traceledger.*` attributes. All local readers normalize the misspelled v1 keys and former USD fields without rewriting archived captures; canonical fields take precedence. Sentry GenAI token usage remains on `gen_ai.usage.*`, while the project's own estimated USD values are explicitly named. Sentry's native Model Cost widget uses token usage and its pricing data ([Sentry documentation](https://docs.sentry.io/product/agents/dashboards/)).

Live mode accepts a validated optional `claim_id` alongside `focus`; ambiguous paraphrases without an ID are not guessed. Provider responses have bounded size, retry count and delays; a server minimum wait that exceeds the configured cap stops retries. Redirects are rejected and errors omit provider bodies. Retry of a model POST on 429/5xx can incur another billed request. The simulated tool schema remains unchanged so the original token benchmark is reproducible.

Install with `pip install .` (add `.[charts]` for plotting or `.[dev,charts]` for development). Commands: `traceledger-demo`, `traceledger-audit`, `traceledger-repair`. CI is configured for Python 3.10–3.13 with offline tests and CLI smoke checks. CI runs Ruff syntax/name checks and targeted mypy checks on the migrated telemetry, claims, config, LLM and audit modules. Full-project mypy adoption is incremental.

Entry for the **Sentry Agent Tracing Challenge** (`#sentrychallenge`, DEV Community).

TraceLedger takes a short draft memo made of numbered claims with one cited source
URL each, verifies every claim against its cited source with a `web_fetch` tool,
and writes a cited verdict report (`supported` / `contradicted` / `unsupported` /
`unavailable`). It handles the messy parts of real research: duplicate URL
spellings, truncated preview pages, a permanent HTTP 404, and transient 429 / 503
responses.

What makes it a debugging story: the repo contains **two profiles of the same
agent** — a naive baseline (`--scenario buggy`, BEFORE) and the fixed version
(`--scenario fixed`, AFTER) — and every run emits **real `sentry-sdk` 3.x Agent
Tracing spans** (`gen_ai.invoke_agent` / `gen_ai.chat` / `gen_ai.execute_tool`,
`gen_ai.usage.*` token attributes, `traceledger.cost.*_usd` estimated-USD attributes,
`gen_ai.conversation.id` for Conversations). The spans are captured to JSON
locally with a custom Transport, and — as soon as `SENTRY_DSN` is set — the same
SDK envelopes are sent to Sentry automatically through the SDK's own
`HttpTransport`.

> **No API key, no network, no cost needed.** `--mode simulated` (the default)
> uses scripted model turns and a bundled fixture web corpus with a deterministic
> latency model, so you can run the whole BEFORE/AFTER experiment in ~25 seconds
> and reproduce the token counts, tool counts and verdicts below (wall-clock duration varies). `--mode live` swaps in a real
> OpenAI-compatible LLM if you want live model calls.

---

## Measured before / after (canonical `--mode simulated` run)

From `results/metrics.json`, computed from the real sentry-sdk spans in
`traces/buggy_spans.json` and `traces/fixed_spans.json`:

| Metric | Buggy (before) | Fixed (after) | Change |
| --- | ---: | ---: | ---: |
| End-to-end latency (`invoke_agent` span) | 14,179 ms | 8,208 ms | **−42.1%** |
| Input tokens (sum over turns) | 22,984 | 3,633 | **−84.2%** |
| Output tokens | 683 | 959 | +40.4% |
| Total tokens | 23,667 | 4,592 | **−80.6%** |
| Estimated cost per run (USD) | $0.003858 | $0.001121 | **−70.9%** |
| Tool calls (`execute_tool` spans) | 10 | 6 | −40.0% |
| Failed tool calls (status = `error`) | 3 | 1 | −66.7% |
| HTTP attempts | 18 | 7 | −61.1% |
| Retry attempts | 8 | 2 | −75.0% |
| Duplicate fetches (same canonical URL) | 5 | 0 | −100.0% |
| Cache hits | 0 | 1 | — |
| Correct verdicts (of 6) | 3 | 6 | **+100%** |
| Distinct sources cited | 2 | 4 | +100% |

Per-turn input tokens (context growth):

| Turn | Buggy | Fixed |
| ---: | ---: | ---: |
| 1 | 549 | 549 |
| 2 | 6,102 | 1,234 |
| 3 | 6,638 | 1,850 |
| 4 | 9,695 | — |

Costs are **estimated list-price USD for the measured token counts** at assumed
`gpt-4o-mini` rates of $0.15 / 1M input tokens and $0.60 / 1M output tokens
(edit `PRICING_USD_PER_MILLION` in `agent_app/config.py` to change the
assumption). They are not a provider quote; Sentry's own Model Cost widget uses
its own pricing database.

Latency is wall-clock time, so a re-run on the same machine varies by a few
milliseconds; token counts, tool calls and verdicts are deterministic in
simulated mode.

---

## Quick start

```bash
pip install -r requirements.txt        # sentry-sdk>=3, matplotlib
python run_demo.py --scenario both     # simulated, offline, zero cost (~25 s)
```

That single command:

1. runs the **buggy** profile and the **fixed** profile with real
   `sentry-sdk` Agent Tracing spans,
2. captures the spans to `traces/buggy_spans.json` and `traces/fixed_spans.json`,
3. writes `results/metrics.json` and `results/before_after_report.md`,
4. renders the charts in `screenshots/` from the captured JSON,
5. writes an offline interactive `results/dashboard.html` and per-scenario
   citation reports. Open the HTML in any browser; no server or CDN is needed.

Want to see the spans in Sentry? Create a free Sentry Developer project
(which includes Agent Tracing) and pass its DSN:

```bash
SENTRY_DSN=https://<key>@<org>.ingest.sentry.io/<project> python run_demo.py --scenario both
```

With `SENTRY_DSN` set the same envelopes go to your project
(`environment=traceledger-simulated`): **Dashboards → AI Agents** (Overview,
Models, Tools), the **AI Spans** view of each trace, and **Conversations**
(each run uses one `gen_ai.conversation.id`).

Faster smoke run (skip most simulated sleeps):

```bash
python run_demo.py --scenario both --time-scale 0.1   # ~2.5 s, same tokens/tool counts
```

Live model calls (optional, costs money — needs any OpenAI-compatible API key):

```bash
OPENAI_API_KEY=sk-... python run_demo.py --mode live --scenario fixed
# optional: OPENAI_BASE_URL=..., TRACELEDGER_MODEL=... (or --model)
```

In live mode the model calls hit your endpoint while `web_fetch` still reads the
bundled fixture corpus, so the 404 / partial-page / 429 / 503 behaviours stay
reproducible. Fixture lookups are instant in live mode; the LLM latency and token
counts are real. The model's original final response remains in its chat span.
The authoritative citation report and root-span verdict metrics are built from
actual tool evidence, not the scripted baseline or unchecked model prose.
If a live model stops before all claims have evidence, the report explicitly
shows NOT CHECKED and uses finish reason `incomplete_evidence`.

Run the tests:

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q      # 33 tests, including evidence-integrity regressions
```

---

## What is in the box

```
traceledger-sentry/
├── run_demo.py                 # CLI: --scenario buggy|fixed|both, --mode simulated|live
├── agent_app/
│   ├── config.py               # buggy/fixed profiles, latency model, pricing assumptions
│   ├── claims.py               # the draft memo: 6 claims + cited URLs + expected verdicts
│   ├── fixtures.py             # bundled fixture web corpus (200 / partial / 404 / 429 / 503)
│   ├── webtool.py              # web_fetch: URL normalisation, TTL cache, retry policy, error kinds
│   ├── llm.py                  # SimulatedLLM (scripted) + LiveLLMClient (OpenAI-compatible)
│   ├── scripts_sim.py          # scripted model turns for the buggy and fixed profiles
│   ├── verdict.py              # claim assessment + report rendering
│   ├── tracing.py              # sentry-sdk setup, local capture Transport, Tee Transport
│   ├── agent.py                # the agent loop + gen_ai.* span instrumentation
│   ├── metrics.py              # metrics computed from captured spans
│   ├── reporting.py            # results/metrics.json + before_after_report.md
│   ├── dashboard.py            # offline HTML viewer for trace timelines and verdicts
│   └── charts.py               # matplotlib charts from traces/*.json
├── tests/                      # pytest: schema, retry/cache policy, metrics, live client, DSN tee
├── traces/                     # captured span JSON from the canonical run
│   ├── buggy_spans.json
│   └── fixed_spans.json
├── results/
│   ├── metrics.json            # all measured numbers + deltas
│   ├── before_after_report.md
│   └── dashboard.html          # portable viewer generated from SDK captures
├── screenshots/                # rendered from traces/*.json (local SDK captures, not Sentry UI)
│   ├── 01_trace_waterfall_comparison.png
│   ├── 02_token_latency_before_after.png
│   ├── 03_architecture_diagram.png
│   └── 04_metrics_table.png
├── requirements.txt · requirements-dev.txt · LICENSE (MIT)
```

---

## How the Sentry Agent Tracing instrumentation works

Manual instrumentation for `sentry-sdk` **3.x** (the repo is tested against
3.1.0), following the official *Agent Tracing → Manual instrumentation* docs:

```
invoke_agent TraceLedger              sentry.op=gen_ai.invoke_agent  (segment root)
├── chat gpt-4o-mini                  sentry.op=gen_ai.chat
├── execute_tool web_fetch            sentry.op=gen_ai.execute_tool
├── chat gpt-4o-mini
├── execute_tool web_fetch
└── ...
```

* **Conversation correlation** — `sentry_sdk.new_scope()` sets
  `gen_ai.conversation.id` on the scope and `sentry_sdk.new_trace()` gives each
  run its own trace. Every agent, chat and tool span in that run carries the
  conversation id, so the run replays in the **Conversations** view.
  A demo user (`traceledger-demo`) is attached with `scope.set_user`.
* **Chat spans** carry `gen_ai.request.model`, `gen_ai.response.model`,
  `gen_ai.provider.name`, `gen_ai.system_instructions`,
  `gen_ai.tool.definitions`, `gen_ai.input.messages` / `gen_ai.output.messages`
  (Sentry `{role, parts}` format with `text` / `tool_call` /
  `tool_call_response` parts), `gen_ai.response.finish_reasons`,
  `gen_ai.usage.input_tokens` / `output_tokens` / `total_tokens`, and
  `traceledger.cost.input_usd` / `output_usd` / `total_usd` (estimated USD).
* **Tool spans** carry `gen_ai.tool.name`, `gen_ai.tool.description`,
  `gen_ai.tool.call.arguments`, `gen_ai.tool.call.result`, `url.full`,
  `http.request.method`, `http.response.status_code`, plus TraceLedger
  attributes `traceledger.cache.hit`, `traceledger.http.attempts`,
  `traceledger.url.canonical`, `traceledger.source.truncated`.
  Failed tools set `span.status = "error"`, a low-cardinality `error.type`
  and `sentry.status.message` (this is what populates the Tool Errors widget).
* **Root span** carries the memo's claim/verdict summary
  (`traceledger.verdicts`, `traceledger.claims.correct`, `traceledger.citations`,
  `traceledger.scenario`, `traceledger.finish_reason`).
* **Privacy** — no real personal data is collected. Content capture is set
  explicitly with `data_collection={"gen_ai": {"inputs": True, "outputs": True}}`.
  (In SDK 3.x prompt/response content is captured by default and the old
  `send_default_pii` option no longer exists; the fixture corpus is fictional.)
* **Transports** — `LocalCaptureTransport` records every envelope the SDK would
  send into JSON (used when `SENTRY_DSN` is unset); `TeeTransport` records the
  same spans locally **and** forwards the unmodified envelopes through the SDK's
  `HttpTransport` when `SENTRY_DSN` is set.

---

## The BEFORE vs AFTER experiment

Both scenarios run the same `TraceLedgerAgent` loop over the same 6 claims and
the same fixture corpus. Only the `AgentConfig` profile and what the scripted
planner does with its context differ.

**What went wrong (buggy baseline)**

1. **Duplicate fetches** — the draft cites the report twice with different URL
   spellings (`http://www…/?utm_source=newsletter#latency` and
   `https://…/`). Without URL normalisation or a cache the agent fetches the same
   page again and again: 10 tool calls, 5 duplicate fetches, 18 HTTP attempts.
2. **Blind retries on a permanent 404** — the legacy source returns HTTP 404, and
   the baseline retries it 3 times per call, on three separate turns: 3 failed
   `execute_tool` spans, 9 wasted HTTP attempts, ~1.16 s per failed call.
3. **Oversized context** — full raw page bodies are appended to the transcript
   and re-sent on every turn. Input tokens go 549 → 6,102 → 6,638 → 9,695
   (22,984 total); the largest single tool result is 9,637 characters.
4. **Missing error classification** — every failure is a generic
   `ToolExecutionError` with a raw message, so Tool Errors cannot separate a
   permanent missing page from an outage.
5. **Wrong conclusions** — the truncated docs preview (no "40%" figure in it)
   is treated as complete evidence for C3, and the last two claims are never
   checked: 3/6 verdicts correct, 2 sources cited.

**How it was fixed**

1. **URL normalisation + 5-minute TTL cache** in `web_fetch` (lowercase host,
   drop `www.`, force https, strip fragments and `utm_*`/`ref` params, collapse
   slashes, strip trailing slash). The second spelling of the report is served
   from cache in 2.9 ms with 0 network attempts (`cache hit` in the trace).
2. **Retry only transient statuses** (429, 5xx) with exponential backoff and
   `Retry-After` support; **fail fast on 404**. The 429 and 503 sources succeed
   on attempt 2; the 404 becomes a single, fast failed span (186 ms, `error.type=http_404`,
   `traceledger.error.kind=not_found`).
3. **Focus passages instead of whole pages** — `web_fetch(url, focus=claim)`
   returns only the 1–2 sentences relevant to the claim. Tool results drop from
   9,637 max chars to 583; input tokens drop 84% to 3,633, and the largest prompt
   is 1,850 tokens.
4. **Structured error result** — `{"ok": false, "error": {"kind": "not_found",
   "retryable": false, ...}}` and a low-cardinality `error.type`.
5. **Claim ledger + budgets** — the fixed planner is driven by an evidence
   ledger (one fetch per claim, claims with a permanent 404 are not re-fetched),
   with `max_turns=4` and an 8,000-token threshold recorded on the root span
   (checked before another model turn; a single call may cross the threshold).
   Result: 6/6 verdicts correct, 4 distinct sources cited.

---

## Evidence integrity and failure handling

- The ledger matches canonical source URLs and, where provided, verified claim
  IDs. An ambiguous shared URL with no claim focus cannot be assigned by list
  order. A later failed retry cannot erase a successful fetch.
- Missing evidence is reported as **NOT CHECKED** rather than silently omitted;
  a matching failed source is reported as unavailable.
- Malformed URL or focus arguments return a structured error without an HTTP
  attempt. Numeric terms must match as numbers (e.g. 140% is not 40%).
- The fixture-only matching rules are intentionally deterministic, not a general
  semantic entailment engine. Real-world URL aliases need stronger validation.

## Honest notes and limitations

* **Simulated mode is a simulation of the *model* and the *web*, not of the
  tracing.** The model turns are scripted payloads (`agent_app/scripts_sim.py`)
  and the web is a bundled fixture corpus (`agent_app/fixtures.py`). Latencies
  come from a deterministic latency model (`LATENCY_MODEL_MS` in
  `agent_app/config.py`) that sleeps real time, so the durations measured by
  `sentry-sdk` are real wall-clock durations of the simulated work. Token counts
  are estimates from the exact prompt/response text with a documented
  ~4-characters-per-token heuristic. Cost is an estimated list price as noted
  above. The spans themselves are produced by the real `sentry-sdk` 3.x SDK.
* **Charts in `screenshots/` are rendered from `traces/*.json`** — local SDK
  trace captures — and are labelled as such. They are not Sentry UI screenshots;
  run once with your own `SENTRY_DSN` to see the same spans in the Sentry
  Dashboards → AI Agents, AI Spans and Conversations views.
* **The fixture corpus is fictional** (`*.fixture.dev`) and the draft memo's
  claims are illustrative; nothing in the corpus is a factual statement about
  Sentry or any real organisation.
* **`--mode live`** is optional and only swaps the model client; the fixture web
  stays the same so the before/after behaviours are reproducible.

## License

MIT — see [LICENSE](LICENSE).
