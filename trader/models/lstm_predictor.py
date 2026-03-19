"""LSTM-based price direction predictor using PyTorch.

Architecture: Bidirectional LSTM + Attention + FC layers
Input:  (batch, seq_len=60, features=14)
Output: probability of price increase (binary classification)

GPU: RTX 4070 Ti Super (16GB VRAM)
PyTorch: 2.10.0+cu126 (CUDA 12.6)

特徴量（14次元、LightGBM戦略と統一）:
  0: ret_1d    — 1日リターン
  1: ret_3d    — 3日リターン
  2: ret_5d    — 5日リターン
  3: ret_10d   — 10日リターン
  4: ret_20d   — 20日リターン
  5: ret_60d   — 60日リターン
  6: rsi_norm  — RSI(14) / 100
  7: macd_norm — MACDヒストグラム / 終値
  8: bb_zscore — Bollinger Band Zスコア
  9: atr_norm  — ATR(14) / 終値
 10: vol_ratio — 出来高 / 20日平均出来高
 11: volatility — 20日ローリングボラティリティ
 12: hl_range  — (High-Low) / Close
 13: candle_body — (Close-Open) / Close
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# PyTorch オプショナルインポート（遅延読み込み）
# ---------------------------------------------------------------------------
_torch = None
_nn = None


def _get_torch():
    """PyTorchを遅延ロードする（importコスト節約）。"""
    global _torch, _nn
    if _torch is None:
        import torch
        import torch.nn as nn
        _torch = torch
        _nn = nn
    return _torch, _nn


# ---------------------------------------------------------------------------
# 特徴量定数
# ---------------------------------------------------------------------------
N_FEATURES = 14
SEQ_LEN = 60

FEATURE_NAMES = [
    "ret_1d", "ret_3d", "ret_5d", "ret_10d", "ret_20d", "ret_60d",
    "rsi_norm", "macd_norm", "bb_zscore", "atr_norm",
    "vol_ratio", "volatility", "hl_range", "candle_body",
]

# ---------------------------------------------------------------------------
# データクラス
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class LSTMPrediction:
    """LSTM予測結果（イミュータブル）。"""
    direction: int          # 1=上昇, 0=下落
    probability: float      # 0.0 ~ 1.0（上昇確率）
    confidence: str         # "low" | "medium" | "high"


@dataclass(frozen=True)
class TrainingHistory:
    """トレーニング履歴（イミュータブル）。"""
    train_losses: Tuple[float, ...]
    val_losses: Tuple[float, ...]
    train_accuracies: Tuple[float, ...]
    val_accuracies: Tuple[float, ...]
    best_val_loss: float
    best_epoch: int
    device: str
    n_train_samples: int
    n_val_samples: int


# ---------------------------------------------------------------------------
# モデル定義（BiLSTM + Attention）
# ---------------------------------------------------------------------------

class _BiLSTMAttention:
    """実装は torch import 後に動的に定義される。"""
    pass


def _build_model(
    input_size: int = N_FEATURES,
    hidden_size: int = 128,
    num_layers: int = 2,
    dropout: float = 0.3,
):
    """BiLSTMAttentionモデルを構築する。

    PyTorchの動的importに対応するため関数内でクラス定義する。
    """
    torch, nn = _get_torch()

    class BiLSTMAttention(nn.Module):
        """Bidirectional LSTM with attention mechanism.

        Input:  (batch, seq_len, input_size)
        Output: (batch, 1) — 上昇確率
        """

        def __init__(self) -> None:
            super().__init__()
            self.hidden_size = hidden_size
            self.lstm = nn.LSTM(
                input_size=input_size,
                hidden_size=hidden_size,
                num_layers=num_layers,
                batch_first=True,
                bidirectional=True,
                dropout=dropout if num_layers > 1 else 0.0,
            )
            # Attention: (batch, seq, hidden*2) → (batch, seq, 1)
            self.attention = nn.Sequential(
                nn.Linear(hidden_size * 2, hidden_size),
                nn.Tanh(),
                nn.Linear(hidden_size, 1),
            )
            # Classifier: (batch, hidden*2) → (batch, 1)
            self.classifier = nn.Sequential(
                nn.Linear(hidden_size * 2, 64),
                nn.ReLU(),
                nn.Dropout(dropout),
                nn.Linear(64, 1),
                nn.Sigmoid(),
            )

        def forward(self, x):
            """Forward pass.

            Parameters
            ----------
            x : Tensor shape (batch, seq_len, input_size)

            Returns
            -------
            Tensor shape (batch, 1)
            """
            lstm_out, _ = self.lstm(x)          # (batch, seq, hidden*2)
            attn_logits = self.attention(lstm_out)          # (batch, seq, 1)
            attn_weights = torch.softmax(attn_logits, dim=1)  # (batch, seq, 1)
            context = torch.sum(attn_weights * lstm_out, dim=1)  # (batch, hidden*2)
            return self.classifier(context)     # (batch, 1)

    return BiLSTMAttention()


# ---------------------------------------------------------------------------
# 特徴量エンジニアリング（LightGBM戦略と同一の14特徴量）
# ---------------------------------------------------------------------------

def _safe_divide(a: np.ndarray, b: np.ndarray, fill: float = 0.0) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(b != 0.0, a / b, fill)


def _rolling_mean(arr: np.ndarray, period: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan)
    if n < period:
        return out
    for i in range(period - 1, n):
        window = arr[i - period + 1: i + 1]
        out[i] = np.nan if np.any(np.isnan(window)) else np.mean(window)
    return out


def _rolling_std(arr: np.ndarray, period: int, ddof: int = 1) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan)
    for i in range(period - 1, n):
        window = arr[i - period + 1: i + 1]
        out[i] = np.nan if np.any(np.isnan(window)) else float(np.std(window, ddof=ddof))
    return out


def _rsi_wilder(closes: np.ndarray, period: int) -> np.ndarray:
    n = len(closes)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out
    deltas = np.diff(closes)
    gains = np.maximum(deltas, 0.0)
    losses = np.maximum(-deltas, 0.0)
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))
    out[period] = 100.0 if avg_loss == 0.0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        out[i] = 100.0 if avg_loss == 0.0 else 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    return out


def _ema_series(arr: np.ndarray, period: int) -> np.ndarray:
    n = len(arr)
    out = np.full(n, np.nan)
    if n < period:
        return out
    count, start = 0, -1
    for i in range(n):
        if not np.isnan(arr[i]):
            count += 1
            if count == period:
                start = i
                break
        else:
            count = 0
    if start == -1:
        return out
    out[start] = float(np.mean(arr[start - period + 1: start + 1]))
    k = 2.0 / (period + 1)
    for i in range(start + 1, n):
        out[i] = (arr[i] if not np.isnan(arr[i]) else out[i - 1]) * k + out[i - 1] * (1.0 - k)
    return out


def _atr_wilder(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int) -> np.ndarray:
    n = len(closes)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out
    tr = np.full(n, np.nan)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    atr_val = float(np.nanmean(tr[1: period + 1]))
    out[period] = atr_val
    for i in range(period + 1, n):
        if not np.isnan(tr[i]):
            atr_val = (atr_val * (period - 1) + tr[i]) / period
        out[i] = atr_val
    return out


def build_features(
    closes: np.ndarray,
    volumes: Optional[np.ndarray] = None,
    highs: Optional[np.ndarray] = None,
    lows: Optional[np.ndarray] = None,
    opens: Optional[np.ndarray] = None,
) -> np.ndarray:
    """終値とオプションのOHLVから14次元特徴量行列を構築する。

    Parameters
    ----------
    closes : np.ndarray, shape (n,)
    volumes : np.ndarray, shape (n,), optional
    highs : np.ndarray, shape (n,), optional
    lows : np.ndarray, shape (n,), optional
    opens : np.ndarray, shape (n,), optional

    Returns
    -------
    X : np.ndarray, shape (n, 14)
        先頭の warm-up 期間は NaN。
    """
    n = len(closes)
    if n == 0:
        return np.empty((0, N_FEATURES))

    closes = np.asarray(closes, dtype=float)

    # Optional arrays
    if highs is None:
        highs = closes.copy()
    if lows is None:
        lows = closes.copy()
    if opens is None:
        opens = closes.copy()
    if volumes is None:
        volumes = np.ones(n, dtype=float)

    highs = np.asarray(highs, dtype=float)
    lows = np.asarray(lows, dtype=float)
    opens = np.asarray(opens, dtype=float)
    volumes = np.asarray(volumes, dtype=float)

    # --- リターン特徴量 ---
    log_ret = np.full(n, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        mask = closes[:-1] > 0
        log_ret[1:] = np.where(mask, np.log(closes[1:] / closes[:-1]), np.nan)

    def _period_ret(lb: int) -> np.ndarray:
        ret = np.full(n, np.nan)
        for i in range(lb, n):
            if closes[i - lb] > 0 and not (np.isnan(closes[i]) or np.isnan(closes[i - lb])):
                ret[i] = (closes[i] - closes[i - lb]) / closes[i - lb]
        return ret

    ret_1 = _period_ret(1)
    ret_3 = _period_ret(3)
    ret_5 = _period_ret(5)
    ret_10 = _period_ret(10)
    ret_20 = _period_ret(20)
    ret_60 = _period_ret(60)

    # --- RSI ---
    rsi_norm = _rsi_wilder(closes, 14) / 100.0

    # --- MACD ヒストグラム（価格正規化） ---
    ema12 = _ema_series(closes, 12)
    ema26 = _ema_series(closes, 26)
    macd_line = ema12 - ema26
    signal_line = _ema_series(macd_line, 9)
    macd_hist = macd_line - signal_line
    macd_norm = _safe_divide(macd_hist, closes, fill=0.0)

    # --- ボリンジャーバンド Zスコア ---
    bb_mean = _rolling_mean(closes, 20)
    bb_std = _rolling_std(closes, 20, ddof=1)
    bb_zscore = _safe_divide(closes - bb_mean, bb_std, fill=0.0)

    # --- ATR（価格正規化） ---
    atr = _atr_wilder(highs, lows, closes, 14)
    atr_norm = _safe_divide(atr, closes, fill=0.0)

    # --- 出来高比率 ---
    vol_avg = _rolling_mean(volumes, 20)
    vol_ratio = _safe_divide(volumes, vol_avg, fill=1.0)

    # --- ローリングボラティリティ ---
    volatility = _rolling_std(log_ret, 20, ddof=1)

    # --- 高値安値レンジ ---
    hl_range = _safe_divide(highs - lows, closes, fill=0.0)

    # --- ローソク実体 ---
    candle_body = _safe_divide(closes - opens, closes, fill=0.0)

    X = np.column_stack([
        ret_1, ret_3, ret_5, ret_10, ret_20, ret_60,
        rsi_norm, macd_norm, bb_zscore, atr_norm,
        vol_ratio, volatility, hl_range, candle_body,
    ])
    return X


def normalize_window(window: np.ndarray) -> np.ndarray:
    """ウィンドウ内でZスコア正規化する（特徴量ごと）。

    Parameters
    ----------
    window : np.ndarray, shape (seq_len, n_features)

    Returns
    -------
    normalized : np.ndarray, shape (seq_len, n_features)
        NaNは0で埋めた上で正規化。
    """
    w = np.nan_to_num(window, nan=0.0, posinf=0.0, neginf=0.0)
    mean = np.mean(w, axis=0, keepdims=True)
    std = np.std(w, axis=0, keepdims=True, ddof=1)
    std = np.where(std < 1e-8, 1.0, std)  # ゼロ除算回避
    return (w - mean) / std


def build_sequences(
    features: np.ndarray,
    seq_len: int = SEQ_LEN,
) -> Tuple[np.ndarray, np.ndarray]:
    """特徴量行列からスライディングウィンドウシーケンスを生成する。

    ターゲット: 翌日の1日リターン(feature index=0)の符号（1=上昇, 0=下落）。
    時系列分割のため、ウィンドウは時間順に生成する（データリーク防止）。

    Parameters
    ----------
    features : np.ndarray, shape (n, n_features)
    seq_len : int

    Returns
    -------
    X : np.ndarray, shape (n_valid, seq_len, n_features)
    y : np.ndarray, shape (n_valid,) — float32 {0.0, 1.0}
    """
    n = len(features)
    if n < seq_len + 1:
        return np.empty((0, seq_len, features.shape[1])), np.empty(0)

    X_list, y_list = [], []

    for i in range(seq_len, n - 1):
        window = features[i - seq_len: i]   # (seq_len, n_features)
        next_ret = features[i + 1, 0]       # 翌日 ret_1d (feature index 0)

        if np.any(np.isnan(window)) or np.isnan(next_ret):
            continue

        norm_window = normalize_window(window)
        X_list.append(norm_window)
        y_list.append(1.0 if next_ret > 0.0 else 0.0)

    if not X_list:
        return np.empty((0, seq_len, features.shape[1])), np.empty(0)

    return np.array(X_list, dtype=np.float32), np.array(y_list, dtype=np.float32)


# ---------------------------------------------------------------------------
# メインクラス
# ---------------------------------------------------------------------------

class LSTMPredictor:
    """BiLSTM+Attentionによる価格方向予測モデル。

    Parameters
    ----------
    device : str
        "auto", "cuda", "cpu" のいずれか。"auto"でGPUを自動検出。
    input_size : int
        特徴量次元数（デフォルト14）。
    hidden_size : int
        LSTMの隠れユニット数（デフォルト128）。
    num_layers : int
        LSTM層数（デフォルト2）。
    dropout : float
        ドロップアウト率（デフォルト0.3）。
    seq_len : int
        入力シーケンス長（デフォルト60）。
    """

    def __init__(
        self,
        device: str = "auto",
        input_size: int = N_FEATURES,
        hidden_size: int = 128,
        num_layers: int = 2,
        dropout: float = 0.3,
        seq_len: int = SEQ_LEN,
    ) -> None:
        torch, _ = _get_torch()

        if device == "auto":
            self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        else:
            self.device = torch.device(device)

        self.input_size = input_size
        self.hidden_size = hidden_size
        self.num_layers = num_layers
        self.dropout = dropout
        self.seq_len = seq_len
        self.model: Optional[Any] = None  # nn.Module

        logger.info("LSTMPredictor initialized on device: %s", self.device)

    def build_features(
        self,
        closes: np.ndarray,
        volumes: Optional[np.ndarray] = None,
        highs: Optional[np.ndarray] = None,
        lows: Optional[np.ndarray] = None,
        opens: Optional[np.ndarray] = None,
    ) -> np.ndarray:
        """価格データから特徴量行列を構築する。

        LightGBM戦略と同一の14特徴量を使用する。
        """
        return build_features(closes, volumes, highs, lows, opens)

    def train(
        self,
        features: np.ndarray,
        targets: Optional[np.ndarray] = None,
        epochs: int = 50,
        batch_size: int = 64,
        lr: float = 1e-3,
        val_split: float = 0.2,
        patience: int = 10,
    ) -> TrainingHistory:
        """モデルをトレーニングする。

        Parameters
        ----------
        features : np.ndarray, shape (n, n_features)
            build_features()の出力。
        targets : np.ndarray, optional
            ラベル配列。Noneの場合はfeaturesからbuild_sequences()で自動生成。
        epochs : int
        batch_size : int
        lr : float
            学習率。
        val_split : float
            検証データの割合（時系列分割 — ランダムではない）。
        patience : int
            EarlyStoppingの許容エポック数。

        Returns
        -------
        TrainingHistory
        """
        torch, nn = _get_torch()

        # シーケンス生成
        if targets is None:
            X, y = build_sequences(features, self.seq_len)
        else:
            # 外部からX, yを直接渡す場合（テスト用）
            X = features.astype(np.float32)
            y = targets.astype(np.float32)

        if len(X) == 0:
            raise ValueError(
                f"有効なシーケンスがありません。データが少なすぎます（最低 {self.seq_len + 2} 行必要）。"
            )

        # 時系列順に分割（データリーク防止）
        n_val = max(1, int(len(X) * val_split))
        n_train = len(X) - n_val
        X_train, y_train = X[:n_train], y[:n_train]
        X_val, y_val = X[n_train:], y[n_train:]

        # モデル構築
        self.model = _build_model(
            input_size=self.input_size,
            hidden_size=self.hidden_size,
            num_layers=self.num_layers,
            dropout=self.dropout,
        ).to(self.device)

        optimizer = torch.optim.Adam(self.model.parameters(), lr=lr)
        criterion = nn.BCELoss()

        # DataLoader
        X_train_t = torch.tensor(X_train, dtype=torch.float32)
        y_train_t = torch.tensor(y_train, dtype=torch.float32).unsqueeze(1)
        X_val_t = torch.tensor(X_val, dtype=torch.float32).to(self.device)
        y_val_t = torch.tensor(y_val, dtype=torch.float32).unsqueeze(1).to(self.device)

        dataset = torch.utils.data.TensorDataset(X_train_t, y_train_t)
        loader = torch.utils.data.DataLoader(
            dataset, batch_size=batch_size, shuffle=False  # 時系列なのでシャッフル禁止
        )

        train_losses, val_losses = [], []
        train_accuracies, val_accuracies = [], []
        best_val_loss = float("inf")
        best_epoch = 0
        best_state = None
        patience_counter = 0

        for epoch in range(epochs):
            # Training
            self.model.train()
            epoch_loss, epoch_correct, epoch_total = 0.0, 0, 0
            for xb, yb in loader:
                xb = xb.to(self.device)
                yb = yb.to(self.device)
                optimizer.zero_grad()
                preds = self.model(xb)
                loss = criterion(preds, yb)
                loss.backward()
                # Gradient clipping（勾配爆発防止）
                torch.nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=1.0)
                optimizer.step()
                epoch_loss += loss.item() * len(xb)
                epoch_correct += ((preds > 0.5).float() == yb).sum().item()
                epoch_total += len(xb)

            train_loss = epoch_loss / max(epoch_total, 1)
            train_acc = epoch_correct / max(epoch_total, 1)

            # Validation
            self.model.eval()
            with torch.no_grad():
                val_preds = self.model(X_val_t)
                val_loss = criterion(val_preds, y_val_t).item()
                val_acc = ((val_preds > 0.5).float() == y_val_t).float().mean().item()

            train_losses.append(train_loss)
            val_losses.append(val_loss)
            train_accuracies.append(train_acc)
            val_accuracies.append(val_acc)

            logger.debug(
                "Epoch %d/%d — train_loss=%.4f train_acc=%.4f val_loss=%.4f val_acc=%.4f",
                epoch + 1, epochs, train_loss, train_acc, val_loss, val_acc,
            )

            # EarlyStopping & ベストモデル保存
            if val_loss < best_val_loss:
                best_val_loss = val_loss
                best_epoch = epoch
                patience_counter = 0
                best_state = {k: v.cpu().clone() for k, v in self.model.state_dict().items()}
            else:
                patience_counter += 1
                if patience_counter >= patience:
                    logger.info("EarlyStopping at epoch %d", epoch + 1)
                    break

        # ベストモデルを復元
        if best_state is not None:
            self.model.load_state_dict(
                {k: v.to(self.device) for k, v in best_state.items()}
            )

        return TrainingHistory(
            train_losses=tuple(train_losses),
            val_losses=tuple(val_losses),
            train_accuracies=tuple(train_accuracies),
            val_accuracies=tuple(val_accuracies),
            best_val_loss=best_val_loss,
            best_epoch=best_epoch,
            device=str(self.device),
            n_train_samples=len(X_train),
            n_val_samples=len(X_val),
        )

    def predict(self, features: np.ndarray) -> LSTMPrediction:
        """最新データポイントの方向を予測する。

        Parameters
        ----------
        features : np.ndarray
            shape (n, n_features) または (seq_len, n_features)。
            n >= seq_len が必要。

        Returns
        -------
        LSTMPrediction
        """
        if self.model is None:
            raise RuntimeError("モデルが未トレーニングです。train()を先に実行してください。")

        torch, _ = _get_torch()

        # 最後のseq_lenウィンドウを取得
        if features.ndim == 2 and len(features) >= self.seq_len:
            window = features[-self.seq_len:]
        elif features.ndim == 2 and len(features) < self.seq_len:
            # パディング（先頭に0を追加）
            pad = np.zeros((self.seq_len - len(features), features.shape[1]), dtype=np.float32)
            window = np.vstack([pad, features])
        else:
            raise ValueError(
                f"featuresのshapeが不正です: {features.shape}。(n, n_features)を期待します。"
            )

        window = np.nan_to_num(window, nan=0.0, posinf=0.0, neginf=0.0)
        norm_window = normalize_window(window)
        x = torch.tensor(norm_window[np.newaxis], dtype=torch.float32).to(self.device)

        self.model.eval()
        with torch.no_grad():
            prob = float(self.model(x).squeeze().item())

        direction = 1 if prob > 0.5 else 0
        confidence = _prob_to_confidence(prob)

        return LSTMPrediction(
            direction=direction,
            probability=round(prob, 4),
            confidence=confidence,
        )

    def save(self, path: Path) -> None:
        """モデル重みをファイルに保存する。

        Parameters
        ----------
        path : Path
            保存先ファイルパス（.pt）。
        """
        if self.model is None:
            raise RuntimeError("モデルが未トレーニングです。")

        torch, _ = _get_torch()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        torch.save({
            "state_dict": self.model.state_dict(),
            "config": {
                "input_size": self.input_size,
                "hidden_size": self.hidden_size,
                "num_layers": self.num_layers,
                "dropout": self.dropout,
                "seq_len": self.seq_len,
            },
        }, path)
        logger.info("モデルを保存しました: %s", path)

    def load(self, path: Path) -> None:
        """モデル重みをファイルから読み込む。

        Parameters
        ----------
        path : Path
            読み込むファイルパス（.pt）。
        """
        torch, _ = _get_torch()
        path = Path(path)

        checkpoint = torch.load(path, map_location=self.device)
        config = checkpoint.get("config", {})

        # configからハイパーパラメータを復元
        self.input_size = config.get("input_size", self.input_size)
        self.hidden_size = config.get("hidden_size", self.hidden_size)
        self.num_layers = config.get("num_layers", self.num_layers)
        self.dropout = config.get("dropout", self.dropout)
        self.seq_len = config.get("seq_len", self.seq_len)

        self.model = _build_model(
            input_size=self.input_size,
            hidden_size=self.hidden_size,
            num_layers=self.num_layers,
            dropout=self.dropout,
        ).to(self.device)
        self.model.load_state_dict(checkpoint["state_dict"])
        self.model.eval()
        logger.info("モデルを読み込みました: %s (device=%s)", path, self.device)


# ---------------------------------------------------------------------------
# 内部ユーティリティ
# ---------------------------------------------------------------------------

def _prob_to_confidence(prob: float) -> str:
    """予測確率を信頼度ラベルに変換する。"""
    dist_from_center = abs(prob - 0.5)
    if dist_from_center < 0.1:
        return "low"
    elif dist_from_center < 0.2:
        return "medium"
    else:
        return "high"
