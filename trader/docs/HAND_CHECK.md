# ハンド確認（手動検証）チェックリスト

> 最終更新: 2026-03-18
> 本番稼働前、またはコード変更後に必ず実施すること

---

## 1. セキュリティ確認

### 1.1 シークレット管理

- [ ] `.env` ファイルが `C:\_dev\repos\ai-agents\.gitignore` に含まれている
  ```bash
  grep "\.env" /c/_dev/repos/ai-agents/.gitignore
  ```
- [ ] APIキー・シークレットがソースコード内にハードコードされていない
  ```bash
  grep -r "BINANCE_API_KEY\s*=" /c/_dev/repos/ai-agents/trader/ --include="*.py"
  # → os.getenv() 経由の参照のみが表示されること
  ```
- [ ] `config.py` 内の `BINANCE_API_KEY = os.getenv("BINANCE_API_KEY", "")` 形式になっている
- [ ] `KILL_SWITCH` ファイルが `.gitignore` に含まれている（またはリポジトリルート外）

### 1.2 ライブ取引の安全ガード

- [ ] `TRADER_LIVE_CONFIRM=I_UNDERSTAND_LIVE_TRADING_RISK` なしに live モードが動作しないことを確認
  ```bash
  python -c "
  from trader.config import TraderConfig
  cfg = TraderConfig(trader_mode='live', trader_live_confirm='')
  print('is_live_armed:', cfg.is_live_armed)  # → False であること
  "
  ```
- [ ] API から直接 live モードへの切り替えが拒否されることを確認
  ```bash
  # API 起動後に実行
  curl -X POST http://localhost:8501/api/trader/mode \
    -H "Content-Type: application/json" \
    -d '{"mode":"live"}'
  # → HTTP 400 が返ること
  ```
- [ ] ペーパーモードでは実際の注文が Binance に送信されないことを確認
  - `PaperBroker` クラスの `create_order` メソッドが実際の ccxt を呼ばないこと
  - ログに「Paper order executed」が出ること（実際のオーダー ID は架空）

### 1.3 CORS・API 保護

- [ ] `server.py` の CORS 設定を確認
  - 本番では `allow_origins=["*"]` を `["http://localhost:8000"]`（SHANON のみ）に絞ること
  - 現状: `allow_origins=["*"]` は開発用設定
- [ ] API に認証（API キー / JWT）がないことを認識した上で、ローカルのみでの使用を確認

---

## 2. データ整合性

### 2.1 OHLCV データの品質

- [ ] CSV データに欠損日がないことを確認
  ```bash
  python -c "
  import pandas as pd
  df = pd.read_csv('C:/ai-data/trader/data/BTCUSDT_1d.csv')
  print('行数:', len(df))
  print('null値:', df.isnull().sum())
  print('最古:', df.iloc[0][0] if len(df) > 0 else 'なし')
  print('最新:', df.iloc[-1][0] if len(df) > 0 else 'なし')
  "
  ```
- [ ] 価格データに異常値がないことを確認（0 やマイナス値）
  ```bash
  python -c "
  import pandas as pd
  df = pd.read_csv('C:/ai-data/trader/data/BTCUSDT_1d.csv',
                   names=['ts','open','high','low','close','volume'])
  print('close の最小値:', df['close'].min())
  print('close が 0 以下の行数:', (df['close'] <= 0).sum())
  "
  ```
- [ ] `high >= close >= low` および `high >= open >= low` の整合性確認
- [ ] タイムスタンプが昇順になっていることを確認（重複なし）

### 2.2 レポートファイルの整合性

- [ ] `live_orders_history.csv` の各列が揃っていること（ヘッダー確認）
- [ ] `live_balance_snapshots_history.csv` の `equity_quote` が非負であること
- [ ] `go_nogo_latest.txt` が最新の実行タイミングで更新されていること

---

## 3. 戦略検証

### 3.1 各戦略の独立動作確認

- [ ] MA Cross 戦略が単独で正しいシグナルを返すこと
  ```bash
  pytest trader/tests/test_ma_cross.py -v
  ```
- [ ] MACD + RSI 戦略が単独で動作すること
  ```bash
  pytest trader/tests/test_strategies.py::TestMACDRSI -v
  ```
- [ ] BB + RSI + ADX 戦略が単独で動作すること
  ```bash
  pytest trader/tests/test_strategies.py::TestBBRSIADX -v
  ```
- [ ] ATR Breakout 戦略のトレーリングストップが正しく動作すること
  ```bash
  pytest trader/tests/test_strategies.py::TestATRBreakout -v
  ```
- [ ] Dual Momentum 戦略の月次リバランスが正しく動作すること
  ```bash
  pytest trader/tests/test_strategies.py::TestDualMomentum -v
  ```

### 3.2 アンサンブル投票の確認

- [ ] `vote_threshold=2` で 2 票以上が一致した場合のみシグナルが発生すること
  ```bash
  pytest trader/tests/test_strategies.py::TestEnsemble -v
  ```
- [ ] アダプティブ重みが更新されていること（`last_signals`, `weights` フィールドの確認）
- [ ] confidence スコアが 0.0〜1.0 の範囲に収まっていること

### 3.3 LightGBM 戦略の確認

- [ ] GPU が使用されているか確認（GPU 環境の場合）
  ```bash
  nvidia-smi  # GPU プロセスに python が表示されること
  ```
- [ ] GPU なし環境でモメンタムフォールバックが動作すること
  ```bash
  python -c "
  from trader.strategies.lightgbm_pred import LightGBMPredStrategy, _LGB_AVAILABLE
  print('LightGBM 利用可能:', _LGB_AVAILABLE)
  "
  ```
- [ ] モデルファイルが `C:\ai-data\trader\models\` に存在すること（学習済みの場合）

---

## 4. ブローカー接続確認

### 4.1 ペーパーブローカー

- [ ] ペーパーモードで `create_order` を呼んでも実際の注文が送信されないこと
- [ ] 状態ファイル（`paper_state_live_mvp.json`）の読み書きが正常に動作すること
  ```bash
  pytest trader/tests/test_brokers.py::test_paper_broker -v
  ```
- [ ] 残高が初期資金以下に減らないこと（スリッページ込みで検証）

### 4.2 テストネット（Binance）

- [ ] テストネット API キーが設定されている場合のみ疎通確認を行うこと
  ```bash
  python -m trader.testnet_one_order
  ```
- [ ] テストネット注文が Binance 本番に影響しないことを確認（URL が `testnet.binance.vision` であること）

### 4.3 各ブローカーのエラーハンドリング

- [ ] ネットワークエラー時に適切なリトライが行われること（最大3回, 指数バックオフ）
- [ ] API レート制限エラー (429) 時に適切にスリープすること
- [ ] 注文タイムアウト (`order_timeout_sec=30`) が動作すること

---

## 5. API 確認

### 5.1 Swagger UI での動作確認

- [ ] `http://localhost:8501/docs` で全エンドポイントが表示されること
- [ ] `GET /api/trader/health` が `{"status":"ok"}` を返すこと
- [ ] `GET /api/trader/status` の `PortfolioStatus` スキーマが Pydantic 定義と一致すること
- [ ] `GET /api/trader/go-nogo` の `GoNoGoStatus` スキーマが正しいこと

### 5.2 CORS の確認

- [ ] SHANON バックエンド（`:8000`）からの `fetch()` リクエストが CORS エラーにならないこと
- [ ] ブラウザの開発者ツールでネットワークタブを確認（CORS ヘッダーの存在）

### 5.3 バリデーション確認

- [ ] 無効な `signal_id`（空文字）で `POST /api/trader/approve` を呼ぶと HTTP 422 が返ること
- [ ] 無効な `mode` で `POST /api/trader/mode` を呼ぶと HTTP 422 が返ること

---

## 6. リスク管理の実動作確認

### 6.1 日次損失上限の動作確認

- [ ] `max_daily_loss_jpy=1000` 設定で日次損失が 1000 円を超えると取引が停止すること
  ```bash
  # テストで検証
  pytest trader/tests/ -k "daily_loss" -v
  ```
- [ ] 損失計算が正しい通貨（JPY/USDT）で行われること（`loss_guard_ccy` 設定の確認）

### 6.2 スプレッド監視

- [ ] `max_spread_bps=30` で 30 bps 超のスプレッドを検出したら取引をスキップすること
- [ ] スプレッド計算式: `((ask - bid) / bid) * 10000` が正しいこと

### 6.3 キルスイッチ連動

- [ ] `KILL_SWITCH` ファイル存在時に全取引が停止すること
- [ ] API の `go-nogo` エンドポイントが `kill_switch_active: true` を返すこと
- [ ] `risk_guard.py` の `check_risk_limits` がキルスイッチを考慮すること

---

## 7. 評価システムの整合性確認

### 7.1 メトリクス計算の確認

- [ ] バイ&ホールドの収益率が計算されていること（`buy_hold_return_pct`）
- [ ] 超過収益（`excess_return_pct` = 戦略リターン - バイ&ホールド）が正しいこと
- [ ] シャープレシオの分母がゼロのとき 0.0 が返ること（ゼロ除算チェック）
  ```bash
  pytest trader/tests/test_evaluation_metrics.py -v
  ```

### 7.2 ウォークフォワード分析

- [ ] `num_walks >= min_walks` のデータが存在すること（デフォルト `min_walks=5`）
- [ ] IS 期間と OOS 期間が重複しないこと
- [ ] `degradation_ratio = IS_return / OOS_return` が 2.0 以下であること（過学習チェック）

### 7.3 モンテカルロシミュレーション

- [ ] `num_simulations=1000` でエラーなく完了すること
- [ ] `probability_of_ruin`（最大ドローダウン > 50% の確率）が 10% 以下であること
- [ ] `seed=42` で再現性があること（同じ入力で同じ結果）

---

## 8. パフォーマンス確認

- [ ] API レスポンスが 1 秒以内に返ること（`/api/trader/status`, `/api/trader/go-nogo`）
- [ ] バックテスト（1 年分 365 本のローソク足）が 10 秒以内に完了すること
- [ ] LightGBM の学習（GPU あり）が 60 秒以内に完了すること
- [ ] データ更新スクリプト (`auto_update_data.py`) が 5 分以内に完了すること

---

## 9. ログ・レポート確認

- [ ] `C:\ai-data\trader\logs\` にログファイルが生成されていること
- [ ] ログに機密情報（APIキー・パスワード）が含まれていないこと
  ```bash
  grep -i "api_key\|password\|secret" /c/ai-data/trader/logs/*.log | head -5
  # → 何も表示されないこと（またはマスク済み）
  ```
- [ ] `reports/live_orders_history.csv` に注文記録が追記されること
- [ ] `reports/live_balance_snapshots_history.csv` に定期的にスナップショットが追記されること

---

## 確認完了サイン

| 確認者 | 実施日 | バージョン / コミット | コメント |
|-------|--------|-------------------|---------|
| | | | |

> 全項目チェック後にライブ取引への移行を検討すること。
> 1つでも未チェック・NG 項目があればライブ取引は禁止。
