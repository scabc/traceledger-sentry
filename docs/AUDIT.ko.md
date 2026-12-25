# TraceLedger 신뢰성 진단 도구

[English](AUDIT.en.md) · [简体中文](AUDIT.zh-CN.md) · [日本語](AUDIT.ja.md)

기존 Sentry 인용 검증 챌린지를 유지하면서 재사용 가능한 오프라인 신뢰성 진단을 추가했습니다. Python 3.10 이상만 필요하며 API 키, 데이터베이스, 네트워크, 외부 패키지는 필요하지 않습니다.

## 빠른 시작

```bash
python -m agent_app.audit_cli audit traces/buggy_spans.json traces/fixed_spans.json --json-out out/audit.json --html-out out/audit.html
python -m agent_app.audit_cli compare traces/buggy_spans.json traces/fixed_spans.json --same-workload --json-out out/gate.json --html-out out/gate.html
```

브라우저에서 HTML 보고서를 열면 심각도별 필터링과 증거 Span ID, 수정 권고를 확인할 수 있습니다. JSON은 CI 및 다른 도구에서 활용할 수 있습니다. 종료 코드는 0(통과), 1(회귀), 2(잘못된 입력 또는 판단 불가)입니다. 같은 작업 부하 및 평가 기준을 비교하세요. 기본값으로 토큰과 비용 증가율은 최대 5%, 지연 시간은 15%이며 기록된 정답률은 하락하면 안 됩니다. `--max-token-growth`, `--max-cost-growth`, `--max-latency-growth`(소수 비율)로 조정할 수 있습니다.

## 입력 및 연동

TraceLedger `spans`, Sentry 형식의 span 배열 또는 `items`, OTLP JSON(`resourceSpans[].scopeSpans[].spans[]`)을 지원합니다. 한 파일에 여러 트레이스가 있으면 각각 분석하며, 회귀 비교에는 현재 파일당 하나의 트레이스가 필요합니다. GenAI 속성을 사용하며 누락된 측정치는 알 수 없음으로 표시합니다.

| 속성 | 의미 |
|---|---|
| `traceledger.http.attempts` | 도구의 실제 HTTP 요청 시도 횟수 |
| `traceledger.cache.hit` | 캐시 적중 여부(불리언) |
| `traceledger.request.identity` | 멱등 GET 읽기의 안정적 식별자. 권한 범위, 인자, 최신성 조건을 포함 |
| `traceledger.evaluation.total` / `traceledger.evaluation.correct` | 에이전트 Span에 기록된 외부 평가의 전체/정답 수 |

컨텍스트 급증, 큰 도구 결과, 영구 HTTP 오류의 반복 시도, 중복 읽기 및 반복 실패, 도구 오류, 기록된 품질 부족, 미완료 실행, 부모 Span 누락, 토큰 측정 누락을 진단합니다. 증거 ID, 수정 권고, 기계 판독용 수정 레시피 ID를 제공하며 자동으로 코드를 변경하지 않습니다.

## 근거 및 한계

포함된 시뮬레이션 트레이스에서 개선 전 12개, 개선 후 정보 수준 1개의 진단 결과가 나오며 네 개 회귀 검사를 모두 통과합니다. 토큰과 비용은 기존 챌린지의 측정 결과이며 실행 성능 100배를 주장하지 않습니다. 남은 HTTP 404는 예상된 결과입니다. 규칙은 환각이나 비용 절감의 인과 관계, 운영 안정성을 증명하지 않습니다. 정확도는 외부 평가 기록입니다. 원본 트레이스에는 민감한 데이터가 있을 수 있으나 보고서에는 원문 프롬프트, URL, 도구 인자, 결과를 포함하지 않으며 데이터를 전송하지 않습니다.

실제 에이전트 트레이스와 독립 평가, 동일 작업 부하를 연동한 뒤 CI에 도입하는 것이 다음 단계입니다. 추가 어댑터와 자동 소스 코드 수정은 향후 과제입니다.

`python benchmark_audit.py --copies 1000`
