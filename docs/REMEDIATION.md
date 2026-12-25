# TraceLedger review remediation / 整改清单

Scope: harden the V3 repair branch, preserve the original challenge and existing traces, and prepare—not publish—the exhibition facade. This working checklist tracks the user-provided review. No new live-provider or Sentry ingest calls were made during testing.

## P0 — correctness

- [x] Canonical `traceledger.*` writers, v2 capture schema; one compatibility adapter normalizes V1 spelling for metrics, audit, charts and dashboard. Canonical values take precedence, including zero/false.
- [x] Estimated USD keys renamed to `traceledger.cost.*_usd`, with legacy cost aliases. Sentry's native GenAI token fields remain unchanged.
- [x] Explicit 6-turn safety cap for BUGGY_CONFIG; positive configuration validation and bounded retries.
- [x] Parse telemetry booleans rather than Python truthiness. Fixture URL normalization limited to known fixture hosts; external read identity requires explicit app-provided scoped key.
- [x] Reject zero/invalid attempts, negative/non-finite TTL/delay, cap retry wait; keep permanent errors terminal in fixed profile.

## P1 — security and reliability

- [x] Live client validates base URLs (HTTP(S), host, no credentials/query/fragment); rejects redirects; bounds success body size, discards error bodies; retries 429/5xx with capped Retry-After/exponential delay. Does not retry ambiguous network failures.
- [x] Recorder bound to each TeeTransport factory instead of global class state. Concurrent global SDK initialization is still not a general per-agent isolation API.
- [x] Narrow CLI validation exceptions; safe field paths and JSON line/column, no raw input.
- [x] Zero-baseline changes show absolute differences; no meaningless percentage.

## P2 — modules, attribution and caching

- [x] Shared `html_ui.py` offline document and readable CSS; standalone report styles preserved.
- [x] Optional live `claim_id` resolves shared-URL ambiguity; validates ID/URL consistency. Normalize whitespace/punctuation for exact focus match; never guess vague paraphrases. Canonical simulated tool schema retained.
- [x] Bounded URL LRU and immutable document sentence/stem index LRU; oversized input bypasses sentence cache. Original fixture evidence extraction and simulated metrics preserved.

## P3 — packaging, typing and tests

- [x] `pyproject.toml` includes installable core, charts/dev extras, demo/audit/repair CLI commands and Ruff/mypy settings; remove manual sys.path hacks.
- [x] LLMClient protocol, normalized span/finding TypedDict contracts.
- [x] CI workflow prepared for Python 3.10–3.13, offline unit/integration and installed-CLI tests. Targeted telemetry/claims/config/LLM/audit mypy check is enforced; full-project mypy still has legacy diagnostics.
- [x] Boundary regressions: old/new telemetry, string false, retry limits (including enormous delay), URL safety, response limits, transient retries, shared URL claim ID, zero-baseline delta, separate transport recorders and safe CLI errors.

## Exhibition facade — preparation only

- [x] Static root `index.html` and links to captured trace/audit/repair reports; Korean hook and four-language docs links.
- [x] 1280×720 social preview (editable SVG and PNG), based on original fixture comparison; README embeds original captured trace charts and installation instructions.
- [ ] Publish GitHub Pages and confirm actual public URL/links. Requires approval.
- [ ] Set repository About, topics, social preview and publish release, or update exhibition entry. Requires approval; no changes made.
- [ ] Remote CI execution verified (workflow needs to run on GitHub).
