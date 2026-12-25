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

## V3: 검증 가능한 자동 수정 실험

```bash
pip install -r requirements.txt
python run_repair.py --out-dir repair-output
git apply --check repair-output/validated.patch
```

원래 buggy 플래너 대신 의도적으로 성능을 저하시킨 소스 정책 파일 `repair_lab/policy.py`를 사용합니다. 두 실행 모두 동일한 고정 플래너, 6개 주장, 시뮬레이션 모델 및 새로운 픽스처 백엔드를 사용합니다. 진단에 따라 허용 목록에 있는 수정(읽기 정규화와 캐싱, 일시적 오류만 재시도 및 분류, 관련 발췌문)을 선택합니다. 후보 소스는 리터럴 데이터로 파싱할 뿐 가져오거나 실행하지 않으며 트레이스의 명령도 실행하지 않습니다. 제공자 인증 정보가 없는 별도 하위 프로세스와 임시 작업 디렉터리에서 재실행합니다. 이는 프로세스 격리이며 임의의 신뢰할 수 없는 코드 실행용 샌드박스가 아닙니다.

대상 위험이 모두 사라지고 새로운 고·중위험이 없으며, 독립적으로 지정한 6개 기대 판정이 일치하고 실행이 완료되며 토큰·비용·지연·품질 회귀 검사를 통과해야 validated로 표시됩니다. 출력은 증거 Span ID, 원본 및 후보 해시, 가상 자료의 실제 수집 트레이스, HTML 및 통합 diff를 포함합니다. 원본 파일을 수정하거나 기존 출력 디렉터리를 덮어쓰지 않습니다. 직접 적용 전 해시와 diff를 검토하세요. 임의 저장소 자동 수정이나 변경 사항 공개를 지원하지 않습니다. 종료 코드: 0 검증 완료, 1 거부, 2 적용 가능한 수정 없음/오류. 기본 시간 배율은 0.1이며 지연 시간은 달라질 수 있습니다.

## V4 코드 리뷰 개선

새 트레이스는 `traceledger.trace_capture.v2`, `traceledger.*`, 명시적인 `traceledger.cost.{input,output,total}_usd`를 사용합니다. 기존 키 오타와 달러 단위 별칭을 로컬 리더에서 정규화하며 원본 아카이브는 변경하지 않습니다. Live 호출에서 명시적 `claim_id`와 focus 형식 정규화를 지원하고 의미상 재구성을 추측하지 않습니다. URL 검증, 응답 크기·재시도 지연 제한, 리디렉션 거부 및 오류 상세 내용 보호를 적용합니다. `pip install .`로 설치하며 `.[charts]`, `.[dev,charts]`를 선택할 수 있습니다. [개선 체크리스트](REMEDIATION.md)를 참고하세요.

## V4.1 독립 리뷰 개선

누락되거나 잘못된 모델 사용량은 트레이스·보고서·게이트에서 알 수 없음으로 유지하며 명시적으로 측정된 0은 보존합니다. 예산이 설정된 Live 에이전트는 사용량이 불명확하면 다음 모델 호출 전에 중단합니다. 응답 모델 또는 가격이 불명확할 때 USD 추정치를 기록하지 않습니다. deadline_exceeded 등 표준 Sentry 실패 상태를 인식하고, 전체 transaction 엔벌로프는 루트 및 하위 Span으로 내보내야 합니다. Retry-After가 시간 예산을 넘으면 조기 재시도하지 않고 중단합니다. 잘못되거나 빈 모델 응답은 미완료 오류로 보고합니다. 사용자 지정 `--policy`의 패치는 실제 상대 경로 및 `patch_base`를 표시합니다.
