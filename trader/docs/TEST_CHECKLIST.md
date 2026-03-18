# テスト実施チェックリスト

> 最終更新: 2026-03-18

## 自動テスト（pytest）

```bash
# 全テスト一括実行
cd /c/_dev/repos/ai-agents
pytest trader/tests/ -v --tb=short
```

| # | テスト項目 | コマンド | 期待件数 | 実施日 | 結果 |
|---|-----------|---------|---------|--------|------|
| 1 | 評価メトリクス | `pytest trader/tests/test_evaluation_metrics.py -v` | 13 pass | | |
| 2 | Walk-Forward 分析 | `pytest trader/tests/test_walk_forward.py -v` | 10 pass | | |
| 3 | Monte Carlo シミュレーション | `pytest trader/tests/test_monte_carlo.py -v` | 12 pass | | |
| 4 | Deflated Sharpe Ratio | `pytest trader/tests/test_deflated_sharpe.py -v` | 15 pass | | |
| 5 | MA Cross 戦略 | `pytest trader/tests/test_ma_cross.py -v` | 全 pass | | |
| 6 | 新戦略 5 種 (MACD/BB/DM/ATR/Ensemble/v2) | `pytest trader/tests/test_strategies.py -v` | 39+ pass | | |
| 7 | LightGBM 戦略 | `pytest trader/tests/test_lightgbm_strategy.py -v` | 8+ pass | | |
| 8 | データソース (J-Quants/EDINET/News) | `pytest trader/tests/test_data_sources.py -v` | 32 pass | | |
| 9 | ブローカー (Paper/CCXT/bitFlyer/kabu/moomoo/Alpaca) | `pytest trader/tests/test_brokers.py -v` | 32 pass | | |
| 10 | API エンドポイント | `pytest trader/tests/test_api.py -v` | 40 pass | | |
| 11 | Go/No-Go チェック (ops) | `pytest trader/tests/test_go_nogo_ops.py -v` | 全 pass | | |
| 12 | 設定確認 (confirm ガード) | `pytest trader/tests/test_config_confirm.py -v` | 全 pass | | |
| 13 | ハウスキーピング | `pytest trader/tests/test_housekeeping.py -v` | 全 pass | | |
| 14 | セルフチェック | `pytest trader/tests/test_self_check.py -v` | 全 pass | | |
| 15 | Paper Execution レポート | `pytest trader/tests/test_paper_execution_report.py -v` | 全 pass | | |
| 16 | Yahoo ローダー | `pytest trader/tests/test_paper_yahoo_loader.py -v` | 全 pass | | |
| 17 | 日次レポートボディ契約 | `pytest trader/tests/test_daily_body_contract.py -v` | 全 pass | | |

## 手動確認項目

### A. データ更新・取得

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| A1 | データ更新スクリプト | `python trader/scripts/auto_update_data.py` を実行 | `C:\ai-data\trader\data\` に CSV が最新日付で生成・更新される | | |
| A2 | Binance OHLCV 取得 | `python -c "import ccxt; b=ccxt.binance(); print(b.fetch_ohlcv('BTC/USDT','1d',limit=3))"` | 直近3本のローソク足データが返る | | |
| A3 | J-Quants 接続確認 | `.env` に認証情報設定後、`python trader/data_sources/jquants.py` | エラーなく実行完了 | | |

### B. API サーバー起動・疎通

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| B1 | API サーバー起動 | `uvicorn trader.api.server:app --port 8501` | 起動ログが表示される。エラーなし | | |
| B2 | Swagger UI 確認 | ブラウザで `http://localhost:8501/docs` を開く | 全エンドポイントが表示される | | |
| B3 | ヘルスチェック | `curl http://localhost:8501/api/trader/health` | `{"status":"ok","service":"ai-multi-trader"}` が返る | | |
| B4 | ステータス確認 | `curl http://localhost:8501/api/trader/status` | JSON形式でポートフォリオ情報が返る (equity / cash / positions) | | |
| B5 | Go/No-Go 確認 | `curl http://localhost:8501/api/trader/go-nogo` | `can_trade`, `kill_switch_active` フィールドが含まれる | | |
| B6 | 現在モード確認 | `curl http://localhost:8501/api/trader/mode` | `{"mode":"paper","kill_switch_active":false,...}` が返る | | |

### C. キルスイッチ

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| C1 | キルスイッチ有効化 | `curl -X POST http://localhost:8501/api/trader/kill-switch` | `C:\_dev\repos\ai-agents\KILL_SWITCH` ファイルが作成される | | |
| C2 | キルスイッチ後の Go/No-Go | `curl http://localhost:8501/api/trader/go-nogo` | `kill_switch_active: true`, `can_trade: false` になる | | |
| C3 | キルスイッチ解除 | `curl -X DELETE http://localhost:8501/api/trader/kill-switch` | KILL_SWITCH ファイルが削除される | | |
| C4 | 解除後の Go/No-Go | `curl http://localhost:8501/api/trader/go-nogo` | `kill_switch_active: false` になる | | |

### D. 取引モード制御

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| D1 | paper → pause に変更 | `curl -X POST http://localhost:8501/api/trader/mode -d '{"mode":"pause"}' -H 'Content-Type: application/json'` | `{"previous_mode":"paper","current_mode":"pause",...}` | | |
| D2 | live モードへの直接切り替え拒否 | `curl -X POST http://localhost:8501/api/trader/mode -d '{"mode":"live"}' -H 'Content-Type: application/json'` | HTTP 400 エラーが返り、`TRADER_LIVE_CONFIRM` 設定を案内するメッセージが出る | | |
| D3 | 無効モード名の拒否 | `curl -X POST http://localhost:8501/api/trader/mode -d '{"mode":"invalid"}' -H 'Content-Type: application/json'` | HTTP 422 バリデーションエラーが返る | | |

### E. ペーパートレード

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| E1 | ペーパーシミュレーション実行 | `cd /c/_dev/repos/ai-agents && python -m trader.run_paper_sim --symbols BTC/USDT` | エラーなく完了し、結果サマリーが表示される | | |
| E2 | バックテスト実行 | `python -m trader.main_backtest` | レポートが `C:\ai-data\trader\reports\` に生成される | | |
| E3 | 評価指標表示 | バックテスト結果に Sharpe / MDD / 勝率が含まれること | 全メトリクスが計算されている | | |

### F. リスク管理

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| F1 | 日次損失上限テスト | `pytest trader/tests/ -k "daily_loss" -v` | 損失超過時に取引停止判定になること | | |
| F2 | スプレッド上限テスト | `pytest trader/tests/ -k "spread" -v` | スプレッド過大時に取引スキップになること | | |
| F3 | ポジションサイズ上限テスト | `pytest trader/tests/ -k "position" -v` | 上限超過時に BUY が拒否されること | | |

### G. SHANON 連携

| # | 確認項目 | 手順 | 期待結果 | 実施日 | 結果 |
|---|---------|------|---------|--------|------|
| G1 | Trader API 起動確認 | Trader API をポート 8501 で起動した状態で SHANON を起動 | SHANON 起動ログに trader スキルの読み込みが表示される | | |
| G2 | 音声でステータス確認 | SHANON に「トレード結果は？」と話しかける | 日本語でポートフォリオ状態が返答される | | |
| G3 | 音声でキルスイッチ | SHANON に「緊急停止して」と話しかける | `KILL_SWITCH` ファイルが作成される | | |

## テスト環境チェックリスト

テストを実行する前に確認:

- [ ] `cd /c/_dev/repos/ai-agents` でプロジェクトルートにいる
- [ ] `python -c "import trader"` でインポートエラーがない
- [ ] `C:\ai-data\trader\` ディレクトリが存在する（初回は `python -c "from trader.config import *"` で自動作成）
- [ ] `.env` ファイルが存在する（テストはモックを使うが一部は実接続を試みる）
- [ ] `pytest.ini` が `/c/_dev/repos/ai-agents/pytest.ini` に存在する
