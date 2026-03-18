# AI Multi-Trader TODO リスト

> 最終更新: 2026-03-18

## 凡例

| ステータス | 意味 |
|-----------|------|
| `[ ]` | 未着手 |
| `[~]` | 進行中 |
| `[x]` | 完了 |
| `[-]` | 中止・不要 |

---

## Phase 1: Lv2→Lv3 基盤強化（費用 ¥0）

### ★★★★★ CPCV（Combinatorial Purged Cross-Validation）— 完了 ✅ 2026-03-18
> 目的: 金融時系列専用の交差検証で過適合（偽α）を排除

- [x] mlfinlab有料化のため自前実装（mlfinlab不要）
- [x] `evaluation/cpcv.py` 新規作成
  - [x] PurgedKFold 実装（リーケージ防止の時系列CV）
  - [x] CombinatorialPurgedKFold 実装（全組合せ検証、C(6,2)=15パス）
  - [x] Embargo期間の設定（OOS直後のデータを除外）
- [x] Probabilistic Sharpe Ratio (PSR) 実装
  - [x] `evaluation/probabilistic_sharpe.py` 新規作成
  - [x] 最小バックテスト期間 (MinBTL) の計算
- [x] 既存4戦略をCPCVで再評価（BTCUSDT 3,136本）
  - [x] 結果: MACD+RSI ✅(PSR=1.0) / ATR ⚠️(劣化3.17x) / MA Cross ❌(73%損失) / Ensemble △(PSR=0.71)
  - [x] 結果を `reports/cpcv_results.json` に保存
- [x] テスト作成（`tests/test_cpcv.py` — 43テストパス）

### ★★★★★ レジーム検出（HMM）— 完了 ✅ 2026-03-18
> 目的: bull/bear/sideways市場を自動分類し、市場状態に応じて戦略を切り替え

- [x] `pip install hmmlearn` インストール済み
- [x] `strategies/regime_detector.py` 新規作成
  - [x] GaussianHMM で3状態（bull/bear/sideways）を学習
  - [x] 特徴量: リターン、ボラティリティ
  - [x] オンライン推論（新しいキャンドルごとにレジーム更新）
- [x] レジーム別戦略マッピング
  - [x] bull: ATR Breakout + MACD+RSI を重視
  - [x] bear: 全戦略をキャッシュポジションに制限
  - [x] sideways: BB+RSI+ADX（平均回帰）を重視
- [x] `strategies/regime_ensemble.py` — レジーム考慮型アンサンブル
  - [x] 既存ensembleを拡張し、レジームで重みを動的変更
  - [x] STRATEGY_REGISTRY に `regime_ensemble` として登録
- [x] 実データ分析: BTC/ETH とも SIDEWAYS(81%確信度) → BB+RSI+ADX推奨
- [x] テスト作成（`tests/test_regime_detector.py` — 22テストパス）

### ★★★★☆ ポートフォリオ最適化 — 完了 ✅ 2026-03-18
> 目的: 個別銘柄独立判断 → 相関を考慮した統合ポジション管理でドローダウン削減

- [x] `pip install PyPortfolioOpt` インストール済み
- [x] `portfolio/optimizer.py` 新規作成
  - [x] 最大シャープ比ポートフォリオ（Mean-Variance Optimization）
  - [x] リスクパリティ（Equal Risk Contribution）
  - [x] 最小分散ポートフォリオ
  - [x] Black-Litterman モデル（ビュー付き最適化）→ BL(+40% BTC view)でSharpe 0.61
- [x] `portfolio/correlation.py` — 資産間相関分析
  - [x] ローリング相関行列の計算
  - [x] 危機モード検出 → BTC/ETH相関0.93で危機モード発動中
- [ ] 既存のper-asset独立取引 → ポートフォリオレベル配分に統合（Phase 2で対応）
- [x] テスト作成（`tests/test_portfolio.py` — 26テストパス）

---

## Phase 2: Lv3→Lv3.5 深層学習+強化学習（費用 ¥0）

### ★★★★☆ 強化学習（PPO/SAC）— 1-3ヶ月
> 目的: ポートフォリオ配分を動的に最適化する自律的エージェント

- [ ] `pip install stable-baselines3 gymnasium` をインストール
- [ ] `pip install finrl` をインストール（オプション）
- [ ] `rl/trading_env.py` — カスタムGymnasium環境
  - [ ] 観測空間: OHLCV + テクニカル指標 + ポートフォリオ状態
  - [ ] 行動空間: 各資産の配分比率（連続値）
  - [ ] 報酬関数: リスク調整済みリターン（Sharpe比ベース）
  - [ ] 取引コスト・スリッページを環境に組み込み
- [ ] `rl/train_agent.py` — エージェント訓練スクリプト
  - [ ] PPO (Proximal Policy Optimization) — 安定した学習
  - [ ] SAC (Soft Actor-Critic) — 探索と活用のバランス
  - [ ] GPU訓練（RTX 4070 Ti Super活用）
- [ ] `rl/evaluate_agent.py` — エージェント評価
  - [ ] Walk-Forward でRL vs ルールベース比較
  - [ ] Monte Carlo でロバスト性検証
- [ ] `strategies/rl_strategy.py` — RL戦略をSTRATEGY_REGISTRYに登録
- [ ] テスト作成（`tests/test_rl_trading_env.py`）

### ★★★☆☆ NLP感情分析（EDINET）— 2-4週間
> 目的: 開示文書の感情をスコア化し、シグナルフィルターとして活用

- [ ] `nlp/sentiment_analyzer.py` 新規作成
  - [ ] EDINET APIから決算短信PDFを自動取得
  - [ ] PDFテキスト抽出（pdfplumber / PyMuPDF）
  - [ ] 感情スコア計算（2方式）
    - [ ] キーワードベース（高速、API不要）
    - [ ] ローカルLLM（Ollama + Qwen2.5-7B、高精度）
  - [ ] スコアを `-1.0`（悲観）〜 `+1.0`（楽観）で出力
- [ ] `nlp/news_analyzer.py` — ニュース記事の感情分析
  - [ ] NewsAPI / RSS フィードから記事取得
  - [ ] 銘柄名でフィルタリング
  - [ ] 感情スコアを時系列で記録
- [ ] `strategies/sentiment_filter.py` — 感情フィルター戦略
  - [ ] 既存シグナルに感情スコアを乗算（負の感情時はシグナル抑制）
  - [ ] STRATEGY_REGISTRY に登録
- [ ] データソース: `data_sources/edinet.py`（既存）を活用
- [ ] テスト作成（`tests/test_sentiment_analyzer.py`）

### ★★★☆☆ LSTM/Transformer — 1-3ヶ月
> 目的: 深層学習モデルで時系列パターンを学習し、予測精度を向上

- [ ] `pip install torch` (GPU版) をインストール
- [ ] `models/lstm_predictor.py` 新規作成
  - [ ] Bi-directional LSTM + Attention
  - [ ] 入力: 過去60日のOHLCV + テクニカル指標
  - [ ] 出力: 翌日リターンの方向（分類）or 値（回帰）
  - [ ] GPU訓練（RTX 4070 Ti Super、16GB VRAM）
- [ ] `models/tft_predictor.py` — Temporal Fusion Transformer
  - [ ] Google提案のLSTM+Transformer ハイブリッドモデル
  - [ ] 可変長の過去データに対応
  - [ ] 特徴量重要度の解釈可能性
- [ ] `models/model_ensemble.py` — モデルアンサンブル
  - [ ] LightGBM + LSTM + TFT のStacking
  - [ ] メタモデル（LightGBM）で最終予測
- [ ] `strategies/deep_learning_strategy.py` — DL戦略
  - [ ] STRATEGY_REGISTRY に登録
  - [ ] CPU/GPUフォールバック対応
- [ ] テスト作成（`tests/test_lstm_predictor.py`, `tests/test_tft_predictor.py`）

---

## Phase 3: Lv3.5→Lv4 機関投資家グレード（費用あり）

### J-Quants Premium 移行（¥16,500/月）
- [ ] J-Quants Standard/Premium プラン契約
- [ ] 日中足データ（5分足/1分足）取得機能追加
- [ ] 信用残・投資部門別売買データ活用

### GNN セクター分析
- [ ] `pip install torch-geometric` をインストール
- [ ] `models/gnn_sector.py` — セクター間関係グラフ
- [ ] 先行指標銘柄の検出

### リアルタイムリスク管理
- [ ] WebSocket全ポジション損益監視
- [ ] VaR/CVaR動的計算
- [ ] 自動ストップロス・リバランス

### 代替データ（部分的）
- [ ] Googleトレンド API 統合（無料）
- [ ] Twitter/X センチメント（有料）

---

## インフラ・運用改善

### API キー登録
- [ ] J-Quants 登録（https://jpx-jquants.com/）
- [ ] EDINET 登録（https://disclosure.edinet-fsa.go.jp/）
- [ ] Alpaca 登録（https://app.alpaca.markets/signup）
- [ ] kabuStation 口座開設（https://kabu.com/）
- [ ] moomoo 口座開設（https://www.moomoo.com/jp/）
- [ ] `.env` に全キーを設定

### データ
- [x] 日足データ自動更新（Task Scheduler登録済み）
- [x] 4時間足データ追加（BTC/ETH 18,798行）
- [ ] 1時間足データ追加（LightGBM精度向上用）
- [ ] 日本株データ取得パイプライン構築

### 評価
- [x] Walk-Forward 検証実行済み（2026-03-18）
- [x] Monte Carlo シミュレーション実装済み
- [x] Deflated Sharpe Ratio 実装済み
- [ ] CPCV 導入（Phase 1）
- [ ] PSR 導入（Phase 1）

### ドキュメント
- [x] USAGE_MANUAL.pdf
- [x] STRATEGIES.pdf
- [x] COST_ANALYSIS.pdf
- [x] STOCK_API_GUIDE.pdf
- [x] LV4_ROADMAP.pdf
- [x] TEST_CHECKLIST.pdf
- [x] HAND_CHECK.pdf
- [x] ARCHITECTURE.png
- [x] FLOW.png

---

## 完了済み（v1.0.0 リリース — 2026-03-18）

- [x] config.py D:→C: パス修正
- [x] 評価システム（metrics / walk_forward / monte_carlo / deflated_sharpe）
- [x] 5新戦略（MACD+RSI / BB+RSI+ADX / Dual Momentum / ATR Breakout / Ensemble）
- [x] LightGBM GPU戦略
- [x] paper_engine_v2（全戦略対応バックテストエンジン）
- [x] J-Quants / EDINET / News Sentiment データソース
- [x] kabuStation / moomoo / Alpaca ブローカー
- [x] FastAPI 21エンドポイント + SHANON skill_trader.py
- [x] 初心者向け解説レポート（report_explainer.py）
- [x] ダッシュボード（dashboard/index.html）
- [x] Gmail日次レポートに解説レポート統合
- [x] デスクトップ起動ショートカット
- [x] 311テストパス（カバレッジ66%、新規モジュール92%）
