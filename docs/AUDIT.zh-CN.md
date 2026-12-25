# TraceLedger 可靠性诊断工具

[English](AUDIT.en.md) · [日本語](AUDIT.ja.md) · [한국어](AUDIT.ko.md)

保留原始 Sentry 引用核验挑战，同时新增可复用的离线诊断工具。仅需 Python 3.10+；不需要 API 密钥、数据库、网络或第三方依赖。

## 快速开始

```bash
python -m agent_app.audit_cli audit traces/buggy_spans.json traces/fixed_spans.json --json-out out/audit.json --html-out out/audit.html
python -m agent_app.audit_cli compare traces/buggy_spans.json traces/fixed_spans.json --same-workload --json-out out/gate.json --html-out out/gate.html
```

浏览器打开 HTML，可按严重程度筛选并展开证据 Span ID 与修复建议。JSON 可供 CI 和其他工具使用。回归门禁退出码：0 通过；1 退化；2 输入无效或证据不足。仅比较相同任务与评价标准。默认 Token 和成本最多增长 5%，延迟最多增长 15%，记录的正确率不得下降。可用 `--max-token-growth`、`--max-cost-growth`、`--max-latency-growth`（小数比例）调整。

## 输入与接入

支持 TraceLedger 的 `spans`、Sentry 风格的 span 数组或 `items` 封装，以及 OTLP JSON（`resourceSpans[].scopeSpans[].spans[]`）。同文件可含多个轨迹，分别分析；回归比较当前要求每文件一条轨迹。模型、工具操作及 Token 属性采用 GenAI 约定；缺测指标不计为零。

外部 Agent 可额外记录：

| 属性 | 含义 |
|---|---|
| `traceledger.http.attempts` | 工具真实 HTTP 请求次数 |
| `traceledger.cache.hit` | 是否命中缓存（布尔） |
| `traceledger.request.identity` | GET 请求的稳定应用级身份，包含授权范围、参数、新鲜度语义 |
| `traceledger.evaluation.total` / `traceledger.evaluation.correct` | Agent Span 上由外部评估器给出的总数/正确数 |

诊断覆盖上下文扩张、大工具结果、永久 HTTP 错误却多次尝试、重复等价读取、重复失败读取、工具故障、记录的质量缺口、未完成运行、缺失父 Span 和 Token 缺测。每条发现包含证据 Span ID、建议以及机器可读的修复方案编号；不会自动改动代码。

## 证据与边界

已有模拟轨迹检测到优化前 12 条、优化后 1 条信息级提示，四项回归门禁全部通过。Token、成本指标沿用原挑战数据，不宣称百倍运行性能。剩余 HTTP 404 为预期情况。规则信号不能独立证明幻觉、节约的因果关系或生产可用性；正确率来自外部评估。原始轨迹可能含敏感信息；报告不包含原始提示词、URL、工具参数和结果，且不发送数据。

下一步：接入真实 Agent、独立评价和匹配的任务样本，再把门禁纳入 CI。更多适配器、源代码自动修复属于后续方向。

`python benchmark_audit.py --copies 1000`
