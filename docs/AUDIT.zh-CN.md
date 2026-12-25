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

## V3：可验证的自动修复实验

```bash
pip install -r requirements.txt
python run_repair.py --out-dir repair-output
git apply --check repair-output/validated.patch
```

实验从故意退化的源码策略文件 `repair_lab/policy.py` 开始，不改原挑战的 buggy 规划器。两轮均使用相同固定规划器、同六条引用、模拟模型及全新夹具后端。根据基准轨迹诊断，匹配白名单修复方案：规范化和缓存读取、仅对瞬时错误重试并分类、聚焦工具摘要。候选源码只作为字面量数据解析，不导入、不执行，也不允许用轨迹执行命令。两轮分别在临时目录及无提供商密钥的子进程回放；这是进程隔离，并非任意不可信代码的安全沙箱。

只有目标风险全部消失、无新增高/中风险、六条独立预期结论全部匹配、运行完成、Token/成本/延迟/质量门禁通过，补丁才标记 validated。产物含源码哈希、候选哈希、证据 Span ID、两份真实采集的虚构素材轨迹、HTML 及统一 diff。源文件始终不修改，已有输出目录不会覆盖。自行应用前先检查补丁及哈希。不支持自动修复任意仓库，也不会自动发布。退出码：0 验证通过；1 拒绝；2 无适用补丁或错误。默认时间倍率 0.1，耗时存在波动。

## V4 代码审查整改

新轨迹采用 `traceledger.trace_capture.v2`、`traceledger.*` 及明确的 `traceledger.cost.{input,output,total}_usd`。所有本地读取器兼容旧版拼写与美元字段，原档案不重写。Live 调用支持显式 `claim_id` 和 focus 格式归一化，不猜测语义改写。验证 URL、限制响应字节和重试等待、拒绝重定向并脱敏错误。通过 `pip install .` 安装，可选 `.[charts]`、`.[dev,charts]`。参见[整改清单](REMEDIATION.md)。

## V4.1 独立审查整改

缺失或非法用量在轨迹、报告及门禁中均保持未知，明确报告的 0 仍为 0。Live 预算无法核验时，在下一次模型调用前停止。响应模型或价格未知时不写入美元估算值。识别 Sentry 标准错误状态（包括 deadline_exceeded），完整 transaction 封装需先导出为根和子 Span。Retry-After 超出等待预算时停止重试，不提前发请求。空或非法模型响应产生未完成的错误报告。自定义 `--policy` 的补丁用实际相对路径及 `patch_base` 标明应用基准目录。
