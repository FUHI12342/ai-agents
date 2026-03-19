# AI Multi-Trader 完全ガイド
## 使い方から高度な活用テクニックまで

> 対象読者: 投資初心者・自動売買はじめての方
> バージョン: 1.0.0 | 最終更新: 2026-03-19

---

## 目次

1. [第1章: システム概要](#第1章-システム概要)
2. [第2章: セットアップ](#第2章-セットアップ)
3. [第3章: 基本的な使い方](#第3章-基本的な使い方)
4. [第4章: 11の取引戦略 完全解説](#第4章-11の取引戦略--完全解説)
5. [第5章: 評価システムの使い方](#第5章-評価システムの使い方)
6. [第6章: リスク管理](#第6章-リスク管理)
7. [第7章: 高度な活用テクニック](#第7章-高度な活用テクニック)
8. [第8章: ペーパートレードの始め方](#第8章-ペーパートレードの始め方)
9. [第9章: トラブルシューティング](#第9章-トラブルシューティング)
10. [第10章: 用語集](#第10章-用語集)
11. [付録](#付録)

---

# 第1章: システム概要

## 1.1 AI Multi-Trader とは何か

AI Multi-Trader は、**暗号資産・日本株・米国株**を対象に自動で売買シグナルを生成・実行する AIトレーディングシステムです。単なる「ルールベース自動売買」ではなく、機械学習・深層学習・強化学習という3種類のAI技術を組み合わせて、市場のパターンを認識します。

このシステムの最大の特徴は「**11の戦略が相互にチェックしあう多数決構造**」です。1つの戦略が間違えても、他の戦略が補正することで精度を高めます。

## 1.2 従来の自動売買ツールとの違い（AIの差別化ポイント5つ）

**ポイント1: 相場環境を自動認識する**

従来ツールは「上がったら買え」「下がったら売れ」という固定ルールで動作します。しかし相場には「トレンド相場（一方向に動く）」「レンジ相場（横ばい）」「暴落相場」の3つの環境があり、それぞれ有効な戦略が異なります。

AI Multi-Trader は**隠れマルコフモデル（HMM）**という統計モデルで相場環境をリアルタイム分類し、環境に応じて戦略の重みを自動調整します。現在の実データ分析では「BTC/ETH ともに SIDEWAYS（横ばい）81%確信度」という判断が得られており、この場合は BB+RSI+ADX（平均回帰戦略）の重みが自動的に高くなります。

**ポイント2: 機械学習が「人間の目」では見えないパターンを発見する**

LightGBM（GPU加速）は14種類のテクニカル指標を同時に学習し、「この組み合わせのときに明日上がる確率が高い」というパターンを数千本のローソク足データから自動抽出します。人間が手動でルールを書く必要がありません。

**ポイント3: 強化学習エージェントが「報酬を最大化する行動」を自律的に学ぶ**

PPO（Proximal Policy Optimization）という強化学習アルゴリズムで訓練されたエージェントは、ゲームのAIが自力でスコアを上げるように、取引シミュレーション環境の中でシャープレシオを最大化する行動パターンを自力で獲得します。人間が教えたルールではなく、試行錯誤から学んだ戦略です。

**ポイント4: ニュース感情を数値化してシグナルをフィルタリングする**

NewsAPI・RSS・Fear & Greed Index（恐怖と欲望指数）から市場のセンチメント（心理状態）をスコア化（-1.0〜+1.0）し、「ニュースが極端に悲観的な時は買いシグナルを抑制する」というフィルタリングを行います。数字だけでなく「空気を読む」能力を持っています。

**ポイント5: 過学習（カーブフィッティング）を統計的に検出する**

多くの自動売買ツールは「過去のデータで最高の成績を出せるようにパラメータを調整」します。これは過去には機能しても未来には通用しません（過学習）。AI Multi-Trader は**CPCV（組合せパージドクロスバリデーション）** と**Probabilistic Sharpe Ratio（PSR）**という金融時系列専用の統計検定を実装し、「この戦略は本当に有効か、それとも偶然か」を数値で判定します。

## 1.3 対応市場

| カテゴリ | 代表銘柄 | データソース | 発注ブローカー |
|--------|---------|------------|-------------|
| 暗号資産 | BTC/USDT, ETH/USDT | Binance API | Binance (ccxt) |
| 日本株 | 7203 トヨタ等 | J-Quants API | kabuStation (auカブコム証券) |
| 米国株 | AAPL, TSLA等 | Yahoo Finance | moomoo / Alpaca |
| 日本企業開示情報 | 有価証券報告書等 | EDINET API v2 | データ取得のみ |

初心者は**暗号資産（BTC/USDT）のペーパートレード**から始めることを強く推奨します。24時間365日取引でき、少額から試せ、APIも無料で取得できるためです。

## 1.4 アーキテクチャ図（テキストベース）

```
┌─────────────────────────────────────────────────────────────────┐
│                     AI Multi-Trader システム                      │
├─────────────────────────────────────────────────────────────────┤
│                                                                   │
│  ┌──────────────┐   ┌──────────────┐   ┌──────────────────────┐ │
│  │ データソース層  │   │   戦略層      │   │    リスク管理層        │ │
│  │              │   │              │   │                      │ │
│  │ Binance API  │──▶│ MA Cross     │   │ VaR / CVaR           │ │
│  │ J-Quants     │   │ MACD+RSI     │──▶│ 日次損失上限           │ │
│  │ Yahoo Finance│   │ BB+RSI+ADX   │   │ キルスイッチ           │ │
│  │ NewsAPI      │   │ Dual Momentum│   │ ボラティリティレジーム  │ │
│  │ EDINET       │   │ ATR Breakout │   │                      │ │
│  └──────────────┘   │ LightGBM GPU │   └──────────┬───────────┘ │
│                      │ Ensemble     │              │             │
│  ┌──────────────┐   │ Regime Ens.  │              │             │
│  │ ML/DL エンジン │   │ RL PPO       │              ▼             │
│  │              │   │ Sentiment    │   ┌──────────────────────┐ │
│  │ LightGBM GPU │   │ LSTM Pred    │   │    実行エンジン         │ │
│  │ BiLSTM+Attn  │   └──────┬───────┘   │                      │ │
│  │ PPO強化学習   │          │           │ Paper Engine V2      │ │
│  │ GNN資産分析   │          ▼           │ Binance / kabu       │ │
│  └──────────────┘   ┌──────────────┐   │ moomoo / Alpaca      │ │
│                      │ Regime       │   └──────────┬───────────┘ │
│  ┌──────────────┐   │ Detector HMM │              │             │
│  │ 評価システム  │   │ (bull/bear/  │              ▼             │
│  │              │   │  sideways)   │   ┌──────────────────────┐ │
│  │ Walk-Forward │   └──────────────┘   │   FastAPI サーバー     │ │
│  │ Monte Carlo  │                      │   :8501               │ │
│  │ CPCV / PSR   │                      └──────────┬───────────┘ │
│  │ Deflated SR  │                                 │             │
│  └──────────────┘                                 ▼             │
│                                         ┌────────────────────┐  │
│                                         │  SHANON AI連携      │  │
│                                         │  ダッシュボード      │  │
│                                         │  Gmail日次レポート  │  │
│                                         └────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

# 第2章: セットアップ

## 2.1 必要なソフトウェア

| ソフトウェア | バージョン | 用途 | 入手先 |
|------------|----------|------|-------|
| Python | 3.12以上 | ランタイム | python.org |
| Git | 最新版 | ソース管理 | git-scm.com |
| NVIDIA GPU | RTX 4070 Ti Super推奨 | LightGBM/LSTM/PPO訓練 | オプション |
| CUDA | 12.x | GPU計算 | nvidia.com/cuda |

⚠️ **GPU は必須ではありません。** GPUがない場合、LightGBM は自動的にモメンタムフォールバック（移動平均ベース）に切り替わり、LSTM/PPO は CPU で動作します。精度は低下しますが、システムは正常に動作します。

## 2.2 インストール手順（ステップバイステップ）

**ステップ1: リポジトリへ移動**

```bash
cd /c/_dev/repos/ai-agents
```

**ステップ2: 依存パッケージをインストール**

```bash
pip install -r requirements.txt
```

**ステップ3: FastAPI / uvicorn のインストール（requirements.txtに含まれない場合）**

```bash
pip install fastapi uvicorn pydantic
```

**ステップ4: 機械学習ライブラリのインストール**

```bash
# LightGBM（GPU版）
pip install lightgbm --install-option=--gpu

# 強化学習
pip install stable-baselines3 gymnasium

# PyTorch（GPU版 CUDA 12.6）
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu126
```

**ステップ5: インストール確認**

```bash
cd /c/_dev/repos/ai-agents
python -c "import trader; print('インストール成功')"
# → インストール成功 と表示されればOK
```

## 2.3 APIキーの取得と設定（.env ファイル）

プロジェクトルート `C:\_dev\repos\ai-agents\` に `.env` ファイルを作成します。

```env
# ============================================================
# 暗号資産 - Binance（ペーパートレードのみなら空でもOK）
# ============================================================
BINANCE_API_KEY=あなたのBinanceAPIキー
BINANCE_API_SECRET=あなたのBinanceAPIシークレット

# Binance テストネット（仮想取引用）
BINANCE_TESTNET_API_KEY=テストネットAPIキー
BINANCE_TESTNET_API_SECRET=テストネットAPIシークレット

# ============================================================
# 日本株データ - J-Quants（無料プラン対応）
# ============================================================
JQUANTS_MAIL=登録メールアドレス@example.com
JQUANTS_PASSWORD=J-Quantsパスワード
JQUANTS_REFRESH_TOKEN=（初回起動時に自動取得）

# ============================================================
# 日本株発注 - kabuStation（au カブコム証券）
# ============================================================
KABU_API_KEY=kabuステーションAPIキー
KABU_API_PASSWORD=kabuステーションパスワード

# ============================================================
# 米国株 - Alpaca（ペーパートレード無料）
# ============================================================
ALPACA_API_KEY=AlpacaのAPIキー
ALPACA_API_SECRET=AlpacaのAPIシークレット
ALPACA_BASE_URL=https://paper-api.alpaca.markets

# ============================================================
# 米国株 - moomoo（富途証券）
# ============================================================
MOOMOO_HOST=127.0.0.1
MOOMOO_PORT=11111
MOOMOO_TRADING_ENV=SIMULATE

# ============================================================
# ニュース感情分析（オプション）
# ============================================================
NEWSAPI_KEY=NewsAPIのキー

# ============================================================
# トレード基本設定
# ============================================================
TRADER_MODE=paper          # paper（安全）| testnet | live（危険）
TRADER_SYMBOLS=BTC/USDT
CAPITAL_AMOUNT=10000.0
CAPITAL_CCY=JPY
JPY_PER_USDT=150.0

# リスク設定
MAX_DAILY_LOSS_JPY=1000.0
MAX_POSITION_NOTIONAL_QUOTE=100.0
MAX_POSITION_NOTIONAL_JPY=15000.0
MAX_SPREAD_BPS=30.0

# ============================================================
# ライブ取引の安全ガード（live モード時のみ有効化）
# ============================================================
# TRADER_LIVE_CONFIRM=I_UNDERSTAND_LIVE_TRADING_RISK
```

### APIキー取得ガイド

**Binance**
1. [binance.com](https://www.binance.com) にログイン
2. アカウント → APIマネジメント → 「APIを作成」
3. 権限: 「読み取り」と「スポット取引」のみ許可（出金権限は不要）
4. テストネット用: [testnet.binance.vision](https://testnet.binance.vision) で別途取得

**J-Quants（日本株データ）**
1. [jpx-jquants.com](https://jpx-jquants.com) でアカウント作成
2. 無料プラン: 日次OHLCVデータ、上場企業一覧が利用可能
3. メールアドレスとパスワードを `.env` に設定するだけ

**Alpaca（米国株）**
1. [app.alpaca.markets](https://app.alpaca.markets) でアカウント作成（完全無料）
2. Paper Trading API キーを取得
3. `ALPACA_BASE_URL=https://paper-api.alpaca.markets` で安全に開始
4. ペーパー口座には仮想資金 $100,000 が付与される

**NewsAPI（ニュース感情分析）**
1. [newsapi.org](https://newsapi.org) でアカウント作成（無料）
2. APIキーを取得して `.env` の `NEWSAPI_KEY` に設定

## 2.4 デスクトップショートカットからの起動

システムにはデスクトップショートカットが用意されています。ダブルクリックするだけでAPIサーバーとデータ更新が自動起動します。

手動で起動する場合:

```bash
# APIサーバーを起動
cd /c/_dev/repos/ai-agents
uvicorn trader.api.server:app --host 0.0.0.0 --port 8501 --reload
```

## 2.5 ダッシュボードへのアクセス

サーバー起動後、ブラウザで以下のURLを開きます:

- **ダッシュボード**: http://localhost:8501/api/trader/dashboard
- **Swagger UI（API仕様書）**: http://localhost:8501/docs
- **ヘルスチェック**: http://localhost:8501/api/trader/health

---

# 第3章: 基本的な使い方

## 3.1 ダッシュボードの見方（各パネルの意味）

ダッシュボードは以下のパネルで構成されています:

**ポートフォリオパネル（左上）**
- `Total Equity`: 総資産評価額（現金 + 保有資産の時価）
- `Cash`: 待機中の現金（USDT）
- `Daily PnL`: 本日の損益（プラスが利益、マイナスが損失）
- `Daily PnL %`: 本日の損益率

**ポジションパネル（中央）**
- 現在保有している銘柄一覧
- `Entry Price`: 購入時の価格
- `Current Price`: 現在価格
- `Unrealized PnL`: 含み損益（まだ決済していない損益）

**シグナルパネル（右）**
- 各戦略が出しているシグナル（BUY / SELL / HOLD）
- Confidence スコア（0〜1、高いほど一致度が高い）

**リスクパネル（下部）**
- Risk Score（0〜100、高いほどリスクが高い）
- VaR（バリューアットリスク）
- 現在のボラティリティレジーム（LOW / NORMAL / HIGH / EXTREME）

## 3.2 ポートフォリオ状態の確認

APIから直接確認することもできます:

```bash
# ポートフォリオ全体状況
curl http://localhost:8501/api/trader/status

# ポジション一覧
curl http://localhost:8501/api/trader/positions

# 取引可否チェック（Go/No-Go）
curl http://localhost:8501/api/trader/go-nogo
```

## 3.3 取引シグナルの読み方

システムは各ローソク足（通常は日足）の終値確定後にシグナルを計算します:

| シグナル値 | 意味 | システムの行動 |
|-----------|------|--------------|
| `1` (BUY) | ロングポジションを取る | 設定した金額分のBTCを購入 |
| `0` (SELL/CASH) | 現金に戻す | 保有BTCをすべて売却 |
| `-1` (NO SIGNAL) | 変化なし | 現在のポジションを維持 |

シグナルには**理由文字列**が付属します。例えば `macd_cross_up_rsi_45.3` は「MACDがゴールデンクロス、かつRSIが45.3（過買いでない）」という意味です。

## 3.4 日次レポートメールの見方

毎日設定した時刻に Gmail でレポートが届きます（`send_daily_report_gmail.py` による）。

レポートの構成:
1. **サマリー**: 本日の損益、累積損益、勝率
2. **取引一覧**: 本日実行された全取引の詳細
3. **戦略別パフォーマンス**: 各戦略の貢献度
4. **初心者向け解説**: 「なぜこのシグナルが出たのか」を平易な日本語で説明

## 3.5 初心者向け解説レポートの活用

`report_explainer.py` は取引結果を「投資初心者が理解できる言葉」で解説します。

```bash
# 解説レポートを生成
cd /c/_dev/repos/ai-agents
python -m trader.report_explainer

# または API 経由
curl http://localhost:8501/api/trader/results/daily-report
```

出力例:
```
【本日の取引解説】
BTC/USDT で「買い」シグナルが出ました。

理由:
- MACDがシグナルラインを下から上に突き抜けました（上昇トレンドの開始を示唆）
- RSIは45で、まだ過熱感はありません（70以上が過熱）
- 相場環境: 強気相場（BULL）と判定されています

結果: +2.3%の利益が出ました。
```

---

# 第4章: 11の取引戦略 — 完全解説

AI Multi-Trader には11の戦略が登録されています。それぞれ得意な相場環境が異なり、相互補完的に動作します。

---

## 戦略1: MA Cross（移動平均クロス）

**キー名**: `ma_cross` | **難易度**: ★☆☆☆☆（最もシンプル）

### 仕組み

「短期移動平均線」と「長期移動平均線」という2本の線を使います。移動平均とは過去N日間の終値の平均値を繋いだ線です。

```
[価格チャートのイメージ]

価格 ↑
     |      ___/‾‾‾‾
     |   __/
     |  /  ← ゴールデンクロス（BUY）
     | /
  ___/__________ 短期MA（5日）
 /‾‾‾‾‾‾‾‾‾‾‾‾ 長期MA（20日）
──────────────────────────────→ 時間
```

- **ゴールデンクロス**: 短期MAが長期MAを**下から上に**突き抜けた → 買いシグナル（1）
- **デッドクロス**: 短期MAが長期MAを**上から下に**突き抜けた → 売りシグナル（0）

### パラメータと推奨設定

| パラメータ | デフォルト | 意味 |
|----------|----------|------|
| `ma_short` | 5 | 短期移動平均の日数 |
| `ma_long` | 20 | 長期移動平均の日数 |

短期を長くするほど（例: 10）ダマシが減りますが反応も遅くなります。

### 得意な相場 / 苦手な相場

- ✅ 得意: トレンドが明確な相場（上昇または下落が続く局面）
- ❌ 苦手: 横ばい相場（頻繁なダマシクロスで損失が積み重なる）

### CPCV検証結果

- **BTCUSDT日足 3,136本での検証**: ❌ PSR=0.32（73%の確率で損失）
- 単体での使用は推奨せず、アンサンブルの構成要素として機能させることを推奨

---

## 戦略2: MACD + RSI（トレンド複合戦略）

**キー名**: `macd_rsi` | **難易度**: ★★☆☆☆

### 仕組み

MACDは「短期EMA（指数移動平均）と長期EMAの差」を使って、トレンドの勢いと転換点を検出します。RSIは「直近の上昇幅 ÷ 上昇幅+下落幅 × 100」で0〜100のスコアを算出し、買われすぎ・売られすぎを判定します。

```
MACD の仕組み:
EMA(12日) - EMA(26日) = MACD Line
MACD Line の EMA(9日) = Signal Line
MACD Line - Signal Line = Histogram（柱）

BUY条件:  Histogram が マイナスからプラスに転換
          かつ RSI < 70（過買いでない）

SELL条件: Histogram が プラスからマイナスに転換
          または RSI > 80（過買い）
```

### パラメータと推奨設定

| パラメータ | デフォルト | 意味 |
|----------|----------|------|
| `macd_fast` | 12 | EMA短期期間 |
| `macd_slow` | 26 | EMA長期期間 |
| `macd_signal` | 9 | シグナルEMA期間 |
| `rsi_period` | 14 | RSI計算期間 |
| `rsi_overbought` | 70.0 | この値以上でBUY抑制 |
| `rsi_sell_threshold` | 80.0 | この値以上でSELL |

### 得意な相場 / 苦手な相場

- ✅ 得意: トレンド転換点の検出、中〜長期トレンド追従
- ❌ 苦手: 急騰急落が激しい相場、レンジ相場での連続ダマシ

### CPCV検証結果

- **BTCUSDT日足での検証**: ✅ **PSR=1.0**（最優秀）
- IS（学習期間）・OOS（検証期間）ともに安定したパフォーマンスを示した唯一の戦略
- **単体で最も信頼性が高く、初心者に最も推奨できる戦略**

---

## 戦略3: BB + RSI + ADX（レンジ相場特化）

**キー名**: `bb_rsi_adx` | **難易度**: ★★★☆☆

### 仕組み

3つの指標を組み合わせて「レンジ相場での割安・割高」を精密に判定します。

```
ボリンジャーバンド（BB）:
  上限 = 20日SMA + 2σ（標準偏差）
  中央 = 20日SMA
  下限 = 20日SMA - 2σ

ADX（平均方向性指数）:
  0〜100 の値で「トレンドの強さ」を測定
  25以下: レンジ相場（方向感なし）
  40以上: 強いトレンド相場

BUY条件:  価格 < 下限BB（売られすぎ）
          かつ RSI < 30（売られすぎ）
          かつ ADX < 25（レンジ相場）

SELL条件: 価格 > 上限BB（買われすぎ）
          または RSI > 70（買われすぎ）
          または ADX > 40（トレンド出現）
```

### パラメータと推奨設定

| パラメータ | デフォルト | 意味 |
|----------|----------|------|
| `bb_period` | 20 | ボリンジャーバンドの期間 |
| `bb_std` | 2.0 | バンド幅（標準偏差の倍率） |
| `rsi_period` | 14 | RSI期間 |
| `adx_period` | 14 | ADX期間 |
| `rsi_oversold` | 30.0 | この値以下でBUY候補 |
| `adx_range_max` | 25.0 | この値以下がレンジ相場 |
| `adx_trend_min` | 40.0 | この値以上でSELL |

### 得意な相場 / 苦手な相場

- ✅ 得意: 横ばい・レンジ相場（「売られすぎたら買い戻し」が機能する）
- ✅ 得意: 現在のBTC/ETH相場（SIDEWAYS 81%確信度）に特に適合
- ❌ 苦手: 強いトレンド相場（ADXフィルターが機能する設計だが、急落時に損失）

---

## 戦略4: Dual Momentum（デュアルモメンタム）

**キー名**: `dual_momentum` | **難易度**: ★★☆☆☆

### 仕組み

ゲイリー・アントナッチが提唱した「月1回リバランスのシンプル運用」戦略です。2種類のモメンタムを確認します。

```
絶対モメンタム: 過去12ヶ月のリターン > リスクフリーレート（年率5%）
相対モメンタム: 過去12ヶ月のリターン > ベンチマークのリターン

判定:
  両方プラス → ロング保有（BUY = 1）
  絶対のみマイナス → キャッシュ保持（SELL = 0）
  相対がマイナス → キャッシュ保持（SELL = 0）
```

**特徴**: 月に1回だけチェックするので、取引頻度が非常に低く、手数料コストを抑えられます。

### パラメータと推奨設定

| パラメータ | デフォルト | 意味 |
|----------|----------|------|
| `lookback_months` | 12 | モメンタム計算期間（月数） |
| `risk_free_rate` | 0.05 | リスクフリーレート（年率5%） |
| `benchmark_monthly_return` | 0.0 | ベンチマークの月次リターン |

### 得意な相場 / 苦手な相場

- ✅ 得意: 長期トレンド相場での資産保全（暴落時にキャッシュへ退避）
- ✅ 得意: 忙しくて毎日チェックできない投資家
- ❌ 苦手: 短期的な価格変動（月1回しかシグナルを更新しない）

---

## 戦略5: ATR Breakout（ATRチャネルブレイクアウト）

**キー名**: `atr_breakout` | **難易度**: ★★★☆☆

### 仕組み

ATR（Average True Range、平均真の値幅）を使ってチャネルを構築し、価格がそのチャネルを上方ブレイクした時に買います。

```
チャネル上限 = SMA(20) + 2 × ATR(14)
チャネル中央 = SMA(20)

BUY:  価格 > チャネル上限 → ブレイクアウト確認

SELL（いずれか先に発生した方）:
  1. 価格 < SMA（中央線割れ）
  2. トレーリングストップ: 最高値 - 2 × ATR を下回る
```

トレーリングストップとは「上昇とともにストップ価格も上がっていく」保護機能です。例えばBTCが500万円まで上昇した後、2×ATR=20万円なら480万円が自動ストップになります。

### パラメータと推奨設定

| パラメータ | デフォルト | 意味 |
|----------|----------|------|
| `sma_period` | 20 | SMA期間 |
| `atr_period` | 14 | ATR期間 |
| `atr_multiplier` | 2.0 | チャネル幅（ATR倍率） |
| `trail_atr_multiplier` | 2.0 | トレーリングストップ幅 |

### 得意な相場 / 苦手な相場

- ✅ 得意: 急騰・強いブレイクアウトが発生する相場
- ❌ 苦手: レンジ相場（ブレイクアウトと見せかけてすぐ元に戻る「ダマシ」が多発）

### CPCV検証結果

- ⚠️ **OOS（検証期間）での劣化が3.17倍**: ISでは機能するが、OOSではパフォーマンスが大幅低下
- 単体使用は非推奨。アンサンブルの構成要素として活用

---

## 戦略6: LightGBM GPU（機械学習予測）

**キー名**: `lightgbm_pred` | **難易度**: ★★★★☆（自動設定）

### 仕組み

LightGBM（Light Gradient Boosting Machine）は、大量のデータから「特徴量の組み合わせ」を自動学習する機械学習アルゴリズムです。

```
入力特徴量（14種類）:
  - リターン（1日・5日・20日）
  - 移動平均比（MA5/MA20 ratio）
  - RSI（14日）
  - ATR（14日）
  - ボリュームベース指標
  - その他テクニカル指標

出力:
  明日の価格が「上昇するか否か」の確率
  確率 > 0.5: BUY（1）
  確率 ≤ 0.5: SELL（0）
```

GPUを使うことで、RTX 4070 Ti Superでは数千本分のデータ学習が数秒で完了します。

### GPU非搭載時のフォールバック

GPUやLightGBMがない場合、自動的にモメンタムフォールバック戦略（移動平均ベース）に切り替わります。`lightgbm がインストールされていません` という警告が出ても正常動作します。

### 得意な相場 / 苦手な相場

- ✅ 得意: 過去パターンが繰り返される局面（特にBTCの季節性）
- ❌ 苦手: 前例のない市場イベント（コロナショック、FTX崩壊など）

---

## 戦略7: Ensemble（アンサンブル多数決）

**キー名**: `ensemble` | **難易度**: ★★★★☆（自動）

### 仕組み

MA Cross・MACD+RSI・BB+RSI+ADX・ATR Breakout の4戦略を同時に動かし、「多数決」でシグナルを決定します。さらに各戦略に**アダプティブ重み**を付けており、直近で当たっている戦略の重みを自動的に高くします。

```
4戦略の投票例:
  MA Cross     → SELL（0）
  MACD+RSI     → BUY（1）  ← 重み 1.5（最近好調）
  BB+RSI+ADX   → BUY（1）  ← 重み 1.8（最近好調）
  ATR Breakout → HOLD（-1） ← 棄権

BUY票の重み合計: 1.5 + 1.8 = 3.3
SELL票の重み合計: 1.0

→ 最終シグナル: BUY（confidence = 2/4 = 0.5）
```

アダプティブ重み更新:
- 勝ち判定の戦略: 重み × 1.1（上限3.0）
- 負け判定の戦略: 重み × 0.9（下限0.1）

### 得意な相場 / 苦手な相場

- ✅ 得意: 様々な相場環境（複数戦略の相互補完でリスク分散）
- ✅ 得意: 単一戦略より安定したパフォーマンス

### CPCV検証結果

- △ **PSR=0.71**: 単体の MACD+RSI（PSR=1.0）より低いが、MA Cross単体（PSR=0.32）よりは優秀
- 相場環境を考慮しない単純多数決の限界が見られる → Regime Ensembleが改善版

---

## 戦略8: Regime Ensemble（レジーム対応アンサンブル）

**キー名**: `regime_ensemble` | **難易度**: ★★★★★（自動）

### 仕組み

アンサンブルを相場環境認識（HMM）と組み合わせた最高度な戦略です。相場の「レジーム（状態）」によって、各サブ戦略の重みを動的に変更します。

```
レジーム別の重み配分:

BULL（上昇相場）:
  MA Cross     × 1.2
  MACD+RSI     × 1.5  ← トレンド追従を重視
  BB+RSI+ADX   × 0.5  ← 平均回帰を軽視
  ATR Breakout × 1.5  ← ブレイクアウトを重視

BEAR（下降相場）:
  全戦略        × 0.5  ← 全体的に保守的
  + キャッシュバイアス（SELL方向に追加圧力）

SIDEWAYS（横ばい相場）:
  MA Cross     × 0.6
  MACD+RSI     × 0.7
  BB+RSI+ADX   × 1.8  ← 平均回帰を最重視
  ATR Breakout × 0.5
```

実データ分析結果: BTC/ETH ともに現在は SIDEWAYS 81%確信度 → BB+RSI+ADX が主導

### 得意な相場 / 苦手な相場

- ✅ 得意: あらゆる相場（レジーム認識により自動適応）
- ✅ 得意: HMMが正確に相場を分類できる中〜長期の相場変動
- ❌ 苦手: レジームが頻繁に切り替わる不安定な相場

---

## 戦略9: RL PPO（強化学習エージェント）

**キー名**: `rl_ppo` | **難易度**: ★★★★★（自動）

### 仕組み

PPO（Proximal Policy Optimization）はロボット制御やゲームAIで実績のある強化学習アルゴリズムです。「取引環境」というシミュレーターの中で、エージェントが試行錯誤しながらシャープレシオを最大化する行動方針を学習します。

```
エージェントの学習環境:
  状態（State）: 11特徴量/銘柄 + ポートフォリオ状態
  行動（Action）: 各銘柄への配分比率（連続値）
  報酬（Reward）: Sharpe ratio / Sortino ratio / Returns から選択
  終了条件: ドローダウン50%超で強制終了

訓練規模: 50,000ステップ（RTX 4070 Ti Super使用）
モデルファイル: C:\ai-data\trader\models\ppo_trader.zip
```

学習済みモデルは`ppo_trader.zip`として保存されており、追加訓練なしですぐに使用できます。

### 得意な相場 / 苦手な相場

- ✅ 得意: 訓練データと類似したパターンの相場
- ✅ 得意: マルチアセットのポートフォリオ配分最適化
- ❌ 苦手: 訓練データに含まれない全く新しい市場イベント

---

## 戦略10: Sentiment Filter（ニュース感情フィルター）

**キー名**: `sentiment_filter` | **難易度**: ★★★☆☆

### 仕組み

他の戦略が生成したシグナルを「ニュースの感情」で修飾・フィルタリングします。単独でも動作しますが、主に他戦略のラッパーとして使います。

```
センチメントスコア: -1.0（極度の悲観） 〜 +1.0（極度の楽観）

スコアとフィルタリングの対応:
  -0.6以下（very_bearish）: BUYシグナルを強制的に HOLD に変換
  -0.2〜-0.6（bearish）:    BUYシグナルを HOLD に変換
  +0.6以上（very_bullish）: SELLシグナルを HOLD に変換

データソース:
  - NewsAPI（英語ニュース）
  - RSS（日本語ニュース）
  - Fear & Greed Index（暗号資産特化の市場心理指数）
  - EDINET（日本企業開示文書 + Ollama LLM感情分析）
```

### 得意な相場 / 苦手な相場

- ✅ 得意: 大きなニュースイベント前後（FRB発言、ハッキング報道など）
- ❌ 苦手: ニュースと逆方向に相場が動く局面（「噂で買って事実で売る」）

---

## 戦略11: LSTM Prediction（深層学習時系列予測）

**キー名**: `lstm_pred` | **難易度**: ★★★★★（自動）

### 仕組み

LSTM（Long Short-Term Memory）は時系列データに特化した深層学習モデルです。本システムでは **BiLSTM + Attention** という最新のアーキテクチャを採用しています。

```
モデルアーキテクチャ:
  入力: 14特徴量 × 60ステップのシーケンス
  └─ BiLSTM 層 × 2（双方向で過去と文脈を両方参照）
     └─ Attention 層（重要な時点に集中する仕組み）
        └─ Fully Connected 層
           └─ 出力: 翌日の価格方向（上昇/下落の確率）

特徴量（14種類）:
  close価格の正規化値、出来高、RSI、MACD、BB幅、
  ATR、モメンタム、5日/20日リターン、等

訓練: RTX 4070 Ti Super で GPU訓練
モデルファイル: C:\ai-data\trader\models\lstm_predictor.pkl
```

### 得意な相場 / 苦手な相場

- ✅ 得意: 過去パターンが繰り返される相場（BTCの4年サイクルなど）
- ✅ 得意: 4時間足での精度が日足より高い（より細かいパターンを学習）
- ❌ 苦手: 訓練データに含まれない相場（ブラックスワンイベント）

---

# 第5章: 評価システムの使い方

「バックテストで儲かった」は信頼できません。過去のデータで良い成績を出せるようにパラメータを調整するのは簡単だからです（過学習）。AI Multi-Trader は複数の統計的手法で「本当に有効な戦略かどうか」を検定します。

## 5.1 Walk-Forward分析の見方（IS vs OOS）

**IS（In-Sample）** = 学習期間、**OOS（Out-of-Sample）** = 検証期間

過去のデータを「学習用」と「テスト用」に分割し、学習データで最適化したパラメータがテストデータでも機能するか検証します。

```bash
cd /c/_dev/repos/ai-agents
python -c "
from trader.evaluation.walk_forward import walk_forward_analysis
import pandas as pd

df = pd.read_csv('C:/ai-data/trader/data/BTCUSDT_1d.csv',
                 index_col=0, parse_dates=True)
result = walk_forward_analysis(
    data=df,
    strategy_fn=your_strategy_fn,
    in_sample_days=730,      # 学習期間2年
    out_of_sample_days=180,  # 検証期間6ヶ月
    step_days=90,            # 3ヶ月ずつ前進
)
print(f'一致率: {result.consistency_ratio:.1f}%')
print(f'劣化率: {result.degradation_ratio:.2f}')
"
```

**解釈の目安**:

| 指標 | 良い値 | 悪い値 | 意味 |
|-----|-------|-------|------|
| consistency_ratio | > 60% | < 40% | OOSで安定して利益が出ているか |
| degradation_ratio | ≈ 1.0 | > 2.0 | ISに比べてOOSが何倍悪化しているか |
| is_statistically_significant | True | False | p値 < 0.05 で有意かどうか |

## 5.2 Monte Carloシミュレーションの解釈

取引の順番をランダムに入れ替えて1,000回シミュレーションし、「運が良かっただけではないか」を検証します。

```bash
python -c "
from trader.evaluation.monte_carlo import monte_carlo_simulation

result = monte_carlo_simulation(
    trade_returns=[0.02, -0.01, 0.03, ...],
    num_simulations=1000,
    initial_capital=10000.0,
)
print(f'損失確率: {result.probability_of_loss:.1f}%')
print(f'破産確率: {result.probability_of_ruin:.1f}%')
print(f'5%ile: {result.percentile_5:.2f}%')
print(f'95%ile: {result.percentile_95:.2f}%')
"
```

**解釈**: 5パーセンタイル（最悪ケースの5%）でもプラスであれば信頼性が高い戦略です。

## 5.3 CPCV（過適合検出）の使い方

CPCV（Combinatorial Purged Cross-Validation）は金融時系列専用の交差検証です。通常のクロスバリデーションと異なり、「時系列リーケージ（未来データの漏洩）」と「過去の影響が続くエンバーゴ期間」を適切に処理します。

C(6,2)=15通りのパスで全組み合わせを検証し、PSR（確率的シャープレシオ）を計算します。

```bash
# CPCV検証の実行
cd /c/_dev/repos/ai-agents
pytest trader/tests/test_cpcv.py -v
```

## 5.4 Deflated Sharpe Ratio（DSR）/ PSR

**Probabilistic Sharpe Ratio（PSR）** は「このシャープレシオが偶然ではなく真の能力によるものである確率」を示します。

| PSR値 | 解釈 |
|------|------|
| PSR = 1.0 | ほぼ確実に有効（MACD+RSIが達成） |
| PSR > 0.95 | 高い信頼性 |
| PSR 0.7〜0.95 | 中程度の信頼性（さらなる検証が必要） |
| PSR < 0.5 | 信頼性が低い（過学習の可能性） |

**Deflated Sharpe Ratio（DSR）** は複数の戦略を試した場合の多重検定補正済みシャープレシオです。5つの戦略を試して1つが良い成績を出した場合、それが偶然の可能性があります。DSRはこのバイアスを補正します。

## 5.5 「この戦略は本当に儲かるのか？」の判断基準

以下の5つの条件をすべてクリアした戦略のみを実運用に使用してください:

1. ✅ PSR > 0.95（統計的有意性）
2. ✅ OOS一致率 > 60%（汎化性能）
3. ✅ 劣化率 < 2.0（過学習でない）
4. ✅ モンテカルロ5%ilでプラス（最悪ケースも許容範囲）
5. ✅ 最大ドローダウン < 30%（リスク許容範囲内）

現在のシステムで条件をクリアしているのは **MACD+RSI（PSR=1.0）** のみです。

---

# 第6章: リスク管理

## 6.1 VaR/CVaRとは？（初心者向け解説）

**VaR（Value at Risk、バリューアットリスク）** = 「95%の確率で、1日の損失はこの金額以内に収まる」という上限値

例: VaR(95%) = 5,000円 → 「100日のうち95日は5,000円以内の損失。残り5日は5,000円を超える可能性がある」

**CVaR（Conditional VaR）** = 「VaRを超えた最悪の場合、平均でどれくらい損をするか」

例: CVaR(95%) = 8,000円 → 「最悪の5日の平均損失は8,000円」

```bash
# リスクスナップショットの取得
curl http://localhost:8501/api/trader/risk/snapshot
```

## 6.2 ボラティリティレジームの意味

| レジーム | ATR比率 | 意味 | 推奨アクション |
|---------|--------|------|--------------|
| LOW | < 0.5 | 値動きが小さい安定期 | 通常通り |
| NORMAL | 0.5〜1.5 | 平均的な値動き | 通常通り |
| HIGH | 1.5〜3.0 | 値動きが大きい | ポジションを縮小 |
| EXTREME | > 3.0 | 異常な値動き（暴落等） | キルスイッチ検討 |

## 6.3 リスクスコアの読み方

複合リスクスコア（0〜100）は以下の要素を合成して計算されます:

```
リスクスコア =
  VaR成分         × 40%
  集中度成分       × 20%  （1銘柄に偏りすぎていないか）
  相関成分         × 20%  （資産間の相関が高すぎないか）
  ボラティリティ成分 × 20%

判断基準:
  0〜30:  低リスク（問題なし）
  30〜60: 中リスク（注意が必要）
  60〜80: 高リスク（ポジション縮小を検討）
  80〜100: 危険（即座の対応が必要）
```

## 6.4 キルスイッチの使い方

緊急停止は3つの方法で実行できます:

```bash
# 方法1: ファイル作成（最も確実）
touch /c/_dev/repos/ai-agents/KILL_SWITCH

# 方法2: API経由
curl -X POST http://localhost:8501/api/trader/kill-switch

# 方法3: SHANONに話しかける
「緊急停止して」「取引を止めて」
```

キルスイッチの解除:

```bash
# 方法1: ファイル削除
rm /c/_dev/repos/ai-agents/KILL_SWITCH

# 方法2: API経由
curl -X DELETE http://localhost:8501/api/trader/kill-switch
```

## 6.5 日次損失上限の設定

`.env` の `MAX_DAILY_LOSS_JPY` で設定します。デフォルトは1,000円（USDT換算で約6.7ドル）。

```env
MAX_DAILY_LOSS_JPY=1000.0   # 1日の最大許容損失（円）
```

この上限を超えると `risk_guard.py` が自動的に取引を停止します。翌日（UTC 00:00）にリセットされます。

## 6.6 「どこまで損していいか」の考え方

初心者向けの安全な設定例:

| リスク許容度 | MAX_DAILY_LOSS_JPY | 推奨CAPITAL_AMOUNT |
|-----------|-------------------|-------------------|
| 保守的 | 資産の0.5% | 50,000円 → 250円 |
| 標準 | 資産の1% | 50,000円 → 500円 |
| 積極的 | 資産の2% | 50,000円 → 1,000円 |

**鉄則**: 「失ってもよい金額」だけをトレードに投入してください。家賃・食費・緊急資金は絶対に使わないこと。

---

# 第7章: 高度な活用テクニック

## 7.1 戦略カスタマイズ

### パラメータチューニングの方法

```python
from trader.paper_engine_v2 import run_backtest
from trader.data_loader import load_ohlcv_csv

ohlcv = load_ohlcv_csv('C:/ai-data/trader/data/BTCUSDT_1d.csv')

# MACDのパラメータを変えて比較
for fast, slow, signal in [(8,21,5), (12,26,9), (5,35,5)]:
    result = run_backtest(
        ohlcv=ohlcv,
        strategy_name='macd_rsi',
        params={'macd_fast': fast, 'macd_slow': slow, 'macd_signal': signal},
        initial_cash=10000.0,
        fee_rate=0.001,
        symbol='BTC/USDT',
    )
    print(f'({fast},{slow},{signal}): Sharpe={result.sharpe_ratio:.3f}, '
          f'Return={result.total_return_pct:.1f}%')
```

### 新しい戦略を追加する手順

1. `trader/strategies/my_strategy.py` を作成し、`calculate_signal` メソッドを実装
2. `trader/strategies/__init__.py` の `STRATEGY_REGISTRY` に登録:

```python
from .my_strategy import MyStrategy
STRATEGY_REGISTRY["my_strategy"] = MyStrategy
```

3. テストを `trader/tests/test_my_strategy.py` に作成して動作確認

### バックテストの実行方法

```bash
# 全戦略の一括バックテスト
cd /c/_dev/repos/ai-agents
python -m trader.main_backtest

# 複数銘柄のバックテスト
python -m trader.run_backtest_multi_assets
```

## 7.2 GPU活用

### LightGBMのGPU訓練

```bash
# GPU版LightGBMのインストール
pip install lightgbm --install-option=--gpu

# GPU使用確認
python -c "import lightgbm as lgb; print(lgb.__version__)"
```

### LSTM/PPOの再訓練

```bash
# LSTMモデルの再訓練（新しいデータで更新）
cd /c/_dev/repos/ai-agents
python -c "
from trader.models.lstm_predictor import LSTMPredictor
# 詳細はmodels/lstm_predictor.py を参照
"

# PPO強化学習エージェントの再訓練
python trader/rl/train_agent.py
```

### 4時間足でのモデル精度向上

4時間足データは日足より多くのパターンを含み、LSTMの精度向上に効果的です:

```bash
# 4時間足データの取得・更新
python -m trader.run_update_data --timeframe 4h

# 現在のデータ確認
ls -la /c/ai-data/trader/data/*4h*
# → BTCUSDT_4h.csv (18,798行) 等
```

## 7.3 GNN資産分析

GNN（Graph Neural Network）を使った資産間の関係性分析が利用できます。

### 相関グラフの読み方

```python
from trader.portfolio.correlation import compute_rolling_correlation

# BTC/ETHの相関分析
corr_matrix = compute_rolling_correlation(['BTC/USDT', 'ETH/USDT'], window=30)
print(f'BTC-ETH相関: {corr_matrix["BTC/USDT"]["ETH/USDT"]:.3f}')
# → 0.93（高い相関 = 危機モード発動中）
```

実データ分析: BTC/ETH相関0.93で**危機モード発動中**。相関が高い場合は両者を同時に保有するとリスク分散効果が薄れます。

### Lead-Lag関係の活用

「BTCが動いた後にETHが追随する」というような時間的な先行・遅延関係を検出できます。この関係を活用することで、先行銘柄のシグナルを後続銘柄のトレードに活用できます。

### ポートフォリオ最適化との連携

```python
from trader.portfolio.optimizer import optimize_portfolio

# 最大シャープ比ポートフォリオ（Mean-Variance Optimization）
weights = optimize_portfolio(
    symbols=['BTC/USDT', 'ETH/USDT'],
    method='max_sharpe',
)

# Black-Littermanモデル（+40% BTCビュー）
# → Sharpe ratio 0.61を達成（実データ検証済み）
weights_bl = optimize_portfolio(
    symbols=['BTC/USDT', 'ETH/USDT'],
    method='black_litterman',
    views={'BTC/USDT': 0.40},
)
```

## 7.4 SHANON連携

AI Multi-Trader は SHANON AIパーソナルアシスタントと連携しています。

### 起動方法

```bash
# ステップ1: Trader APIサーバーを起動
cd /c/_dev/repos/ai-agents
uvicorn trader.api.server:app --host 127.0.0.1 --port 8501

# ステップ2: SHANONバックエンドを起動（別ターミナル）
cd /c/_dev/repos/SHANON/Core/backend
python server.py
```

### 自然言語での問い合わせ例

| 発話例 | 実行される操作 |
|-------|-------------|
| 「トレード結果は？」 | ポートフォリオ状態の取得 |
| 「今日の損益を教えて」 | 日次PnLの確認 |
| 「バックテスト結果は？」 | 直近バックテスト成績の確認 |
| 「取引を止めて」 | キルスイッチの有効化 |
| 「取引を再開して」 | キルスイッチの解除 |
| 「取引モードをペーパーにして」 | モードをpaperに変更 |
| 「リスクスコアは？」 | 現在のリスク評価を確認 |

### 取引承認フロー（ヒューマン・イン・ザ・ループ）

ライブモードでは、取引前に人間の承認を求めることができます:

```bash
# 保留中シグナルの確認
ls /c/ai-data/trader/reports/pending_signals/

# APIで承認
curl -X POST http://localhost:8501/api/trader/approve \
  -H "Content-Type: application/json" \
  -d '{"signal_id": "signal_20260319_001", "approved": true, "reason": "承認"}'
```

## 7.5 API活用

### 全エンドポイント一覧と使用例

**ヘルスチェック**
```bash
GET  /api/trader/health
curl http://localhost:8501/api/trader/health
```

**ステータス・ポジション**
```bash
GET  /api/trader/status          # ポートフォリオ全体状況
GET  /api/trader/positions       # 保有ポジション一覧
GET  /api/trader/go-nogo         # 取引可否チェック
```

**取引履歴・パフォーマンス**
```bash
GET  /api/trader/results/trades       # 取引履歴
GET  /api/trader/results/performance  # パフォーマンス指標
GET  /api/trader/results/signals      # シグナル一覧
GET  /api/trader/results/daily-report # 日次レポート（初心者向け解説付き）
```

**コントロール**
```bash
POST   /api/trader/approve       # シグナルの承認/拒否
POST   /api/trader/mode          # 取引モード変更 (paper/testnet/pause)
GET    /api/trader/mode          # 現在のモード確認
POST   /api/trader/kill-switch   # 緊急停止
DELETE /api/trader/kill-switch   # 緊急停止解除
```

**マーケットデータ**
```bash
GET  /api/trader/market/ticker/{symbol}  # 最新価格
GET  /api/trader/market/ohlcv/{symbol}   # OHLCVデータ
```

**リスク管理**
```bash
GET  /api/trader/risk/snapshot      # 現在のリスクスナップショット
GET  /api/trader/risk/history       # リスク履歴（days パラメータ対応）
GET  /api/trader/risk/should-reduce # リスク削減推奨チェック
```

### カスタムダッシュボード作成の例（JavaScript）

```javascript
// ポートフォリオ状況を5秒おきに更新
setInterval(async () => {
  const res = await fetch('http://localhost:8501/api/trader/status');
  const data = await res.json();
  document.getElementById('equity').textContent =
    `総資産: ${data.total_equity.toFixed(2)} USDT`;
  document.getElementById('daily-pnl').textContent =
    `本日損益: ${data.daily_pnl_pct.toFixed(2)}%`;
}, 5000);
```

## 7.6 自動化

### Task Schedulerでの定期実行

データ自動更新はすでにTask Schedulerに登録済みです。手動で追加する場合:

1. Windowsキー → 「タスクスケジューラ」を開く
2. 「タスクの作成」→ トリガー: 毎日00:30
3. 操作: `python /c/_dev/repos/ai-agents/trader/scripts/auto_update_data.py`

### Gmail日次レポートのカスタマイズ

`trader/send_daily_report_gmail.py` を編集して送信内容をカスタマイズできます。送信先メールアドレスや送信時刻、レポートの内容（初心者向け解説の有無等）を変更できます。

### データ自動更新の仕組み

```bash
# 手動でデータ更新
cd /c/_dev/repos/ai-agents
python -m trader.run_update_data

# 自動更新スクリプト
python trader/scripts/auto_update_data.py
```

更新されるデータ:
- `BTCUSDT_1d.csv`: Binance BTC日足
- `ETHUSDT_1d.csv`: Binance ETH日足
- `BTCUSDT_4h.csv`: Binance BTC4時間足（18,798行）
- `ETHUSDT_4h.csv`: Binance ETH4時間足

---

# 第8章: ペーパートレードの始め方

## 8.1 Alpacaペーパートレード（$100,000仮想資金）

Alpacaのペーパートレードは完全無料で、仮想資金$100,000（約1,500万円）が最初から付与されています。

```bash
# .envに設定
ALPACA_API_KEY=your_alpaca_paper_key
ALPACA_API_SECRET=your_alpaca_paper_secret
ALPACA_BASE_URL=https://paper-api.alpaca.markets
TRADER_MODE=paper

# ペーパートレードエンジンを起動
cd /c/_dev/repos/ai-agents
python -m trader.run_paper_trade
```

## 8.2 Binanceテストネット

Binance公式のテストネットでは、仮想のBTC/USDTで取引できます。

```bash
# テストネット用APIキーを testnet.binance.vision で取得
TRADER_MODE=testnet
BINANCE_TESTNET_API_KEY=your_testnet_key
BINANCE_TESTNET_API_SECRET=your_testnet_secret

# テストネットで1注文の疎通確認
cd /c/_dev/repos/ai-agents
python -m trader.testnet_one_order
```

## 8.3 ペーパートレードのシミュレーション（過去データ）

リアルタイムではなく、過去データを使った高速シミュレーションも可能です:

```bash
# BTC/USDTのペーパーシミュレーション
python -m trader.run_paper_sim --symbols BTC/USDT

# 複数銘柄
python -m trader.run_paper_sim --symbols BTC/USDT ETH/USDT

# 資金量を指定
python -m trader.run_paper_sim --symbols BTC/USDT --capital 50000
```

## 8.4 結果の確認方法

```bash
# APIで確認
curl http://localhost:8501/api/trader/results/performance

# ファイルで確認
ls /c/ai-data/trader/reports/
# live_orders_history.csv          注文履歴
# live_balance_snapshots_history.csv 資産推移
# go_nogo_latest.txt               Go/No-Goチェック結果
```

## 8.5 実運用への移行判断基準

以下の条件をすべて満たしてから実運用を検討してください:

1. ✅ ペーパートレードで**3ヶ月以上**の黒字継続
2. ✅ 最大ドローダウンが自分の許容範囲内（推奨: 20%以下）
3. ✅ CPCV/Walk-Forward分析でOOS一致率60%以上
4. ✅ キルスイッチとリスクガードの動作確認済み
5. ✅ 「失ってもよい金額」のみを用意している

⚠️ **テストネット → ライブへの移行時は必ず少額（最低ポジション）から開始してください。**

---

# 第9章: トラブルシューティング

## よくあるエラーと解決法

### エラー: `ModuleNotFoundError: No module named 'trader'`

```bash
# 原因: ai-agentsルートから実行していない
# 解決: -m フラグを使い、ルートから実行
cd /c/_dev/repos/ai-agents
python -m trader.xxx  # ← -m フラグ必須
```

### エラー: `lightgbm がインストールされていません`

```
lightgbm がインストールされていません。モメンタムフォールバックを使用します。
```

GPU非搭載環境では正常動作です。GPU版をインストールするには:

```bash
pip install lightgbm --install-option=--gpu
```

### エラー: データファイルが見つからない

```
FileNotFoundError: C:\ai-data\trader\data\BTCUSDT_1d.csv
```

```bash
# データ更新を実行
cd /c/_dev/repos/ai-agents
python trader/scripts/auto_update_data.py
```

### エラー: Binance APIキーエラー

```
binance {"code":-1102, "msg":"Mandatory parameter 'symbol' was not sent"}
```

`.env` の `BINANCE_API_KEY` と `BINANCE_API_SECRET` を確認してください。テストネットのキーを本番APIで使おうとしている場合も同様のエラーが出ます。

### エラー: KILL_SWITCHが解除できない

```bash
# ファイルを直接削除
rm "/c/_dev/repos/ai-agents/KILL_SWITCH"

# Windowsエクスプローラから: C:\_dev\repos\ai-agents\KILL_SWITCH を削除
```

### エラー: GPUが認識されない

```bash
# CUDA確認
python -c "import torch; print(torch.cuda.is_available())"

# CUDAバージョン確認
nvcc --version

# PyTorch再インストール（CUDA 12.6対応版）
pip install torch --index-url https://download.pytorch.org/whl/cu126
```

### エラー: ダッシュボードが表示されない

```bash
# APIサーバーが起動しているか確認
curl http://localhost:8501/api/trader/health
# → {"status": "ok"} が返れば正常

# ポート確認
netstat -an | grep 8501

# ファイアウォール確認（Windows）
# コントロールパネル → Windowsファイアウォール → 8501ポートを許可
```

### エラー: SHANONから「スキルが見つかりません」

```bash
# skill_trader.pyの存在確認
ls /c/_dev/repos/SHANON/Core/backend/skills/skill_trader.py

# Trader APIの起動確認
curl http://localhost:8501/api/trader/health
```

### エラー: テストが失敗する

```bash
# 依存パッケージを再インストール
pip install -r requirements.txt

# 詳細なエラーで単一テスト確認
cd /c/_dev/repos/ai-agents
pytest trader/tests/test_strategies.py -v --tb=short
```

### APIキーの再発行手順

- **Binance**: アカウント → APIマネジメント → 古いキーを削除 → 新規作成
- **J-Quants**: ダッシュボードでリフレッシュトークンを再生成
- **Alpaca**: Paper Trading APIページでキーを再生成

---

# 第10章: 用語集

投資初心者向けの金融・プログラミング用語辞典。「一言で言うと」と「詳しく言うと」の2段構成で解説します。

---

**ADX（Average Directional Index、平均方向性指数）**
- 一言で言うと: 「今の相場のトレンドがどれくらい強いか」を0〜100で表す指標
- 詳しく言うと: 25以下はレンジ相場（方向感なし）、40以上は強いトレンド相場。上昇か下降かは関係なく「動きの強さだけ」を測定する

**ATR（Average True Range、平均真の値幅）**
- 一言で言うと: 「1日でどのくらい価格が動くか」の平均値
- 詳しく言うと: 当日の高値と安値の差、前日終値との差を考慮した真の値幅の平均。ストップロスの設定や戦略パラメータの基準として使用される

**バックテスト（Backtest）**
- 一言で言うと: 過去データで戦略をシミュレーションして有効性を確認すること
- 詳しく言うと: 未来のことは分からないので、過去に通用したかどうかを検証する。ただし過去に通用した＝未来に通用するわけではないため、Walk-Forward分析やCPCVで汎化性能を別途確認する必要がある

**ボリンジャーバンド（Bollinger Bands, BB）**
- 一言で言うと: 「価格の正常な変動範囲」を示す上下のバンド
- 詳しく言うと: 移動平均線の上下に標準偏差の2倍のバンドを引いたもの。統計的に約95%の価格がバンド内に収まる。バンドの外に出た価格は「異常に安い」または「異常に高い」と判断できる

**CPCV（Combinatorial Purged Cross-Validation）**
- 一言で言うと: 金融時系列データ専用の高精度な過学習検出手法
- 詳しく言うと: 通常のクロスバリデーションは時系列データに使うと「未来のデータで学習してしまう」リーケージが発生する。CPCVはデータの重複を排除（Purge）し、エンバーゴ期間を設けて正確な汎化性能を測定する

**CVaR（Conditional Value at Risk）**
- 一言で言うと: VaRを超えた最悪の場合の平均損失額
- 詳しく言うと: VaR（95%）が5,000円なら「残り5%の最悪ケースで平均いくら損するか」がCVaR。VaRより保守的なリスク指標でテールリスクを表現する

**ドローダウン（Drawdown）**
- 一言で言うと: 資産が最高値から現在値までどれだけ下落したかの割合
- 詳しく言うと: 例えば10万円が8万円まで下がれば20%ドローダウン。最大ドローダウン（Maximum Drawdown）は、資産推移の中で最も大きな谷の深さを示す

**DSR（Deflated Sharpe Ratio）**
- 一言で言うと: 多数の戦略を試した後の「補正済みシャープレシオ」
- 詳しく言うと: 100の戦略を試して1つが高いシャープレシオを出しても、それは偶然かもしれない（多重検定問題）。DSRはこのバイアスを補正して真の実力を測定する

**EMA（Exponential Moving Average、指数移動平均）**
- 一言で言うと: 最近の価格を重視した移動平均
- 詳しく言うと: 単純移動平均（SMA）は全期間の価格を均等に扱うが、EMAは最新の価格に高い重みを置く。MACD等で使用され、相場の変化により素早く反応する

**アンサンブル（Ensemble）**
- 一言で言うと: 複数のモデルの予測を合算して精度を高める手法
- 詳しく言うと: 機械学習の世界では「モデルの多様性が予測精度を高める」ことが知られている。取引でも複数の戦略の多数決を取ることで、1つの戦略が間違えた時のリスクを下げられる

**Fear & Greed Index（恐怖と欲望指数）**
- 一言で言うと: 「市場参加者が今どれだけ怖がっているか、強欲になっているか」を0〜100で表す指数
- 詳しく言うと: 0に近いほど「極度の恐怖（売りが加速）」、100に近いほど「極度の欲望（買いが加速）」。逆張り指標として「極度の恐怖」は買い場、「極度の欲望」は売り場と見ることもある

**GNN（Graph Neural Network、グラフニューラルネットワーク）**
- 一言で言うと: 資産間の「関係性のグラフ」を学習する深層学習モデル
- 詳しく言うと: BTCとETHのような相関資産の関係性を「グラフ構造」として表現し、Lead-Lag関係（先行・遅行）などのパターンを学習する

**HMM（Hidden Markov Model、隠れマルコフモデル）**
- 一言で言うと: 「表面的なデータから隠れた状態を推定する統計モデル」
- 詳しく言うと: 価格変動パターンから「bull（上昇相場）」「bear（下降相場）」「sideways（横ばい）」という隠れた市場状態を推定する。AI Multi-TraderのRegime Detectorに使用されている

**ヒューマン・イン・ザ・ループ（Human-in-the-loop）**
- 一言で言うと: 自動システムの判断に人間の確認ステップを入れる設計
- 詳しく言うと: AIが完全自動で取引するのではなく、重要な取引前に人間が承認・拒否できる仕組み。予期しない取引を防ぐ安全装置として機能する

**IS/OOS（In-Sample / Out-of-Sample）**
- 一言で言うと: 「学習用データ」と「テスト用データ」の区別
- 詳しく言うと: 学習期間（IS）で最適化したパラメータが、独立した検証期間（OOS）でも機能するかが重要。ISが良くてOOSが悪い場合は過学習の可能性が高い

**キルスイッチ（Kill Switch）**
- 一言で言うと: 取引を即座に強制停止するための緊急ボタン
- 詳しく言うと: ファイルの作成、API呼び出し、音声コマンドで起動できる。有効化すると新規注文が出せなくなる。緊急時の安全装置として設計されている

**LSTM（Long Short-Term Memory）**
- 一言で言うと: 時系列データを記憶しながら学習する深層学習の一種
- 詳しく言うと: 通常のニューラルネットワークは「今のデータ」しか見ないが、LSTMは「過去のパターン」を記憶しながら学習できる。株価のような時系列データに適している

**MACD（Moving Average Convergence Divergence）**
- 一言で言うと: 短期と長期の移動平均の「差」でトレンド転換を検出する指標
- 詳しく言うと: 短期EMA（12日）と長期EMA（26日）の差がMACDライン。さらにMACDの9日EMAがシグナルライン。MACDがシグナルを上抜けると「買いシグナル」とされる

**MOOMOO（富途証券）**
- 一言で言うと: 香港発のオンライン証券会社（米国株・日本株対応）
- 詳しく言うと: 低コストで米国株・日本株が取引できる証券会社。AI Multi-TraderのbrokerとしてSIMULATE（模擬取引）モードとREAL（本番）モードをサポート

**モメンタム（Momentum）**
- 一言で言うと: 価格の動きの勢い・方向性
- 詳しく言うと: 「上がり続けている銘柄はさらに上がりやすい」という考え方に基づく。過去N日間のリターン（(現在価格-N日前価格)/N日前価格）で計算する

**Monte Carlo Simulation（モンテカルロシミュレーション）**
- 一言で言うと: 取引の順番をランダムに並べ替えて成績のばらつきを確認する手法
- 詳しく言うと: 1,000回ランダムに並べ替えてシミュレーションすることで、「この成績は運が良かっただけか、それとも戦略に実力があるのか」を統計的に判定できる

**PPO（Proximal Policy Optimization）**
- 一言で言うと: ロボット・ゲームAIで実績のある強化学習アルゴリズム
- 詳しく言うと: 方針（Policy）を少しずつ改善していく強化学習の手法。OpenAIが提案。安定した学習が可能で、取引エージェントの訓練に広く使われる

**PSR（Probabilistic Sharpe Ratio、確率的シャープレシオ）**
- 一言で言うと: 「このシャープレシオは偶然ではなく本物の実力である確率」
- 詳しく言うと: PSR=1.0は「ほぼ確実に実力がある」。PSR=0.5は「コインフリップと同じ確率」。MACD+RSI（PSR=1.0）とMA Cross（PSR=0.32）の差は明確

**RSI（Relative Strength Index、相対力指数）**
- 一言で言うと: 「直近N日間で上昇した幅が全体の動きの何%か」を示す0〜100の指標
- 詳しく言うと: 70以上は「買われすぎ（売り場候補）」、30以下は「売られすぎ（買い場候補）」とされる。実際のシグナルは他の指標と組み合わせて判断する

**シャープレシオ（Sharpe Ratio）**
- 一言で言うと: 「リスク1単位あたりどれだけ利益を稼いだか」を示す効率性の指標
- 詳しく言うと: (年率リターン - リスクフリーレート) ÷ 年率標準偏差。1.0以上が良いとされ、2.0以上は優秀。ただし分布の正規性を仮定するため、テールリスクを過小評価する場合がある

**SMA（Simple Moving Average、単純移動平均）**
- 一言で言うと: 過去N日間の終値の単純平均
- 詳しく言うと: SMA(20)なら直近20日間の終値の平均。価格のノイズを除いてトレンドを見えやすくする。短期SMAが長期SMAを上抜けると「ゴールデンクロス（買いサイン）」とされる

**ソルティノレシオ（Sortino Ratio）**
- 一言で言うと: 下落リスクのみを考慮したシャープレシオの改良版
- 詳しく言うと: シャープレシオは上昇も下落も「リスク」とみなすが、ソルティノは下落（損失）のみをリスクとして計算。1.5以上が良いとされる

**スリッページ（Slippage）**
- 一言で言うと: 注文を出した価格と実際に約定した価格の差
- 詳しく言うと: 流動性が低い銘柄や大きな注文では「注文時の価格で約定できない」ことがある。バックテストでは実際のスリッページを考慮して `slippage_bps` パラメータで設定する

**stable-baselines3（SB3）**
- 一言で言うと: 強化学習アルゴリズムのPythonライブラリ
- 詳しく言うと: PPO・SAC・A2C等の強化学習アルゴリズムを使いやすい形で実装したオープンソースライブラリ。AI Multi-TraderのRL戦略（rl_ppo）で使用されている

**テストネット（Testnet）**
- 一言で言うと: 実際のお金を使わずに取引所の機能をテストできる仮想環境
- 詳しく言うと: Binance・Alpaca等の取引所が提供するサンドボックス環境。本物のAPIとほぼ同じ動作をするが、お金は動かない。ライブ取引前の最終確認に使用する

**VaR（Value at Risk、バリューアットリスク）**
- 一言で言うと: 「95%の確率で、1日の損失はこの金額以内」という損失の上限目安
- 詳しく言うと: VaR(95%) = 5,000円なら「100日のうち95日は5,000円以内の損失」。残り5日（5%の確率）はVaRを超える可能性がある。欠点は最悪の5%のシナリオを教えてくれない点（CVaRで補完）

**Walk-Forward分析（ウォークフォワード分析）**
- 一言で言うと: 「過去2年で最適化し、次の6ヶ月でテスト」を時系列に沿って繰り返す検証手法
- 詳しく言うと: 学習期間（IS）と検証期間（OOS）を順番に進めていき、OOSでの実際のパフォーマンスを確認する。これによって「バックテストの良い成績が未来でも続くか」を統計的に確認できる

**ボラティリティ（Volatility、変動性）**
- 一言で言うと: 「価格がどれだけ大きく動くか」の尺度
- 詳しく言うと: 標準偏差で計算する場合が多い。ボラティリティが高い = 価格変動が激しい = リスクが高い。BTCはゴールドの5〜10倍のボラティリティを持つ

**YFinance（Yahoo Finance API）**
- 一言で言うと: Yahoo Financeのデータを無料で取得できるPythonライブラリ
- 詳しく言うと: 世界中の株式・ETF・為替のOHLCVデータを無料で取得できる。AI Multi-Traderの米国株・日本株データの取得に使用している

---

# 付録

## 付録A: .env設定リファレンス

| 変数名 | デフォルト値 | 説明 |
|-------|------------|------|
| `BINANCE_API_KEY` | 空 | Binance APIキー |
| `BINANCE_API_SECRET` | 空 | Binance APIシークレット |
| `BINANCE_TESTNET_API_KEY` | 空 | テストネットAPIキー |
| `BINANCE_TESTNET_API_SECRET` | 空 | テストネットAPIシークレット |
| `JQUANTS_MAIL` | 空 | J-Quantsメールアドレス |
| `JQUANTS_PASSWORD` | 空 | J-Quantsパスワード |
| `JQUANTS_REFRESH_TOKEN` | 空 | J-Quantsリフレッシュトークン（自動取得） |
| `EDINET_API_KEY` | 空 | EDINET APIキー |
| `KABU_API_KEY` | 空 | kabuStation APIキー |
| `KABU_API_PASSWORD` | 空 | kabuStation パスワード |
| `ALPACA_API_KEY` | 空 | Alpaca APIキー |
| `ALPACA_API_SECRET` | 空 | Alpaca APIシークレット |
| `ALPACA_BASE_URL` | `https://paper-api.alpaca.markets` | AlpacaエンドポイントURL |
| `MOOMOO_HOST` | `127.0.0.1` | moomooクライアントホスト |
| `MOOMOO_PORT` | `11111` | moomooクライアントポート |
| `MOOMOO_TRADING_ENV` | `SIMULATE` | SIMULATE or REAL |
| `NEWSAPI_KEY` | 空 | NewsAPI APIキー |
| `TRADER_MODE` | `paper` | paper / testnet / live |
| `TRADER_SYMBOLS` | `BTC/USDT` | 取引銘柄（カンマ区切り） |
| `CAPITAL_AMOUNT` | `10000.0` | 初期資金額 |
| `CAPITAL_CCY` | `JPY` | 資金通貨（JPY or USDT） |
| `JPY_PER_USDT` | `150.0` | 円/USDTレート |
| `MAX_DAILY_LOSS_JPY` | `1000.0` | 日次最大損失（円） |
| `MAX_POSITION_NOTIONAL_QUOTE` | `100.0` | 最大ポジションサイズ（USDT） |
| `MAX_POSITION_NOTIONAL_JPY` | `15000.0` | 最大ポジションサイズ（円） |
| `MAX_SPREAD_BPS` | `30.0` | 最大スプレッド（bps） |
| `TRADER_LIVE_CONFIRM` | 空 | ライブ取引確認文字列（必須） |
| `DRY_RUN` | `false` | true=注文を実際には出さない |

## 付録B: API全エンドポイント一覧

ベースURL: `http://localhost:8501`

| メソッド | エンドポイント | タグ | 説明 |
|--------|-------------|------|------|
| GET | `/api/trader/health` | - | ヘルスチェック |
| GET | `/api/trader/status` | status | ポートフォリオ全体状況 |
| GET | `/api/trader/go-nogo` | status | 取引可否チェック |
| GET | `/api/trader/positions` | status | 保有ポジション一覧 |
| GET | `/api/trader/results/trades` | results | 取引履歴 |
| GET | `/api/trader/results/performance` | results | パフォーマンス指標 |
| GET | `/api/trader/results/signals` | results | シグナル一覧 |
| GET | `/api/trader/results/daily-report` | results | 日次レポート |
| POST | `/api/trader/approve` | control | シグナル承認/拒否 |
| POST | `/api/trader/mode` | control | 取引モード変更 |
| GET | `/api/trader/mode` | control | 現在のモード確認 |
| POST | `/api/trader/kill-switch` | control | 緊急停止 |
| DELETE | `/api/trader/kill-switch` | control | 緊急停止解除 |
| GET | `/api/trader/market/ticker/{symbol}` | market | 最新価格取得 |
| GET | `/api/trader/market/ohlcv/{symbol}` | market | OHLCVデータ取得 |
| GET | `/api/trader/risk/snapshot` | risk | リスクスナップショット |
| GET | `/api/trader/risk/history` | risk | リスク履歴 |
| GET | `/api/trader/risk/should-reduce` | risk | リスク削減推奨チェック |

Swagger UI: http://localhost:8501/docs で全エンドポイントの詳細とテストが可能。

## 付録C: ディレクトリ構成図

```
C:\_dev\repos\ai-agents\
├── .env                          ← APIキー設定（gitで管理しない）
├── KILL_SWITCH                   ← 緊急停止ファイル（存在時に取引停止）
├── requirements.txt              ← Pythonパッケージ一覧
└── trader/                       ← メインパッケージ
    ├── api/                      ← FastAPIエンドポイント
    │   ├── server.py             ← サーバー定義（ポート8501）
    │   ├── routes_status.py      ← ポートフォリオ状況
    │   ├── routes_results.py     ← 取引結果・パフォーマンス
    │   ├── routes_control.py     ← コントロール（承認・モード・KS）
    │   ├── routes_market.py      ← マーケットデータ
    │   ├── routes_dashboard.py   ← ダッシュボード
    │   └── routes_risk.py        ← リスク管理
    ├── strategies/               ← 取引戦略（11戦略）
    │   ├── __init__.py           ← STRATEGY_REGISTRY
    │   ├── ma_cross.py           ← MA クロス
    │   ├── macd_rsi.py           ← MACD+RSI
    │   ├── bb_rsi_adx.py         ← BB+RSI+ADX
    │   ├── dual_momentum.py      ← デュアルモメンタム
    │   ├── atr_breakout.py       ← ATRブレイクアウト
    │   ├── ensemble.py           ← アンサンブル
    │   ├── lightgbm_pred.py      ← LightGBM GPU
    │   ├── regime_detector.py    ← HMMレジーム検出
    │   ├── regime_ensemble.py    ← レジーム対応アンサンブル
    │   ├── rl_strategy.py        ← PPO強化学習
    │   ├── sentiment_filter.py   ← センチメントフィルター
    │   └── lstm_strategy.py      ← LSTM深層学習
    ├── evaluation/               ← 評価システム
    │   ├── cpcv.py               ← CPCV過学習検出
    │   ├── walk_forward.py       ← ウォークフォワード分析
    │   ├── monte_carlo.py        ← モンテカルロシミュレーション
    │   ├── probabilistic_sharpe.py← PSR/DSR計算
    │   └── metrics.py            ← パフォーマンス指標計算
    ├── models/                   ← 機械学習モデル
    │   └── lstm_predictor.py     ← BiLSTM+Attention実装
    ├── rl/                       ← 強化学習
    │   ├── trading_env.py        ← Gymnasium環境
    │   └── train_agent.py        ← PPO/SAC訓練スクリプト
    ├── portfolio/                ← ポートフォリオ最適化
    │   ├── optimizer.py          ← Mean-Variance/BL最適化
    │   └── correlation.py        ← 資産間相関分析
    ├── risk/                     ← リスク管理
    │   └── realtime_monitor.py   ← VaR/CVaR/リスクスコア
    ├── nlp/                      ← NLP・感情分析
    │   ├── sentiment_analyzer.py ← 感情スコア計算
    │   └── news_analyzer.py      ← NewsAPI/RSS統合
    ├── brokers/                  ← ブローカー接続
    ├── data_sources/             ← データソース
    ├── config.py                 ← システム設定
    ├── paper_engine_v2.py        ← バックテストエンジン
    └── tests/                    ← テスト（全カバレッジ66%+）

C:\ai-data\trader\               ← データ・ログ（実行時生成）
├── data/                        ← OHLCVデータ（CSV）
│   ├── BTCUSDT_1d.csv           ← BTC日足
│   ├── ETHUSDT_1d.csv           ← ETH日足
│   ├── BTCUSDT_4h.csv           ← BTC4時間足（18,798行）
│   └── ETHUSDT_4h.csv           ← ETH4時間足
├── logs/                        ← 実行ログ
├── models/                      ← 学習済みモデル
│   ├── ppo_trader.zip           ← PPO強化学習モデル（50k steps）
│   └── lstm_predictor.pkl       ← LSTMモデル
├── reports/                     ← 取引履歴・レポート
│   ├── live_orders_history.csv  ← 注文履歴
│   ├── live_balance_snapshots_history.csv ← 資産推移
│   ├── go_nogo_latest.txt       ← Go/No-Goチェック結果
│   └── pending_signals/         ← 承認待ちシグナル
└── evaluation/                  ← 評価結果
    ├── cpcv_results.json        ← CPCV検証結果
    └── walk_forward_*.json      ← Walk-Forward結果
```

## 付録D: テスト実行方法

```bash
# 全テスト実行（約311テスト、カバレッジ66%）
cd /c/_dev/repos/ai-agents
pytest trader/tests/ -v

# モジュール別テスト
pytest trader/tests/test_strategies.py -v      # 戦略テスト
pytest trader/tests/test_cpcv.py -v            # CPCV（43テスト）
pytest trader/tests/test_regime_detector.py -v # レジーム検出（22テスト）
pytest trader/tests/test_portfolio.py -v       # ポートフォリオ（26テスト）
pytest trader/tests/test_rl.py -v              # 強化学習（52テスト）
pytest trader/tests/test_nlp.py -v             # NLP感情分析（40テスト）

# カバレッジレポート生成
pytest trader/tests/ --cov=trader --cov-report=html
# → htmlcov/index.html を開いてカバレッジ確認

# 高速テスト（マーカー付き）
pytest trader/tests/ -v -m "not slow"
```

## 付録E: コスト早見表

| 項目 | コスト | 備考 |
|-----|-------|------|
| **無料で使えるもの** | | |
| Binance APIキー | 無料 | ペーパーモードなら取引手数料も0 |
| Binanceテストネット | 無料 | 仮想資金で実際のAPIをテスト |
| J-Quants（無料プラン） | 無料 | 日次OHLCV・上場企業一覧 |
| Alpaca ペーパートレード | 無料 | 仮想資金$100,000付与 |
| NewsAPI（無料プラン） | 無料 | 月100リクエスト制限あり |
| EDINET API | 無料 | 日本企業開示情報 |
| **有料オプション** | | |
| J-Quants Standard | ¥5,500/月 | 財務データ追加 |
| J-Quants Premium | ¥16,500/月 | 日中足・リアルタイム対応 |
| kabuStation（口座） | 無料 | 日本株発注には口座開設必要 |
| moomoo（口座） | 無料 | 米国株発注には口座開設必要 |
| NewsAPI Pro | $449/月 | ニュースAPI上限解除 |
| Twitter/X API Basic | $100/月 | リアルタイムツイート感情分析 |
| **インフラ** | | |
| ローカルPC（Windows） | 既存PC | 追加費用なし |
| GPU（RTX 4070 Ti Super） | ～¥100,000 | オプション。なくても動作 |

---

## 第11章: ゲームモード — 楽しく投資を学ぶ

### 11.1 ゲームモードとは

ペーパートレードをRPGのように楽しめる学習システムです。取引するたびにXP（経験値）が貯まり、レベルアップや実績解除で成長を実感できます。

**アクセス方法:** http://localhost:8501/api/trader/game/dashboard

### 11.2 レベルシステム

| レベル | 称号 | 必要XP |
|--------|------|--------|
| Lv.1 | 見習いトレーダー | 0 |
| Lv.3 | 初級トレーダー | 350 |
| Lv.5 | 中級トレーダー | 862 |
| Lv.8 | 上級トレーダー | 2,709 |
| Lv.10 | プロトレーダー | 5,767 |
| Lv.13 | エキスパート | 18,150 |
| Lv.15 | マスタートレーダー | 38,443 |
| Lv.18 | レジェンド | 121,577 |
| Lv.20 | 投資の神様 | 258,563 |

XPは指数関数的に増加（各レベルで前レベルの1.5倍必要）。焦らず着実に取引を重ねましょう。

### 11.3 XPの稼ぎ方

| アクション | 獲得XP | 備考 |
|-----------|--------|------|
| 取引を実行 | 10 XP | BUY/SELLどちらでも |
| 利益を出した取引 | +最大100 XP | 利益額に比例（上限あり） |
| デイリーチャレンジ達成 | 50 XP | 1日3つ自動生成 |
| 実績解除 | 30〜1,000 XP | 実績の難易度による |
| ログインボーナス | 20 XP | 毎日初回アクセス時 |
| 連勝ボーナス | 連勝数×5 XP | 連勝中の各取引に加算 |

### 11.4 実績バッジ（20種類）

**入門実績:**
- 🎯 **初めての一歩** (50 XP) — 最初の取引を実行
- 💰 **初利益** (100 XP) — 初めて利益を出した
- 📚 **授業料** (30 XP) — 初めて損失を経験（学びの機会！）

**連勝実績:**
- 🔥 **3連勝** (150 XP) — 3回連続で利益
- ⚡ **5連勝** (300 XP) — 5回連続で利益
- 🏆 **無敵モード** (1,000 XP) — 10回連続で利益

**取引回数実績:**
- 📊 **10取引達成** (100 XP)
- 🎖️ **ベテラン** (500 XP) — 50回
- 👑 **マスター** (1,000 XP) — 100回

**成長実績:**
- 📈 **1%突破** (100 XP) — ポートフォリオが1%成長
- 🚀 **5%突破** (300 XP)
- 🌟 **二桁成長** (500 XP) — 10%成長
- 🏔️ **最高値更新** (200 XP) — ポートフォリオが過去最高

**スキル実績:**
- 💪 **不屈の精神** (200 XP) — -5%ドローダウンから回復
- 🧠 **万能トレーダー** (300 XP) — 全11戦略を試した
- 📖 **勉強家** (100 XP) — 解説レポートを10回確認
- 🛡️ **リスク管理マスター** (150 XP) — キルスイッチを適切に使用
- 🧐 **感情マスター** (150 XP) — センチメント分析を使って取引

**継続実績:**
- 📅 **週間ログイン** (200 XP) — 7日連続
- 🗓️ **月間ログイン** (500 XP) — 30日連続

### 11.5 デイリーチャレンジ

毎日3つのチャレンジが自動生成されます（日付で固定、毎日変わる）。例：

- 「本日1回以上取引する」
- 「解説レポートを確認する」
- 「ポートフォリオを+0.5%以上にする」
- 「3つの異なる戦略のシグナルを確認する」

全チャレンジを達成すると追加ボーナスXPを獲得。

### 11.6 ゲームダッシュボードの見方

ダッシュボードには以下が表示されます：

1. **プレイヤーカード** — 称号、レベル、XPバー
2. **実績グリッド** — アンロック済み/未アンロックのバッジ
3. **デイリーチャレンジ** — 進捗バー付き
4. **取引統計** — 勝率リング、連勝カウンター
5. **モチベーションメッセージ** — パフォーマンスに応じた励ましの言葉

### 11.7 ゲームモードのAPI

| エンドポイント | 内容 |
|---------------|------|
| `GET /api/trader/game/dashboard` | ゲームUI（HTML） |
| `GET /api/trader/game/status` | プレイヤー状態（JSON） |
| `GET /api/trader/game/achievements` | 実績一覧 |
| `GET /api/trader/game/challenges` | デイリーチャレンジ |
| `GET /api/trader/game/leaderboard` | 個人ベスト記録 |

### 11.8 ゲームモードの活用テクニック

**初心者向け:**
1. まずはデイリーチャレンジを毎日こなす → 自然と投資の習慣がつく
2. 解説レポートを読んでから取引する → 「勉強家」実績を目指す
3. 損失を恐れない → 「授業料」実績は学びの証

**中級者向け:**
1. 全11戦略を試して「万能トレーダー」を目指す
2. リスク管理を意識して「リスク管理マスター」を狙う
3. 連勝ストリークでXPを効率的に稼ぐ

**上級者向け:**
1. 30日連続ログインで「月間ログイン」を達成
2. ポートフォリオ+10%で「二桁成長」
3. Lv.20「投資の神様」を最終目標に

---

## 第12章: システム構成図

最新のシステム構成は以下のMermaid図で確認できます：

`trader/docs/ARCHITECTURE.mmd` → `trader/docs/ARCHITECTURE.png`

**主要コンポーネント:**

```
[データソース] → [データ層] → [11戦略エンジン] → [評価システム]
                                    ↓                    ↓
                              [リスク管理] ←──── [ポートフォリオ最適化]
                                    ↓
                            [自動トレードループ]
                              ↙        ↘
                        [ブローカー]   [ゲームモード]
                              ↓            ↓
                        [FastAPI :8501] ← [SHANON :8000]
                              ↓
                    [ダッシュボード / ゲームUI]
```

**データソース (6種):** Binance, Yahoo Finance, J-Quants, EDINET, NewsAPI, Google Trends
**AI モデル (5種):** LightGBM CUDA, BiLSTM+Attention, PPO Agent, HMM Regime, GNN GAT
**ブローカー (6種):** Paper, Binance, bitFlyer, kabuStation, moomoo, Alpaca
**API (30+エンドポイント):** ステータス, 取引結果, リスク, 市場データ, ゲーム, ダッシュボード

---

*このガイドについて*

本ガイドは AI Multi-Trader v1.0.0 に基づいています。最新情報は `trader/INFO/TODO.md` および `trader/INFO/FEATURES.md` を参照してください。

誤りや不明点は GitHub Issues、または SHANON 経由でご報告ください。

---
*最終更新: 2026-03-19*
