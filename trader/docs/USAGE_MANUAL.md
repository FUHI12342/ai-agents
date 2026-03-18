# AI Multi-Trader 使い方マニュアル

> 最終更新: 2026-03-18

## 目次

1. [システム概要](#1-システム概要)
2. [必要環境・インストール](#2-必要環境インストール)
3. [初期設定（.env ファイル）](#3-初期設定env-ファイル)
4. [APIキー登録ガイド](#4-apiキー登録ガイド)
5. [ペーパートレード（模擬取引）](#5-ペーパートレード模擬取引)
6. [バックテスト](#6-バックテスト)
7. [評価システムの使い方](#7-評価システムの使い方)
8. [ライブ取引（本番）](#8-ライブ取引本番)
9. [SHANON 連携](#9-shanon-連携)
10. [API エンドポイント一覧](#10-api-エンドポイント一覧)
11. [トラブルシューティング](#11-トラブルシューティング)
12. [FAQ](#12-faq)

---

## 1. システム概要

AI Multi-Trader は、暗号資産・日本株・米国株を対象とした自動取引システムです。

### 主な特徴

- **7 つの取引戦略** をアンサンブル（投票）で組み合わせ、精度を高める
- **GPU 加速の機械学習**（LightGBM + RTX 4070 Ti Super）で価格方向を予測
- **3 段階のリスク管理**（日次損失上限 / ポジションサイズ上限 / スプレッド監視）
- **ヒューマン・イン・ザ・ループ**：SHANON 経由でユーザーが取引を承認できる
- **ペーパーモード標準**：設定なしでも安全に模擬取引から始められる
- **FastAPI 経由で SHANON に統合**：音声で「トレード結果は？」と尋ねられる

### 対応アセット

| カテゴリ | データソース | ブローカー |
|--------|------------|---------|
| 暗号資産（BTC, ETH 等） | Binance API | Binance (ccxt) / bitFlyer |
| 日本株（4桁コード） | J-Quants API | kabuStation (au カブコム証券) |
| 米国株（ティッカー） | Yahoo Finance | moomoo / Alpaca |
| 日本企業開示情報 | EDINET API v2 | — (データ取得のみ) |

### ディレクトリ構成

```
C:\_dev\repos\ai-agents\trader\       ← コード本体
C:\ai-data\trader\                    ← データ・ログ・モデル（実行時生成）
  ├── data/                           ← OHLCV CSV
  ├── logs/                           ← 実行ログ
  ├── models/                         ← LightGBM 学習済みモデル
  ├── reports/                        ← 取引履歴・バランス履歴
  └── evaluation/                     ← Walk-Forward / モンテカルロ結果
```

---

## 2. 必要環境・インストール

### 必要なソフトウェア

| 要件 | バージョン | 用途 |
|-----|----------|-----|
| Python | 3.12 以上 | ランタイム |
| Git | 最新版 | リポジトリ管理 |
| NVIDIA GPU | RTX 4070 Ti Super 推奨 | LightGBM GPU 学習 |
| CUDA | 12.x | GPU 計算 |

GPU は**必須ではありません**。GPU なしの場合、LightGBM はモメンタムフォールバック（シンプルな移動平均ベース）に自動切り替えします。

### インストール手順

```bash
# 1. リポジトリのルートへ移動
cd /c/_dev/repos/ai-agents

# 2. 依存パッケージのインストール
pip install -r requirements.txt

# 3. FastAPI / uvicorn のインストール（requirements.txt に含まれない場合）
pip install fastapi uvicorn pydantic

# 4. LightGBM GPU 版のインストール（GPU 使用時）
pip install lightgbm --install-option=--gpu

# 5. オプション: J-Quants・データ更新関連
pip install yfinance requests python-dotenv scipy numpy pandas
```

### インストール確認

```bash
cd /c/_dev/repos/ai-agents
python -c "import trader; print('OK')"
# → OK と表示されれば成功
```

---

## 3. 初期設定（.env ファイル）

プロジェクトルート（`C:\_dev\repos\ai-agents\`）に `.env` ファイルを作成します。

```env
# ============================================================
# 暗号資産 - Binance
# ============================================================
# ペーパートレードのみなら空でも動作します
BINANCE_API_KEY=your_binance_api_key
BINANCE_API_SECRET=your_binance_api_secret

# Binance テストネット（testnet モード用）
BINANCE_TESTNET_API_KEY=your_testnet_api_key
BINANCE_TESTNET_API_SECRET=your_testnet_api_secret

# ============================================================
# 日本株 - J-Quants (au カブコム証券 系列)
# ============================================================
JQUANTS_MAIL=your_email@example.com
JQUANTS_PASSWORD=your_jquants_password
# リフレッシュトークン（自動取得されるが手動設定も可）
JQUANTS_REFRESH_TOKEN=

# ============================================================
# 日本株ブローカー - kabuStation (au カブコム証券)
# ============================================================
KABU_API_KEY=your_kabu_api_key
KABU_API_PASSWORD=your_kabu_password

# ============================================================
# 米国株 - Alpaca
# ============================================================
ALPACA_API_KEY=your_alpaca_api_key
ALPACA_API_SECRET=your_alpaca_api_secret
# paper-api = ペーパートレード, api = ライブ
ALPACA_BASE_URL=https://paper-api.alpaca.markets

# ============================================================
# 米国株 - moomoo (富途証券)
# ============================================================
MOOMOO_HOST=127.0.0.1
MOOMOO_PORT=11111
MOOMOO_TRADING_ENV=SIMULATE   # SIMULATE | REAL

# ============================================================
# ニュース感情分析（オプション）
# ============================================================
NEWSAPI_KEY=your_newsapi_key

# ============================================================
# トレード設定
# ============================================================
# 取引モード: paper (安全) | testnet | live (危険)
TRADER_MODE=paper

# 対象銘柄（カンマ区切り）
TRADER_SYMBOLS=BTC/USDT

# 初期資金
CAPITAL_AMOUNT=10000.0
CAPITAL_CCY=JPY

# 為替レート（JPY/USDT）
JPY_PER_USDT=150.0

# リスク設定
MAX_DAILY_LOSS_JPY=1000.0
MAX_POSITION_NOTIONAL_QUOTE=100.0
MAX_POSITION_NOTIONAL_JPY=15000.0
MAX_SPREAD_BPS=30.0

# ============================================================
# ライブ取引の安全ガード（live モード切り替え時に必要）
# ============================================================
# 以下の文字列を正確に設定しないとライブ取引は実行されません
# TRADER_LIVE_CONFIRM=I_UNDERSTAND_LIVE_TRADING_RISK

# ============================================================
# EDINET API（日本企業開示情報）
# ============================================================
EDINET_API_KEY=your_edinet_api_key
```

### 重要: .gitignore の確認

```bash
# .env がコミットされていないことを確認
cat /c/_dev/repos/ai-agents/.gitignore | grep .env
# → .env と表示されればOK
```

---

## 4. APIキー登録ガイド

### 4.1 Binance

1. [binance.com](https://www.binance.com) にログイン
2. アカウント → API マネジメント
3. 「API を作成」→ システムが生成したキーとシークレットを `.env` に貼り付け
4. 権限: 「読み取り」と「スポット取引」のみ許可（出金は不要）
5. テストネット: [testnet.binance.vision](https://testnet.binance.vision) で別途取得

### 4.2 J-Quants（日本株データ）

1. [jpx-jquants.com](https://jpx-jquants.com) でアカウント作成
2. 無料プラン: 日次 OHLCV、上場企業一覧（試用から始められます）
3. メールアドレスとパスワードを `.env` に設定
4. リフレッシュトークンは初回起動時に自動取得

### 4.3 Alpaca（米国株）

1. [app.alpaca.markets](https://app.alpaca.markets) でアカウント作成
2. ペーパートレード用の API キーを取得（無料）
3. `ALPACA_BASE_URL=https://paper-api.alpaca.markets` で安全に開始

### 4.4 EDINET（日本企業開示）

1. [api.edinet-fsa.go.jp](https://api.edinet-fsa.go.jp) で API キー取得（無料）
2. 有価証券報告書・決算短信の取得に使用

---

## 5. ペーパートレード（模擬取引）

ペーパートレードは**実際の資金を使わない模擬取引**です。まずここから始めてください。

### 5.1 単純なバックテスト形式でのペーパーシミュレーション

```bash
cd /c/_dev/repos/ai-agents

# BTC/USDT のペーパーシミュレーション（過去データで検証）
python -m trader.run_paper_sim --symbols BTC/USDT

# 複数銘柄を指定する場合
python -m trader.run_paper_sim --symbols BTC/USDT ETH/USDT

# 資金量を指定する場合（デフォルト: 10000 JPY）
python -m trader.run_paper_sim --symbols BTC/USDT --capital 50000
```

### 5.2 リアルタイム模擬取引（API サーバー経由）

```bash
# 1. FastAPI サーバーを起動
cd /c/_dev/repos/ai-agents
uvicorn trader.api.server:app --host 0.0.0.0 --port 8501 --reload

# ブラウザで http://localhost:8501/docs を開いて Swagger UI を確認

# 2. 別ターミナルでペーパートレードエンジンを起動
python -m trader.run_paper_trade
```

### 5.3 ペーパートレードの状態確認

```bash
# ポートフォリオ状態の確認
curl http://localhost:8501/api/trader/status

# 取引履歴の確認
curl http://localhost:8501/api/trader/results/trades

# Go/No-Go チェック結果の確認
curl http://localhost:8501/api/trader/go-nogo
```

### 5.4 ペーパートレードの状態ファイル

模擬取引の状態は `C:\ai-data\trader\reports\` に保存されます。

```
live_orders_history.csv         ← 注文履歴
live_balance_snapshots_history.csv ← 資産推移
go_nogo_latest.txt              ← 直近の Go/No-Go チェック結果
```

---

## 6. バックテスト

バックテストは**過去データを使って戦略の有効性を検証**します。

### 6.1 単一戦略のバックテスト

```bash
cd /c/_dev/repos/ai-agents

# MA クロス戦略のバックテスト
python -c "
from trader.paper_engine_v2 import run_backtest
from trader.data_loader import load_ohlcv_csv

# データ読み込み（CSVが必要）
ohlcv = load_ohlcv_csv('C:/ai-data/trader/data/BTCUSDT_1d.csv')

result = run_backtest(
    ohlcv=ohlcv,
    strategy_name='ma_cross',
    params={'ma_short': 5, 'ma_long': 20},
    initial_cash=10000.0,
    fee_rate=0.001,
    symbol='BTC/USDT',
)
print(f'総リターン: {result.total_return_pct:.2f}%')
print(f'シャープレシオ: {result.sharpe_ratio:.3f}')
print(f'最大ドローダウン: {result.max_drawdown_pct:.2f}%')
print(f'取引回数: {result.num_trades}')
print(f'勝率: {result.win_rate:.1f}%')
"
```

### 6.2 全戦略の比較バックテスト

```bash
python -m trader.main_backtest
```

### 6.3 利用可能な戦略名

| 戦略名（strategy_name） | 概要 |
|----------------------|------|
| `ma_cross` | MA ゴールデン/デッドクロス |
| `macd_rsi` | MACD クロス + RSI フィルター |
| `bb_rsi_adx` | ボリンジャーバンド + 平均回帰 |
| `dual_momentum` | Antonacci デュアルモメンタム |
| `atr_breakout` | ATR チャネルブレイクアウト |
| `ensemble` | 上記4戦略のアンサンブル |
| `lightgbm_pred` | LightGBM 機械学習予測 |

### 6.4 データの事前準備

バックテストには過去の OHLCV データが必要です。

```bash
# データ更新スクリプトを実行
python /c/_dev/repos/ai-agents/trader/scripts/auto_update_data.py

# 手動でデータ取得
python -m trader.run_update_data
```

---

## 7. 評価システムの使い方

評価システムは**戦略が過学習していないか**を統計的に検証します。

### 7.1 ウォークフォワード分析

過去データを「学習期間」と「テスト期間」に分けて、戦略の汎化性能を検証します。

```bash
cd /c/_dev/repos/ai-agents
python -c "
from trader.evaluation.walk_forward import walk_forward_analysis
import pandas as pd

# データ読み込み
df = pd.read_csv('C:/ai-data/trader/data/BTCUSDT_1d.csv', index_col=0, parse_dates=True)

# Walk-Forward 分析の実行
# IS: 学習期間2年、OOS: 検証期間6ヶ月、3ヶ月ずつ前進
result = walk_forward_analysis(
    data=df,
    strategy_fn=your_strategy_fn,     # 戦略関数
    optimize_fn=your_optimize_fn,     # パラメータ最適化関数
    in_sample_days=730,               # 学習期間（日）
    out_of_sample_days=180,           # 検証期間（日）
    step_days=90,                     # 前進幅（日）
)

print(f'ウォーク数: {result.num_walks}')
print(f'IS 平均リターン: {result.in_sample_avg_return:.2f}%')
print(f'OOS 平均リターン: {result.out_of_sample_avg_return:.2f}%')
print(f'OOS シャープ平均: {result.oos_sharpe_avg:.3f}')
print(f'一致率: {result.consistency_ratio:.1f}%')
print(f'劣化率 (IS/OOS): {result.degradation_ratio:.2f}')
print(f'統計的有意: {result.is_statistically_significant}')
"
```

**解釈の目安**:
- `consistency_ratio` > 60%: OOS でも安定して利益が出ている
- `degradation_ratio` ≈ 1.0: 過学習が少ない（2.0 以上は過学習の疑い）
- `is_statistically_significant` = True: p 値 < 0.05

### 7.2 モンテカルロシミュレーション

トレードの順番をランダムに並べ替えて、成績のバラつきを評価します。

```bash
python -c "
from trader.evaluation.monte_carlo import monte_carlo_simulation

# バックテストのトレードリターンから
trade_returns = [0.02, -0.01, 0.03, -0.005, 0.015, ...]  # 各トレードの収益率

result = monte_carlo_simulation(
    trade_returns=trade_returns,
    num_simulations=1000,
    initial_capital=10000.0,
)

print(f'元のリターン: {result.original_return_pct:.2f}%')
print(f'平均リターン: {result.mean_return_pct:.2f}%')
print(f'5パーセンタイル: {result.percentile_5:.2f}%')
print(f'95パーセンタイル: {result.percentile_95:.2f}%')
print(f'損失確率: {result.probability_of_loss:.1f}%')
print(f'破産確率 (DD>50%): {result.probability_of_ruin:.1f}%')
"
```

### 7.3 デフレートシャープレシオ（DSR）

複数の戦略を試した場合の**多重検定補正済みシャープレシオ**を計算します。

```bash
pytest /c/_dev/repos/ai-agents/trader/tests/test_deflated_sharpe.py -v
```

### 7.4 パフォーマンスメトリクス一覧

`trader.evaluation.metrics.calculate_metrics()` が返す指標:

| 指標 | 説明 | 良い値の目安 |
|-----|------|-----------|
| `total_return_pct` | 総リターン (%) | プラス |
| `annualized_return_pct` | 年率リターン (%) | > 20% |
| `max_drawdown_pct` | 最大ドローダウン (%) | > -30% |
| `sharpe_ratio` | シャープレシオ | > 1.0 |
| `sortino_ratio` | ソルティノレシオ | > 1.5 |
| `calmar_ratio` | カルマーレシオ | > 0.5 |
| `win_rate` | 勝率 (%) | > 50% |
| `profit_factor` | プロフィットファクター | > 1.5 |
| `excess_return_pct` | バイ&ホールド超過リターン | プラス |

---

## 8. ライブ取引（本番）

**警告**: ライブ取引は実際の資金を使用します。必ずペーパートレードで十分に検証してから実行してください。

### 8.1 ライブ取引への移行手順

```
[ペーパートレード] → [テストネット] → [ライブ（小額）] → [ライブ（本番）]
```

### 8.2 テストネットで動作確認

```env
# .env を更新
TRADER_MODE=testnet
BINANCE_TESTNET_API_KEY=your_testnet_key
BINANCE_TESTNET_API_SECRET=your_testnet_secret
```

```bash
python -m trader.testnet_one_order
# テストネットで 1 注文を実行して疎通確認
```

### 8.3 ライブ取引の有効化

ライブ取引には**2 重の安全ガード**があります。

```env
# .env に以下を追加（この文字列が正確に一致しないと動作しません）
TRADER_MODE=live
BINANCE_API_KEY=your_live_api_key
BINANCE_API_SECRET=your_live_api_secret
TRADER_LIVE_CONFIRM=I_UNDERSTAND_LIVE_TRADING_RISK
```

APIから直接 live モードへの切り替えは禁止されています（環境変数設定が必須）。

### 8.4 Go/No-Go チェック

ライブ取引前に必ず実行されるチェックリスト:

```bash
cd /c/_dev/repos/ai-agents
python -m trader.go_nogo
```

確認項目:
- API キーが設定・疎通できているか
- KILL_SWITCH ファイルが存在しないか
- 日次損失上限が設定されているか
- 注文管理 (ledger) が機能しているか

### 8.5 緊急停止（キルスイッチ）

取引を即座に停止するには複数の方法があります。

**方法 1: ファイルを作成**

```bash
# Windows (Git Bash)
touch /c/_dev/repos/ai-agents/KILL_SWITCH

# または
echo "STOP" > /c/_dev/repos/ai-agents/KILL_SWITCH
```

**方法 2: API 経由**

```bash
curl -X POST http://localhost:8501/api/trader/kill-switch
```

**方法 3: SHANON に話しかける**

```
「緊急停止して」
「トレードを止めて」
```

**キルスイッチの解除**

```bash
# ファイル削除
rm /c/_dev/repos/ai-agents/KILL_SWITCH

# または API 経由
curl -X DELETE http://localhost:8501/api/trader/kill-switch
```

---

## 9. SHANON 連携

SHANON バックエンドと連携することで、音声・テキストでトレードを操作できます。

### 9.1 SHANON スキルの確認

```bash
ls /c/_dev/repos/SHANON/Core/backend/skills/skill_trader.py
```

### 9.2 連携起動手順

```bash
# 1. Trader API サーバーを起動（ポート 8501）
cd /c/_dev/repos/ai-agents
uvicorn trader.api.server:app --host 127.0.0.1 --port 8501

# 2. SHANON バックエンドを起動（別ターミナル）
cd /c/_dev/repos/SHANON/Core/backend
python server.py
```

### 9.3 SHANON から使える操作

| 発話例 | 実行される操作 |
|-------|--------------|
| 「トレード結果は？」 | ポートフォリオ状態の取得 |
| 「今日の損益は？」 | 日次 PnL の確認 |
| 「取引を止めて」 | キルスイッチの有効化 |
| 「取引を再開して」 | キルスイッチの解除 |
| 「バックテスト結果は？」 | 直近のバックテスト成績確認 |
| 「取引モードはペーパーにして」 | モードを paper に変更 |

### 9.4 ヒューマン・イン・ザ・ループ

ライブモードで承認が必要な場合、シグナルは `C:\ai-data\trader\reports\pending_signals\` に保存されます。

```bash
# 保留中シグナルを確認
ls C:/ai-data/trader/reports/pending_signals/

# 承認する
curl -X POST http://localhost:8501/api/trader/approve \
  -H "Content-Type: application/json" \
  -d '{"signal_id": "signal_20260318_001", "approved": true, "reason": "承認"}'

# 拒否する
curl -X POST http://localhost:8501/api/trader/approve \
  -H "Content-Type: application/json" \
  -d '{"signal_id": "signal_20260318_001", "approved": false, "reason": "見送り"}'
```

---

## 10. API エンドポイント一覧

サーバー起動後、`http://localhost:8501/docs` で Swagger UI から全エンドポイントを確認できます。

### ヘルスチェック

| メソッド | エンドポイント | 説明 |
|--------|-------------|------|
| GET | `/api/trader/health` | サービス稼働確認 |

### ステータス系

| メソッド | エンドポイント | 説明 |
|--------|-------------|------|
| GET | `/api/trader/status` | ポートフォリオ全体状態 |
| GET | `/api/trader/go-nogo` | 取引可否チェック結果 |
| GET | `/api/trader/positions` | 保有ポジション一覧 |

### 結果・履歴系

| メソッド | エンドポイント | 説明 |
|--------|-------------|------|
| GET | `/api/trader/results/trades` | 取引履歴 |
| GET | `/api/trader/results/performance` | パフォーマンス指標 |
| GET | `/api/trader/results/signals` | シグナル一覧 |
| GET | `/api/trader/results/daily-report` | 日次レポート |

### コントロール系

| メソッド | エンドポイント | 説明 |
|--------|-------------|------|
| POST | `/api/trader/approve` | シグナルの承認/拒否 |
| POST | `/api/trader/mode` | 取引モード変更 |
| GET | `/api/trader/mode` | 現在のモード確認 |
| POST | `/api/trader/kill-switch` | 緊急停止 |
| DELETE | `/api/trader/kill-switch` | 緊急停止解除 |

### マーケット系

| メソッド | エンドポイント | 説明 |
|--------|-------------|------|
| GET | `/api/trader/market/ticker/{symbol}` | 最新価格取得 |
| GET | `/api/trader/market/ohlcv/{symbol}` | OHLCV データ取得 |

---

## 11. トラブルシューティング

### Q: `ModuleNotFoundError: No module named 'trader'`

```bash
# ai-agents ルートから実行していることを確認
cd /c/_dev/repos/ai-agents
python -m trader.xxx  # -m フラグを使う
```

### Q: LightGBM 警告が表示される

```
lightgbm がインストールされていません。モメンタムフォールバックを使用します。
```

GPU なし環境では正常動作します。LightGBM 戦略はシンプルなモメンタム戦略に自動フォールバックします。GPU 版を使いたい場合:

```bash
pip install lightgbm --install-option=--gpu
```

### Q: データが見つからない

```
FileNotFoundError: C:\ai-data\trader\data\BTCUSDT_1d.csv
```

```bash
# データ更新を実行
cd /c/_dev/repos/ai-agents
python trader/scripts/auto_update_data.py
```

### Q: API キーエラー（Binance）

```
binance {"code":-1102, "msg":"Mandatory parameter 'symbol' was not sent"}
```

`.env` の `BINANCE_API_KEY` と `BINANCE_API_SECRET` を確認してください。

### Q: KILL_SWITCH が解除できない

```bash
# ファイルを直接削除
rm "/c/_dev/repos/ai-agents/KILL_SWITCH"

# または Windows エクスプローラで C:\_dev\repos\ai-agents\KILL_SWITCH を削除
```

### Q: テストが失敗する

```bash
# 依存関係を再インストール
pip install -r requirements.txt

# 単一テストファイルで詳細を確認
cd /c/_dev/repos/ai-agents
pytest trader/tests/test_strategies.py -v --tb=short
```

### Q: SHANON から「スキルが見つかりません」

```bash
# skill_trader.py の存在を確認
ls /c/_dev/repos/SHANON/Core/backend/skills/skill_trader.py

# Trader API が起動しているか確認
curl http://localhost:8501/api/trader/health
```

---

## 12. FAQ

**Q: ペーパートレードと実際の取引の違いは何ですか？**

ペーパートレードは `PaperBroker` クラスを使用し、仮想資金で模擬注文を記録します。実際の取引所 API には接続しません（データ取得は行います）。

**Q: どの戦略が一番良いですか？**

市場環境によって異なります。アンサンブル戦略 (`ensemble`) は複数戦略の多数決なので、単一戦略より安定していることが多いですが、必ずしも最良ではありません。ウォークフォワード分析で自分の環境・時間軸で検証してください。

**Q: 日次損失上限を超えたらどうなりますか？**

`risk_guard.py` の `check_risk_limits()` が `(False, "Daily loss limit exceeded: ...")` を返し、取引が停止します。翌日（UTC 00:00 リセット）まで取引は再開されません。

**Q: GPU なしで LightGBM 戦略は使えますか？**

使えます。GPU なしの場合、`lightgbm_pred.py` は自動的にモメンタムフォールバック戦略（移動平均ベース）に切り替えます。精度は下がりますが正常に動作します。

**Q: 複数の銘柄を同時に取引できますか？**

`run_backtest_multi` 関数と `TRADER_SYMBOLS` 環境変数で複数銘柄に対応しています。ただしブローカーの対応状況（Binance: 暗号資産のみ、kabuStation: 日本株のみ）を確認してください。

**Q: バックテスト結果が良くても実際の取引で損をするのはなぜ？**

カーブフィッティング（過学習）が原因の可能性があります。ウォークフォワード分析とモンテカルロシミュレーションで汎化性能を必ず確認してください。スリッページ・手数料のパラメータ（`fee_rate`, `slippage_bps`）も実態に合わせて設定することが重要です。
