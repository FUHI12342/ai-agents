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

### ★★★★☆ 強化学習（PPO/SAC）— 完了 ✅ 2026-03-19
> 目的: ポートフォリオ配分を動的に最適化する自律的エージェント

- [x] `pip install stable-baselines3 gymnasium` インストール済み
- [x] `rl/trading_env.py` — マルチアセットGymnasium環境
  - [x] 11特徴量/資産 + ポートフォリオ状態
  - [x] Sharpe/Sortino/Returns 3種類の報酬関数
  - [x] 50%ドローダウンで自動終了
- [x] `rl/train_agent.py` — PPO/SAC訓練スクリプト
  - [x] GPU訓練（RTX 4070 Ti Super）
  - [x] VecNormalize + EvalCallback + チェックポイント
- [x] `rl/evaluate_agent.py` — Walk-Forward評価
- [x] `strategies/rl_strategy.py` → STRATEGY_REGISTRY "rl_ppo"
- [x] 訓練済みモデル: `ppo_trader.zip` (50k steps)
- [x] テスト作成（`tests/test_rl.py` — 52テストパス）

### ★★★☆☆ NLP感情分析（EDINET）— 完了 ✅ 2026-03-19
> 目的: 開示文書の感情をスコア化し、シグナルフィルターとして活用

- [x] `nlp/sentiment_analyzer.py` — EN+JA 60+キーワード辞書 + Ollama LLMモード
- [x] `nlp/news_analyzer.py` — NewsAPI/RSS/Fear&Greed統合タイムライン
- [x] `strategies/sentiment_filter.py` → STRATEGY_REGISTRY "sentiment_filter"
- [x] テスト作成（`tests/test_nlp.py` — 40テストパス）

### ★★★☆☆ LSTM/Transformer — 完了 ✅ 2026-03-19
> 目的: 深層学習モデルで時系列パターンを学習し、予測精度を向上

- [x] PyTorch 2.10.0+cu126 (GPU) インストール済み
- [x] `models/lstm_predictor.py` — BiLSTMAttention (双方向LSTM + Attention + FC)
  - [x] 14特徴量、シーケンス長60
  - [x] GPU訓練 (RTX 4070 Ti Super)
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

### GNN セクター分析 — 完了 ✅ 2026-03-19
- [x] Pure PyTorch GAT実装（torch-geometric不要）
- [x] 資産間相関グラフ + Lead-Lag検出
- [x] GPU推論対応
- [x] テスト（26テストパス）

### リアルタイムリスク管理 — 完了 ✅ 2026-03-19
- [x] Historical VaR/CVaR (95%/99%)
- [x] ボラティリティレジーム分類
- [x] 複合リスクスコア (0-100)
- [x] API 3エンドポイント追加
- [x] テスト（27テストパス）

### 代替データ — 完了 ✅ 2026-03-19
- [x] Googleトレンド統合（ディスクキャッシュ付き）
- [x] テスト（25テストパス）

---

## Phase 3 有料項目（未着手）

### 💰 J-Quants Premium 移行（¥16,500/月）
- [ ] Standard/Premium プラン契約
- [ ] 日中足データ（5分足/1分足）取得機能追加
- [ ] 信用残・投資部門別売買データ活用
- [ ] リアルタイム株価取得

### 💰 Twitter/X センチメント（有料API）
- [ ] X API Basic ($100/月) or Pro ($5,000/月)
- [ ] リアルタイムツイートセンチメント分析

---

## インフラ・運用改善

### API キー登録
- [x] J-Quants v2 APIキー取得・動作確認済み（2026-03-19）
- [x] NewsAPI キー取得・動作確認済み（2026-03-19）
- [x] Alpaca Key ID取得・ペーパー口座$100,000確認済み（2026-03-19）
- [ ] EDINET 登録（https://disclosure.edinet-fsa.go.jp/）
- [ ] 💰 kabuStation 口座開設（https://kabu.com/）— 日本株発注に必要
- [ ] 💰 moomoo 口座開設（https://www.moomoo.com/jp/）— 米国株発注に必要

### データ
- [x] 日足データ自動更新（Task Scheduler登録済み）
- [x] 4時間足データ追加（BTC/ETH 18,798行）
- [ ] 1時間足データ追加（LightGBM精度向上用）
- [ ] 日本株データ取得パイプライン構築

### 評価
- [x] Walk-Forward 検証実行済み（2026-03-18）
- [x] Monte Carlo シミュレーション実装済み
- [x] Deflated Sharpe Ratio 実装済み
- [x] CPCV 導入済み（Phase 1）
- [x] PSR 導入済み（Phase 1）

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
