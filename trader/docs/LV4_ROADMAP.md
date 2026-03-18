# Lv4（機関投資家グレード）への道筋

> 最終更新: 2026-03-18

---

## 現在のレベル: Lv2

| レベル | 説明 | 状態 | 月間追加コスト |
|--------|------|------|--------------|
| Lv1 | 単一戦略 + 手動バックテスト | 完了 | ¥0 |
| **Lv2** | **7戦略 + リスク管理 + 自動評価** | **← 現在地** | **¥0** |
| Lv3 | Walk-Forward検証 + 実運用で安定利益 | 次の目標（1〜3ヶ月） | ¥0〜¥1,100 |
| Lv3.5 | 深層学習 + NLP + 強化学習 | 中期目標（3〜6ヶ月） | ¥1,100 |
| Lv4 | 機関投資家グレード | 長期目標（12〜18ヶ月） | ¥16,500〜 |

### 現在（Lv2）の実装済み機能
- 7つのアルゴリズム戦略（トレンド・平均回帰・モメンタム・ボリンジャー・RSI・MACD・ボラティリティブレイクアウト）
- バックテストエンジン（backtesting.py）
- ポートフォリオリスク管理（最大ドローダウン・シャープレシオ）
- 自動評価・戦略比較レポート
- マルチエージェント並列実行

---

## Phase 1: Lv2 → Lv3（1〜3ヶ月）追加費用 ¥0

### 1. CPCV（Combinatorial Purged Cross-Validation）★★★★★

**目的**: 金融時系列専用の交差検証で過適合を排除する

**なぜ重要か**:
- 通常のk-fold CVは時系列の「未来漏洩」問題がある
- ランダムにデータを分割すると、未来のデータで過去を学習してしまう
- CPCVは重複する時系列を「パージ」し、本物のαだけを検出できる

**ライブラリ**: `pip install mlfinlab`

```python
from mlfinlab.cross_validation import CombinatorialPurgedKFold
import numpy as np
import pandas as pd

# CPCV設定
cv = CombinatorialPurgedKFold(
    n_splits=6,          # 6分割
    n_test_splits=2,     # テスト分割数
    pct_embargo=0.01     # 1%のエンバーゴ（漏洩防止バッファ）
)

# 使用例
X = features_df.values  # 特徴量
y = returns.values       # 目的変数（リターン）

for train_idx, test_idx in cv.split(X, y, pred_times=pred_times, eval_times=eval_times):
    X_train, X_test = X[train_idx], X[test_idx]
    y_train, y_test = y[train_idx], y[test_idx]
    # モデル訓練・評価
    model.fit(X_train, y_train)
    score = model.score(X_test, y_test)
```

**期待効果**:
- 偽のαを80%以上排除
- 実際の市場で機能する戦略だけが生き残る
- Sharpe比の過大評価を防ぐ

---

### 2. レジーム検出（HMM: Hidden Markov Model）★★★★★

**目的**: 市場の「状態」を自動的に識別し、最適な戦略を選択する

**市場レジームの例**:
| レジーム | 特徴 | 最適戦略 |
|---------|------|---------|
| Bull（上昇相場） | VIX低下、トレンド明確 | モメンタム、トレンドフォロー |
| Bear（下降相場） | VIX上昇、急落 | ショートセル、ヘッジ |
| Sideways（横ばい）| 低ボラティリティ | 平均回帰、グリッドトレード |
| Volatile（高波乱）| VIX急上昇 | オプションボラティリティ |

**ライブラリ**: `pip install hmmlearn`

```python
from hmmlearn.hmm import GaussianHMM
import numpy as np

class MarketRegimeDetector:
    def __init__(self, n_regimes: int = 3):
        self.model = GaussianHMM(
            n_components=n_regimes,
            covariance_type="full",
            n_iter=1000,
            random_state=42
        )
        self.n_regimes = n_regimes
        self.regime_labels = {}

    def fit(self, returns: np.ndarray, volumes: np.ndarray):
        """リターンとボリュームでモデルを訓練"""
        # 特徴量: [リターン, ボラティリティ(20日), ボリューム比]
        features = np.column_stack([
            returns,
            pd.Series(returns).rolling(20).std().fillna(0).values,
            volumes / volumes.mean()
        ])
        self.model.fit(features)
        self._label_regimes()
        return self

    def _label_regimes(self):
        """レジームを平均リターンでラベリング"""
        means = self.model.means_[:, 0]  # リターンの平均
        sorted_idx = np.argsort(means)
        self.regime_labels = {
            sorted_idx[0]: "bear",
            sorted_idx[1]: "sideways",
            sorted_idx[2]: "bull"
        }

    def predict(self, features: np.ndarray) -> str:
        """現在の市場レジームを予測"""
        state = self.model.predict(features)[-1]
        return self.regime_labels.get(state, "unknown")

# 使用例
detector = MarketRegimeDetector(n_regimes=3)
detector.fit(daily_returns, daily_volumes)
current_regime = detector.predict(recent_features)
print(f"現在のレジーム: {current_regime}")

# 戦略の切り替え
if current_regime == "bull":
    active_strategy = momentum_strategy
elif current_regime == "bear":
    active_strategy = mean_reversion_strategy
else:
    active_strategy = grid_strategy
```

**期待効果**:
- レジームに合わない戦略を自動的に停止
- Sharpeレシオ 30〜50% 向上（実績ベース）
- 大きなドローダウンの事前回避

---

### 3. ポートフォリオ最適化（PyPortfolioOpt）★★★★☆

**目的**: 個別銘柄の独立判断から、相関を考慮した統合的な資産配分へ

**ライブラリ**: `pip install PyPortfolioOpt`

```python
from pypfopt import EfficientFrontier, risk_models, expected_returns
from pypfopt.discrete_allocation import DiscreteAllocation, get_latest_prices
import pandas as pd

class PortfolioOptimizer:
    def __init__(self, prices_df: pd.DataFrame):
        """
        prices_df: 各列が銘柄、各行が日付の価格DataFrame
        """
        self.prices = prices_df

    def optimize_max_sharpe(self, risk_free_rate: float = 0.001) -> dict:
        """シャープレシオ最大化"""
        mu = expected_returns.mean_historical_return(self.prices)
        S = risk_models.CovarianceShrinkage(self.prices).ledoit_wolf()
        ef = EfficientFrontier(mu, S)
        ef.add_constraint(lambda w: w >= 0.02)   # 最小2%
        ef.add_constraint(lambda w: w <= 0.30)   # 最大30%（集中リスク回避）
        weights = ef.max_sharpe(risk_free_rate=risk_free_rate)
        cleaned = ef.clean_weights()
        performance = ef.portfolio_performance(verbose=True)
        return {"weights": cleaned, "performance": performance}

    def optimize_min_volatility(self) -> dict:
        """ボラティリティ最小化（守りの配分）"""
        mu = expected_returns.mean_historical_return(self.prices)
        S = risk_models.CovarianceShrinkage(self.prices).ledoit_wolf()
        ef = EfficientFrontier(mu, S)
        weights = ef.min_volatility()
        return {"weights": ef.clean_weights()}

    def get_discrete_allocation(self, weights: dict, total_portfolio_value: float) -> dict:
        """浮動小数点のウェイトを実際の株数に変換"""
        latest_prices = get_latest_prices(self.prices)
        da = DiscreteAllocation(weights, latest_prices, total_portfolio_value=total_portfolio_value)
        allocation, leftover = da.greedy_portfolio()
        return {"allocation": allocation, "leftover_cash": leftover}

# 使用例
optimizer = PortfolioOptimizer(prices_df)
result = optimizer.optimize_max_sharpe()
print(f"最適ウェイト: {result['weights']}")
allocation = optimizer.get_discrete_allocation(result["weights"], total_portfolio_value=1_000_000)
```

**期待効果**:
- 相関の高い銘柄への集中投資を防ぐ
- 同じリターンでリスク（ドローダウン）を20〜40%削減
- 分散投資の数学的な最適化

---

### 4. Walk-Forward最適化

**目的**: バックテスト期間を「訓練期間」と「検証期間」に分けて、実際の運用をシミュレーション

```
訓練(6ヶ月) → 検証(1ヶ月) → 訓練(7ヶ月) → 検証(1ヶ月) → ...
```

```python
def walk_forward_analysis(
    strategy_class,
    price_data: pd.DataFrame,
    train_months: int = 6,
    test_months: int = 1,
    optimize_metric: str = "sharpe"
) -> pd.DataFrame:
    """
    Walk-Forward分析の実装
    各テスト期間で最適化されたパラメータを使用
    """
    results = []
    total_months = len(price_data) // 21  # 21営業日/月

    for i in range(0, total_months - train_months - test_months):
        train_start = i * 21
        train_end = (i + train_months) * 21
        test_start = train_end
        test_end = (i + train_months + test_months) * 21

        train_data = price_data.iloc[train_start:train_end]
        test_data = price_data.iloc[test_start:test_end]

        # 訓練データで最適パラメータを探索
        best_params = grid_search_optimize(strategy_class, train_data, optimize_metric)

        # テストデータで検証
        strategy = strategy_class(**best_params)
        test_result = strategy.backtest(test_data)
        results.append({
            "period": i,
            "params": best_params,
            "sharpe": test_result.sharpe_ratio,
            "returns": test_result.total_return
        })

    return pd.DataFrame(results)
```

---

## Phase 2: Lv3 → Lv3.5（3〜6ヶ月）追加費用 ¥0

### 4. 深層学習: Temporal Fusion Transformer（TFT）★★★★☆

**目的**: 多変量時系列の長期依存関係を学習し、従来のLSTMを超える予測精度

**ライブラリ**: `pip install pytorch-forecasting pytorch-lightning`

```python
from pytorch_forecasting import TemporalFusionTransformer, TimeSeriesDataSet
from pytorch_forecasting.metrics import QuantileLoss
import pytorch_lightning as pl

# データセット準備
dataset = TimeSeriesDataSet(
    data=df,
    time_idx="time_idx",
    target="return",
    group_ids=["ticker"],
    min_encoder_length=60,    # 60日の過去データ
    max_encoder_length=120,
    min_prediction_length=5,  # 5日先を予測
    max_prediction_length=5,
    static_categoricals=["sector"],
    time_varying_known_reals=["day_of_week", "month"],
    time_varying_unknown_reals=["close", "volume", "rsi", "macd"],
)

# RTX 4070 Ti SuperでのGPU訓練
trainer = pl.Trainer(
    accelerator="gpu",
    devices=1,
    max_epochs=50,
    gradient_clip_val=0.1,
)

model = TemporalFusionTransformer.from_dataset(
    dataset,
    learning_rate=0.03,
    hidden_size=64,
    attention_head_size=4,
    dropout=0.1,
    loss=QuantileLoss(),
)

trainer.fit(model, train_loader, val_loader)
```

**RTX 4070 Ti Super での訓練時間目安**:
| データ規模 | エポック | 推定時間 |
|----------|---------|---------|
| 50銘柄 × 5年 | 50エポック | 約30分 |
| 100銘柄 × 5年 | 50エポック | 約1時間 |
| 全東証 × 5年 | 50エポック | 約8時間 |

---

### 5. NLP: EDINET決算短信の感情分析★★★★☆

**目的**: 決算発表テキストから経営者の楽観/悲観度を数値化し、株価予測に活用

**使用するモデル**: ローカルLLM（Ollama + Qwen2.5:72b）= 完全無料

```python
import requests
import json
from edinet_api import EDINETClient

def analyze_earnings_sentiment(doc_text: str) -> dict:
    """ローカルLLMで決算短信の感情分析"""
    prompt = f"""以下の決算短信テキストを分析してください。

テキスト:
{doc_text[:3000]}

以下のJSON形式で回答:
{{
  "overall_sentiment": -1.0〜1.0 (悲観的〜楽観的),
  "revenue_outlook": -1.0〜1.0,
  "profit_outlook": -1.0〜1.0,
  "risk_level": 0〜1.0,
  "key_points": ["ポイント1", "ポイント2", "ポイント3"],
  "surprise_factor": -1.0〜1.0 (予想を大きく下回る〜大きく上回る)
}}"""

    response = requests.post(
        "http://localhost:11434/api/generate",
        json={"model": "qwen2.5:72b", "prompt": prompt, "stream": False}
    )
    return json.loads(response.json()["response"])

class EDINETNLPAnalyzer:
    def __init__(self):
        self.client = EDINETClient()

    def process_latest_earnings(self, ticker: str) -> dict:
        """最新の決算短信を取得して分析"""
        # EDINET から決算短信取得
        docs = self.client.get_latest_documents(ticker, doc_type="決算短信")
        if not docs:
            return None

        doc_text = self.client.download_text(docs[0]["docID"])
        sentiment = analyze_earnings_sentiment(doc_text)
        return {
            "ticker": ticker,
            "filing_date": docs[0]["submitDateTime"],
            "sentiment": sentiment,
            "trade_signal": "BUY" if sentiment["surprise_factor"] > 0.5 else
                           "SELL" if sentiment["surprise_factor"] < -0.5 else "HOLD"
        }
```

---

### 6. 強化学習: PPO によるポートフォリオ配分最適化 ★★★☆☆

**目的**: 市場環境と戦略シグナルを「状態」として、最適な資産配分を動的に学習

**ライブラリ**: `pip install finrl stable-baselines3`

```python
from finrl.agents.stablebaselines3.models import DRLAgent
from finrl.meta.env_portfolio_allocation.env_portfolio import StockPortfolioEnv
import stable_baselines3

# 環境設定
env_config = {
    "stock_dim": 30,          # 30銘柄
    "hmax": 100,              # 最大保有株数
    "initial_amount": 1_000_000,
    "transaction_cost_pct": 0.001,  # 取引コスト 0.1%
    "reward_scaling": 1e-4,
    "state_space": 30 * 5 + 4,    # 価格+テクニカル+ポートフォリオ状態
    "action_space": 30,
    "tech_indicator_list": ["macd", "rsi_30", "cci_30", "dx_30"],
}

env = StockPortfolioEnv(df=train_df, **env_config)

# PPO エージェント
agent = DRLAgent(env=env)
model_ppo = agent.get_model(
    "ppo",
    model_kwargs={
        "n_steps": 2048,
        "ent_coef": 0.01,
        "learning_rate": 0.00025,
        "batch_size": 128,
        "n_epochs": 4,
    }
)

# GPU で訓練（RTX 4070 Ti Superで数時間）
trained_model = agent.train_model(
    model=model_ppo,
    tb_log_name="ppo_portfolio",
    total_timesteps=200_000
)
```

---

## Phase 3: Lv3.5 → Lv4（6〜12ヶ月）

### 7. J-Quants Premium 移行（¥16,500/月）

| 追加取得データ | 活用方法 |
|-------------|---------|
| ティックデータ | 高頻度戦略、マーケットインパクト分析 |
| 空売り残高 | ショートスクイーズ検出 |
| 信用残高 | 需給分析 |
| 立会外取引 | 大口注文の事前検出 |

---

### 8. グラフニューラルネットワーク（GNN）セクター分析 ★★★☆☆

**目的**: 銘柄間の相関・依存関係をグラフ構造で学習し、セクター伝播効果を予測

```python
import torch
import torch_geometric
from torch_geometric.nn import GATConv  # Graph Attention Network

class StockGNN(torch.nn.Module):
    def __init__(self, in_features: int, hidden_dim: int, out_features: int):
        super().__init__()
        self.conv1 = GATConv(in_features, hidden_dim, heads=4)
        self.conv2 = GATConv(hidden_dim * 4, out_features, heads=1)

    def forward(self, x, edge_index, edge_weight=None):
        # x: 銘柄特徴量（価格、ファンダメンタル）
        # edge_index: 銘柄間の接続（相関が高い銘柄をエッジで接続）
        x = self.conv1(x, edge_index, edge_weight)
        x = torch.relu(x)
        return self.conv2(x, edge_index)

# 相関グラフの構築
def build_correlation_graph(returns_df: pd.DataFrame, threshold: float = 0.6):
    """相関係数が閾値以上の銘柄ペアをエッジとして接続"""
    corr_matrix = returns_df.corr().abs()
    edges = []
    for i in range(len(corr_matrix)):
        for j in range(i+1, len(corr_matrix)):
            if corr_matrix.iloc[i, j] > threshold:
                edges.append([i, j])
                edges.append([j, i])
    return torch.tensor(edges, dtype=torch.long).t()
```

---

### 9. リアルタイムリスク管理システム

**目的**: ポジション全体のリスクをリアルタイムで計算し、閾値超過時に自動ヘッジ

```python
class RealtimeRiskManager:
    RISK_LIMITS = {
        "max_portfolio_var_1day": 0.02,    # 1日VaR 2%
        "max_single_position": 0.10,       # 1銘柄最大10%
        "max_sector_concentration": 0.25,  # 1セクター最大25%
        "max_drawdown_trigger": 0.08,      # 8%ドローダウンで強制縮小
        "max_leverage": 2.0,               # 最大レバレッジ2倍
    }

    def check_all_limits(self, portfolio: Portfolio) -> list[RiskViolation]:
        violations = []
        violations += self._check_var_limit(portfolio)
        violations += self._check_concentration(portfolio)
        violations += self._check_drawdown(portfolio)
        violations += self._check_leverage(portfolio)
        return violations

    def auto_hedge(self, violations: list[RiskViolation]):
        """リスク制限違反時の自動対処"""
        for v in violations:
            if v.severity == "CRITICAL":
                self._emergency_reduce_positions(v)
            elif v.severity == "WARNING":
                self._gradual_reduce_positions(v)
```

---

### 10. 代替データ（オルタナティブデータ）部分的導入

| データ種別 | 取得方法 | コスト | 活用場面 |
|----------|---------|------|---------|
| Google Trends | pytrends（無料）| ¥0 | 小売銘柄の需要先行指標 |
| SNS感情（X/Twitter）| X API Basic | $100/月 | 個人投資家センチメント |
| 衛星画像 | Planet Labs | $500〜/月 | 駐車場稼働率（小売） |
| 船舶追跡 | MarineTraffic | $150〜/月 | 物流・コンテナ船銘柄 |
| 求人情報 | Indeed API（無料）| ¥0 | 採用動向から業績予測 |

```python
# Google Trendsの無料活用例
from pytrends.request import TrendReq
import pandas as pd

def get_brand_interest(keyword: str, ticker: str) -> pd.Series:
    """ブランド検索量と株価の先行関係を分析"""
    pytrends = TrendReq(hl="ja-JP", tz=540)
    pytrends.build_payload([keyword], cat=0, timeframe="today 5-y", geo="JP")
    interest = pytrends.interest_over_time()
    return interest[keyword]
```

---

## 費用対効果ランキング

| 順位 | 改善項目 | 費用 | Sharpe改善 | 実装難易度 | 優先度 |
|------|---------|------|-----------|----------|-------|
| ★★★★★ | CPCV（過適合排除） | ¥0 | 過大評価防止 | 中 | **最優先** |
| ★★★★★ | レジーム検出（HMM） | ¥0 | +30〜50% | 中 | **最優先** |
| ★★★★☆ | ポートフォリオ最適化 | ¥0 | +20〜40% | 低 | 高 |
| ★★★★☆ | Walk-Forward最適化 | ¥0 | 過大評価防止 | 低 | 高 |
| ★★★★☆ | TFT（深層学習） | ¥0 | +15〜30% | 高 | 中 |
| ★★★★☆ | EDINET NLP分析 | ¥0 | +10〜20% | 中 | 中 |
| ★★★☆☆ | 強化学習（PPO） | ¥0 | 不安定 | 非常に高 | 低 |
| ★★★☆☆ | J-Quants Premium | ¥16,500/月 | +5〜15% | 低 | 元本次第 |
| ★★★☆☆ | GNN セクター分析 | ¥0 | +10〜20% | 非常に高 | 低 |
| ★★☆☆☆ | 衛星/代替データ | ¥500〜/月 | +5〜10% | 中 | 不要（当面）|

---

## RTX 4070 Ti Super でできること/できないこと

### できること ✅
| タスク | 処理時間 | VRAM使用量 |
|------|---------|----------|
| TFT 100銘柄×5年 訓練 | 1〜2時間 | 8〜10GB |
| LSTM 全東証 500銘柄 訓練 | 4〜6時間 | 12〜14GB |
| PPO強化学習 200,000ステップ | 2〜4時間 | 4〜6GB |
| Qwen2.5:72b LLM推論（4bit量子化）| 3〜5秒/回 | 14〜16GB |
| GNN 1000銘柄グラフ訓練 | 30〜60分 | 6〜8GB |
| リアルタイム特徴量計算（全東証）| <100ms | 2GB |

### できないこと / 困難なこと ⚠️
| タスク | 理由 | 代替案 |
|------|------|------|
| GPT-4クラスの独自LLM訓練 | 16GBでは不可（最低80GB×8枚必要）| Claude API利用 |
| ティックデータ全銘柄同時学習 | メモリ不足 | バッチ処理で分割 |
| 1ms以下のHFT（超高頻度）| GPU-CPU転送レイテンシ | FPGAが必要 |
| 1000銘柄×10年のグリッドサーチ | 数週間かかる | Optunaでベイズ最適化 |

### VRAM最適化Tips
```python
# 混合精度訓練（FP16）でVRAM使用量を約半分に
from torch.cuda.amp import autocast, GradScaler

scaler = GradScaler()
with autocast():
    output = model(input)
    loss = criterion(output, target)

scaler.scale(loss).backward()
scaler.step(optimizer)
scaler.update()

# gradient checkpointing でVRAMを節約（訓練速度は20%低下）
model.gradient_checkpointing_enable()
```

---

## Lv4到達の定義と指標

### 定義: 機関投資家グレードとは
1. **Sharpeレシオ ≥ 2.0**（年率リターン/ボラティリティ比）
2. **最大ドローダウン ≤ 10%**（過去全期間）
3. **月間勝率 ≥ 60%**（連続12ヶ月以上）
4. **実運用で12ヶ月以上の利益継続**
5. **市場クラッシュ（2008年、2020年、2022年レベル）を機械的に乗り越えられる**

### チェックポイント
| 指標 | Lv2現在 | Lv3目標 | Lv3.5目標 | Lv4目標 |
|------|--------|--------|---------|--------|
| Sharpe比（バックテスト）| 1.2〜1.8 | 1.8以上 | 2.0以上 | 2.5以上 |
| 最大DD | 15〜25% | 15%以下 | 12%以下 | 10%以下 |
| 月間勝率 | 55% | 58% | 62% | 65% |
| 対応市場数 | 1〜2 | 2〜3 | 3 | 3+代替データ |

---

## 推奨学習リソース

### 書籍
- 「Advances in Financial Machine Learning」Marcos López de Prado（CPCV, Purged CVの原典）
- 「Machine Learning for Asset Managers」Marcos López de Prado
- 「Algorithmic Trading with Python」Chris Conlan

### 論文・実装
- FinRL: https://github.com/AI4Finance-Foundation/FinRL（強化学習）
- mlfinlab: https://github.com/hudson-and-thames/mlfinlab（Lv3の中心ライブラリ）
- PyPortfolioOpt: https://github.com/robertmartin8/PyPortfolioOpt

### コース
- Coursera: Machine Learning for Trading（Georgia Tech）
- Udemy: Algorithmic Trading A-Z（Python, ML, QT）

---

*本文書は2026年3月時点の計画に基づきます。市場環境や新技術により計画は変更される場合があります。*
