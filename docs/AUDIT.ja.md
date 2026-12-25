# TraceLedger 信頼性診断ツール

[English](AUDIT.en.md) · [简体中文](AUDIT.zh-CN.md) · [한국어](AUDIT.ko.md)

元の Sentry 引用検証チャレンジを維持し、再利用できるオフライン診断を追加しました。Python 3.10 以上のみが必要で、API キー、データベース、ネットワーク、外部パッケージは不要です。

## クイックスタート

```bash
python -m agent_app.audit_cli audit traces/buggy_spans.json traces/fixed_spans.json --json-out out/audit.json --html-out out/audit.html
python -m agent_app.audit_cli compare traces/buggy_spans.json traces/fixed_spans.json --same-workload --json-out out/gate.json --html-out out/gate.html
```

HTML をブラウザーで開き、重大度で絞り込み、証拠の Span ID と修正提案を展開できます。JSON は CI や他のツールで利用できます。終了コードは 0＝合格、1＝回帰、2＝不正な入力または判定不能。同じ作業負荷と評価基準で比較してください。既定ではトークンとコストの増加は最大 5%、レイテンシは 15%、記録済みの正答率は低下不可です。`--max-token-growth`、`--max-cost-growth`、`--max-latency-growth`（小数）で変更できます。

## 入力と計測

TraceLedger の `spans`、Sentry 形式の span 配列または `items`、OTLP JSON（`resourceSpans[].scopeSpans[].spans[]`）に対応します。複数のトレースは個別に診断されます。比較は現在、各ファイルにつき一つのトレースが必要です。GenAI 属性を利用し、欠測値は不明になります。

| 属性 | 意味 |
|---|---|
| `traceledger.http.attempts` | ツールの実際の HTTP 試行回数 |
| `traceledger.cache.hit` | キャッシュヒットの真偽値 |
| `traceledger.request.identity` | 冪等 GET の安定した識別子。認可範囲、引数、鮮度の条件を含める |
| `traceledger.evaluation.total` / `traceledger.evaluation.correct` | エージェント Span の外部評価による総数・正答数 |

コンテキストの急増、大きなツール結果、永続的な HTTP エラーへの複数試行、同等リクエストの重複、失敗の反復、ツール障害、記録済みの品質低下、未完了、親 Span の欠落、トークン計測の欠落を検出。証拠 ID、修正提案、機械可読な修正レシピ ID を出力します。コードの自動変更は行いません。

## 根拠と制約

サンプルでは改善前に 12 件、改善後には情報レベル 1 件を検出し、4 項目の比較に合格します。トークンとコストは元のチャレンジの計測であり、動作性能が 100 倍という意味ではありません。残る HTTP 404 は想定内です。ルールは幻覚や因果的な節約、実運用の安全性を証明しません。正答率は外部評価の記録です。元データには機密情報が含まれる可能性がありますが、診断レポートにはプロンプト、URL、引数、結果を含めず、データ送信も行いません。

今後は実際のエージェント、独立評価、同等の作業負荷を組み合わせ、CI に導入します。追加アダプターやソースコードの自動修正は将来の課題です。

`python benchmark_audit.py --copies 1000`

## V3：検証可能な自動修正ラボ

```bash
pip install -r requirements.txt
python run_repair.py --out-dir repair-output
git apply --check repair-output/validated.patch
```

意図的に劣化させたソースポリシー `repair_lab/policy.py` を使い、元の buggy プランナーは変更しません。前後で同じ固定プランナー、6 件の主張、シミュレーションモデル、新しいフィクスチャバックエンドを使用します。診断結果を許可リストにある修正（読み取りの正規化とキャッシュ、一時的障害のみ再試行・分類、関連箇所の抽出）に対応付けます。候補コードはリテラルデータとして解析するだけでインポート・実行せず、トレースからコマンドも実行しません。各再生は認証情報のない子プロセスと一時作業ディレクトリで実施します。これはプロセス分離であり、任意の非信頼コード用サンドボックスではありません。

対象の重大な指摘が消え、新たな高・中レベルの指摘がなく、6 件の期待判定が一致し、実行が完了し、トークン・コスト・遅延・品質の回帰検査に合格した場合のみ validated になります。出力には証拠 Span ID、ソースと候補のハッシュ、架空の素材による実収集トレース、HTML、統一差分が含まれます。元のソースや既存出力ディレクトリは変更しません。適用前に差分とハッシュを確認してください。任意のリポジトリの自動修正や公開は行いません。終了コード：0 検証済み、1 拒否、2 適用可能な修正なし／エラー。既定の時間倍率は 0.1 です。

## V4 コードレビュー対策

新しい書き込みは `traceledger.trace_capture.v2`、`traceledger.*`、明示的な `traceledger.cost.{input,output,total}_usd` を使用します。旧バージョンのキーやドル単位の別名はローカルリーダーで正規化され、アーカイブは変更しません。Live 呼び出しでは明示的な `claim_id` と focus の書式正規化に対応し、意味の言い換えを推測しません。URL 検証、応答サイズ・再試行時間の上限、リダイレクト拒否、エラー詳細の非公開を適用します。`pip install .` で導入し、`.[charts]`、`.[dev,charts]` を選択できます。[チェックリスト](REMEDIATION.md)を参照してください。

## V4.1 独立レビュー対応

モデル使用量の欠損・不正値はトレース・レポート・ゲートで不明のまま扱い、明示的なゼロは保持します。使用量不明の場合、予算付き Live エージェントは次のモデル呼び出し前に停止します。応答モデル・価格が不明ならコスト推定は省略します。deadline_exceeded など標準 Sentry エラーを識別し、完全な transaction エンベロープは親子 Span 形式にエクスポートする必要があります。Retry-After が待機予算を超えた場合は早期再試行せず停止します。空または不正な応答は未完了エラーとして報告します。カスタム `--policy` の差分は実際の相対パスと `patch_base` を示します。
