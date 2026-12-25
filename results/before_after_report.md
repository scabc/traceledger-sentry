# TraceLedger before/after report

_Generated 2026-12-24T13:16:00.197256+00:00 from local sentry-sdk trace captures (`traces/buggy_spans.json`, `traces/fixed_spans.json`)._

> Local capture of real sentry-sdk 3.x Agent Tracing envelopes via a custom Transport. This is NOT a Sentry UI screenshot.

## Measured metrics

| Metric | Buggy (before) | Fixed (after) | Change |
| --- | ---: | ---: | ---: |
| End-to-end latency | 14,179 ms | 8,208 ms | -42.1% |
| Input tokens | 22,984 | 3,633 | -84.2% |
| Output tokens | 683 | 959 | +40.4% |
| Total tokens | 23,667 | 4,592 | -80.6% |
| Estimated cost | $0.003858 | $0.001121 | -70.9% |
| Tool calls | 10 | 6 | -40.0% |
| Failed tool calls | 3 | 1 | -66.7% |
| HTTP attempts | 18 | 7 | -61.1% |
| Retry attempts | 8 | 2 | -75.0% |
| Duplicate fetches | 5 | 0 | -100.0% |
| Cache hits | 0 | 1 | +1 calls (absolute) |
| Correct verdicts | 3 | 6 | +100.0% |
| Distinct sources cited | 2 | 4 | +100.0% |

## Per-turn context growth

| Turn | Buggy input tokens | Fixed input tokens | Buggy turn latency | Fixed turn latency |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 549 | 549 | 1351 ms | 1461 ms |
| 2 | 6102 | 1234 | 1728 ms | 1418 ms |
| 3 | 6638 | 1850 | 1842 ms | 3492 ms |
| 4 | 9695 | — | 2774 ms | — |

## Verdicts

| Claim | Expected | Buggy | Fixed |
| --- | --- | --- | --- |
| C1 | supported | supported | supported |
| C2 | supported | supported | supported |
| C3 | unsupported | supported | unsupported |
| C4 | unavailable | unavailable | unavailable |
| C5 | supported | unverified | supported |
| C6 | contradicted | unverified | contradicted |

## Notes

- Estimated list-price USD for measured token counts (assumption: gpt-4o-mini at $0.15 / 1M input tokens and $0.60 / 1M output tokens; not a provider quote).
- Character-based token estimate (~4 characters per token) applied to the exact prompt/response text sent in simulated mode.
- Latency is the wall-clock duration of the `invoke_agent` root span as measured by sentry-sdk from the recorded start/end timestamps.
- Raw captures: `traces/buggy_spans.json` and `traces/fixed_spans.json`.
