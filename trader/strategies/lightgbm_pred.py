"""LightGBM direction prediction strategy with GPU acceleration.

Uses RTX 4070 Ti Super for training and inference.
Features: technical indicators as input, direction prediction as output.

フォールバック: lightgbm が未インストールの場合はシンプルなモメンタム戦略を使用。
"""
from __future__ import annotations

import pickle
import logging
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..paper_engine import OHLCV

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# lightgbm オプショナルインポート
# ---------------------------------------------------------------------------

try:
    import lightgbm as lgb  # type: ignore[import]
    _LGB_AVAILABLE = True
except ImportError:  # pragma: no cover
    lgb = None  # type: ignore[assignment]
    _LGB_AVAILABLE = False
    logger.warning(
        "lightgbm がインストールされていません。モメンタムフォールバックを使用します。"
    )


# ---------------------------------------------------------------------------
# 純粋 numpy フィーチャーエンジニアリング
# ---------------------------------------------------------------------------

def _safe_divide(a: np.ndarray, b: np.ndarray, fill: float = 0.0) -> np.ndarray:
    """ゼロ除算を避けた安全な除算。"""
    with np.errstate(divide="ignore", invalid="ignore"):
        result = np.where(b != 0.0, a / b, fill)
    return result


def _rolling_mean(arr: np.ndarray, period: int) -> np.ndarray:
    """ローリング平均。warm-up 期間は NaN。"""
    n = len(arr)
    out = np.full(n, np.nan)
    if n < period:
        return out
    cumsum = np.cumsum(np.where(np.isnan(arr), 0.0, arr))
    out[period - 1:] = (cumsum[period - 1:] - np.concatenate([[0.0], cumsum[:-(period)]]))
    # NaN が含まれる窓は NaN に戻す
    for i in range(period - 1, n):
        window = arr[i - period + 1: i + 1]
        if np.any(np.isnan(window)):
            out[i] = np.nan
        else:
            out[i] = np.nanmean(window)
    return out


def _rolling_std(arr: np.ndarray, period: int, ddof: int = 1) -> np.ndarray:
    """ローリング標準偏差。warm-up 期間は NaN。"""
    n = len(arr)
    out = np.full(n, np.nan)
    for i in range(period - 1, n):
        window = arr[i - period + 1: i + 1]
        if np.any(np.isnan(window)):
            out[i] = np.nan
        else:
            out[i] = np.std(window, ddof=ddof)
    return out


def _rsi_wilder(closes: np.ndarray, period: int) -> np.ndarray:
    """Wilder RSI 系列（0-100）。warm-up 期間は NaN。"""
    n = len(closes)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out

    deltas = np.diff(closes)
    gains = np.maximum(deltas, 0.0)
    losses = np.maximum(-deltas, 0.0)

    # Wilder 平滑化の初期値（単純平均）
    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    if avg_loss == 0.0:
        out[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        out[period] = 100.0 - 100.0 / (1.0 + rs)

    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        if avg_loss == 0.0:
            out[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100.0 - 100.0 / (1.0 + rs)

    return out


def _ema_series(arr: np.ndarray, period: int) -> np.ndarray:
    """EMA 系列。warm-up 期間（および先頭の NaN 部分）は NaN。

    先頭に NaN が含まれる場合（例: MACD ライン）は、最初の有効値から
    period 個が揃った時点で SMA を初期値として計算を開始する。
    """
    n = len(arr)
    out = np.full(n, np.nan)
    if n < period:
        return out

    # 最初の有効（非 NaN）インデックスを探す
    first_valid = -1
    for i in range(n):
        if not np.isnan(arr[i]):
            first_valid = i
            break
    if first_valid == -1:
        return out  # 全て NaN

    # first_valid から period 個の有効値が揃う位置を特定
    valid_start = first_valid + period - 1
    if valid_start >= n:
        return out

    # SMA 初期値: arr[first_valid : valid_start + 1] の平均
    window = arr[first_valid: valid_start + 1]
    if np.any(np.isnan(window)):
        # 窓内にも NaN がある場合はより後ろから探す
        # 連続した period 個の有効値を探す
        count = 0
        end_idx = -1
        for i in range(first_valid, n):
            if not np.isnan(arr[i]):
                count += 1
                if count == period:
                    end_idx = i
                    break
            else:
                count = 0
        if end_idx == -1:
            return out
        valid_start = end_idx
        window = arr[valid_start - period + 1: valid_start + 1]

    sma_init = float(np.mean(window))
    if np.isnan(sma_init):
        return out

    out[valid_start] = sma_init
    k = 2.0 / (period + 1)
    for i in range(valid_start + 1, n):
        if np.isnan(arr[i]):
            out[i] = out[i - 1]  # NaN 入力は前値を保持
        else:
            out[i] = arr[i] * k + out[i - 1] * (1.0 - k)
    return out


def _atr_wilder(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int) -> np.ndarray:
    """Wilder ATR 系列。warm-up 期間は NaN。"""
    n = len(closes)
    out = np.full(n, np.nan)
    if n < period + 1:
        return out

    # True Range
    tr = np.full(n, np.nan)
    tr[0] = highs[0] - lows[0]
    for i in range(1, n):
        hl = highs[i] - lows[i]
        hc = abs(highs[i] - closes[i - 1])
        lc = abs(lows[i] - closes[i - 1])
        tr[i] = max(hl, hc, lc)

    atr_val = np.nanmean(tr[1: period + 1])
    out[period] = atr_val
    for i in range(period + 1, n):
        if not np.isnan(tr[i]):
            atr_val = (atr_val * (period - 1) + tr[i]) / period
            out[i] = atr_val
        else:
            out[i] = atr_val
    return out


def _macd_histogram(closes: np.ndarray, fast: int, slow: int, signal: int) -> np.ndarray:
    """MACD ヒストグラム系列。不十分な期間は NaN。"""
    ema_fast = _ema_series(closes, fast)
    ema_slow = _ema_series(closes, slow)
    macd_line = ema_fast - ema_slow
    signal_line = _ema_series(macd_line, signal)
    histogram = macd_line - signal_line
    return histogram


def build_features(
    ohlcv: Sequence[OHLCV],
    params: Dict[str, Any],
) -> np.ndarray:
    """
    OHLCV から特徴量行列を構築する（純粋 numpy）。

    Returns
    -------
    X : np.ndarray, shape (n_samples, n_features)
        各行が1本のローソク足に対応する特徴量ベクトル。
        NaN を含む行が先頭に集中するため、呼び出し側でフィルタリングすること。
    """
    n = len(ohlcv)
    if n == 0:
        return np.empty((0, 0))

    # OHLCV を numpy 配列に展開
    arr = np.array(ohlcv, dtype=float)
    closes = arr[:, 4]
    highs  = arr[:, 2]
    lows   = arr[:, 3]
    opens  = arr[:, 1]
    volumes = arr[:, 5]

    lookbacks: List[int] = params.get("lookback_periods", [1, 3, 5, 10, 20, 60])
    rsi_period: int = params.get("rsi_period", 14)
    macd_fast: int = params.get("macd_fast", 12)
    macd_slow: int = params.get("macd_slow", 26)
    macd_signal_p: int = params.get("macd_signal", 9)
    bb_period: int = params.get("bb_period", 20)
    atr_period: int = params.get("atr_period", 14)
    vol_period: int = params.get("vol_period", 20)

    # --- ローリングリターン ---
    log_returns = np.full(n, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        mask = closes[:-1] > 0
        log_returns[1:] = np.where(mask, np.log(closes[1:] / closes[:-1]), np.nan)

    return_features: List[np.ndarray] = []
    for lb in lookbacks:
        ret = np.full(n, np.nan)
        for i in range(lb, n):
            if closes[i - lb] > 0 and not np.isnan(closes[i]) and not np.isnan(closes[i - lb]):
                ret[i] = (closes[i] - closes[i - lb]) / closes[i - lb]
        return_features.append(ret)

    # --- RSI ---
    rsi = _rsi_wilder(closes, rsi_period)
    rsi_norm = rsi / 100.0  # 0-1 正規化

    # --- MACD ヒストグラム ---
    macd_hist = _macd_histogram(closes, macd_fast, macd_slow, macd_signal_p)
    # 価格でスケール: close で正規化
    macd_hist_norm = _safe_divide(macd_hist, closes, fill=0.0)

    # --- ボリンジャーバンド Zスコア ---
    bb_mean = _rolling_mean(closes, bb_period)
    bb_std  = _rolling_std(closes, bb_period, ddof=1)
    bb_zscore = _safe_divide(closes - bb_mean, bb_std, fill=0.0)

    # --- 正規化 ATR ---
    atr = _atr_wilder(highs, lows, closes, atr_period)
    atr_norm = _safe_divide(atr, closes, fill=0.0)

    # --- ボリューム比率 (vs 20日平均) ---
    vol_avg = _rolling_mean(volumes, vol_period)
    vol_ratio = _safe_divide(volumes, vol_avg, fill=1.0)

    # --- 20日ローリングボラティリティ（リターンの標準偏差） ---
    volatility = _rolling_std(log_returns, vol_period, ddof=1)

    # --- 高値/安値レンジ（正規化） ---
    hl_range = _safe_divide(highs - lows, closes, fill=0.0)

    # --- 始値 vs 終値（ローソク方向） ---
    candle_body = _safe_divide(closes - opens, closes, fill=0.0)

    # --- 特徴量スタック ---
    feature_list = (
        return_features
        + [rsi_norm, macd_hist_norm, bb_zscore, atr_norm, vol_ratio, volatility,
           hl_range, candle_body]
    )
    X = np.column_stack(feature_list)  # (n, n_features)
    return X


def get_feature_names(params: Dict[str, Any]) -> List[str]:
    """特徴量名のリストを返す（デバッグ・ログ用）。"""
    lookbacks: List[int] = params.get("lookback_periods", [1, 3, 5, 10, 20, 60])
    names = [f"ret_{lb}d" for lb in lookbacks]
    names += ["rsi_norm", "macd_hist_norm", "bb_zscore", "atr_norm",
              "vol_ratio", "volatility", "hl_range", "candle_body"]
    return names


# ---------------------------------------------------------------------------
# フォールバック: シンプルモメンタム戦略
# ---------------------------------------------------------------------------

def _momentum_fallback(
    closes: np.ndarray,
    params: Dict[str, Any],
) -> Tuple[int, str]:
    """
    lightgbm 未使用時のシンプルモメンタムフォールバック。

    短期（5日）と長期（20日）の移動平均のクロスでシグナルを生成。
    """
    if len(closes) < 21:
        return -1, "fallback_insufficient_data"

    short_ma = float(np.nanmean(closes[-5:]))
    long_ma = float(np.nanmean(closes[-20:]))

    threshold = params.get("prediction_threshold", 0.55)
    # threshold を使って感度を調整（0.55 → 1% 以上の差でシグナル）
    margin = (threshold - 0.5) * 2.0  # [0, 1] にマッピング

    ratio = (short_ma - long_ma) / (long_ma + 1e-10)
    if ratio > margin * 0.01:
        return 1, f"momentum_fallback_buy_ratio_{ratio:.4f}"
    elif ratio < -margin * 0.01:
        return 0, f"momentum_fallback_sell_ratio_{ratio:.4f}"
    else:
        return -1, f"momentum_fallback_hold_ratio_{ratio:.4f}"


# ---------------------------------------------------------------------------
# パブリック API
# ---------------------------------------------------------------------------

class LightGBMPredStrategy:
    """
    LightGBM 方向予測戦略。

    特徴量:
    - 各ルックバック期間のリターン (1,3,5,10,20,60 日)
    - RSI (14)
    - MACD ヒストグラム（価格正規化済み）
    - ボリンジャーバンド Zスコア
    - 正規化 ATR
    - ボリューム比率（20日平均比）
    - 20日ローリングボラティリティ
    - 高値安値レンジ
    - ローソク実体方向

    ターゲット: 翌日方向（1=上昇, 0=下落）

    GPU: RTX 4070 Ti Super 使用時は device='gpu' を設定。
    """

    name = "lightgbm_pred"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "lookback_periods": [1, 3, 5, 10, 20, 60],
            "rsi_period": 14,
            "macd_fast": 12,
            "macd_slow": 26,
            "macd_signal": 9,
            "bb_period": 20,
            "bb_std": 2.0,
            "atr_period": 14,
            "vol_period": 20,
            "train_size": 500,        # 最小トレーニングサンプル数
            "retrain_interval": 30,   # 何本ごとに再トレーニングするか
            "prediction_threshold": 0.55,  # BUY の確率閾値
            "use_gpu": True,
            "n_estimators": 200,
            "learning_rate": 0.05,
            "max_depth": 6,
            "num_leaves": 31,
            "min_child_samples": 20,
            "feature_fraction": 0.8,
            "bagging_fraction": 0.8,
            "bagging_freq": 5,
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        params: Optional[Dict[str, Any]] = None,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """
        LightGBM 予測シグナルを計算する。

        Parameters
        ----------
        ohlcv : Sequence[OHLCV]
            OHLCV 時系列データ（古い順）。
        params : dict, optional
            ハイパーパラメータ。None の場合は get_default_params() を使用。
        prev_state : dict, optional
            前回呼び出し時の状態（モデル、カウンター等）。

        Returns
        -------
        (target_position, reason, new_state)
            target_position: 1=ロング, 0=キャッシュ, -1=シグナルなし
        """
        if params is None:
            params = LightGBMPredStrategy.get_default_params()

        # --- 空データチェック ---
        if not ohlcv:
            return -1, "no_data", prev_state or {}

        # --- 状態の復元（イミュータブルに扱う） ---
        state = dict(prev_state) if prev_state else {}
        candle_count: int = int(state.get("candle_count", 0)) + len(ohlcv)
        model_bytes: Optional[bytes] = state.get("model_bytes")
        last_retrain_count: int = int(state.get("last_retrain_count", 0))
        pred_history: List[float] = list(state.get("pred_history", []))

        train_size: int = int(params.get("train_size", 500))
        retrain_interval: int = int(params.get("retrain_interval", 30))
        threshold: float = float(params.get("prediction_threshold", 0.55))

        closes = np.array([float(c[4]) for c in ohlcv])

        # --- LightGBM 未インストール時のフォールバック ---
        if not _LGB_AVAILABLE:
            target, reason = _momentum_fallback(closes, params)
            new_state: Dict[str, Any] = {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": None,
                "pred_history": pred_history,
                "fallback_mode": True,
            }
            return target, reason, new_state

        # --- 特徴量構築 ---
        X_full = build_features(ohlcv, params)
        n = len(X_full)

        if n < 2:
            return -1, "insufficient_data", {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": model_bytes,
                "pred_history": pred_history,
                "fallback_mode": False,
            }

        # 有効行（NaN なし）のマスク
        valid_mask = ~np.any(np.isnan(X_full), axis=1)
        valid_indices = np.where(valid_mask)[0]

        # --- 再トレーニング判定 ---
        should_retrain = (
            model_bytes is None
            or (candle_count - last_retrain_count) >= retrain_interval
        )

        model: Optional["lgb.Booster"] = None
        if model_bytes is not None:
            try:
                model = pickle.loads(model_bytes)
            except Exception as exc:
                logger.warning("モデルのデシリアライズに失敗しました: %s", exc)
                model = None

        if should_retrain and len(valid_indices) >= train_size + 1:
            model, model_bytes = _train_model(X_full, valid_indices, train_size, params)
            last_retrain_count = candle_count
            logger.debug(
                "LightGBM モデルを再トレーニングしました (candle_count=%d)", candle_count
            )

        # --- 予測 ---
        if model is None or not valid_mask[-1]:
            # モデル未訓練またはデータ不足 → フォールバック
            target, reason = _momentum_fallback(closes, params)
            new_state = {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": model_bytes,
                "pred_history": pred_history,
                "fallback_mode": True,
            }
            return target, reason, new_state

        # 最新行で予測
        x_latest = X_full[-1:].copy()
        try:
            prob_up = float(model.predict(x_latest)[0])
        except Exception as exc:
            logger.warning("LightGBM 予測に失敗しました: %s", exc)
            target, reason = _momentum_fallback(closes, params)
            new_state = {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": model_bytes,
                "pred_history": pred_history,
                "fallback_mode": True,
            }
            return target, reason, new_state

        # 予測履歴を保存（最大50件）
        pred_history = (pred_history + [prob_up])[-50:]

        # シグナル変換
        if prob_up > threshold:
            target = 1
            reason = f"lgbm_buy_prob_{prob_up:.4f}"
        elif prob_up < (1.0 - threshold):
            target = 0
            reason = f"lgbm_sell_prob_{prob_up:.4f}"
        else:
            target = -1
            reason = f"lgbm_hold_prob_{prob_up:.4f}"

        new_state = {
            "candle_count": candle_count,
            "last_retrain_count": last_retrain_count,
            "model_bytes": model_bytes,
            "pred_history": pred_history,
            "last_prob_up": prob_up,
            "fallback_mode": False,
        }
        return target, reason, new_state


def _train_model(
    X_full: np.ndarray,
    valid_indices: np.ndarray,
    train_size: int,
    params: Dict[str, Any],
) -> Tuple[Optional["lgb.Booster"], Optional[bytes]]:
    """
    直近 train_size サンプルで LightGBM 分類モデルを訓練する。

    ターゲット: 翌日の終値が今日より高ければ 1、低ければ 0。
    """
    # 特徴量行列（ターゲット生成のため 1 行先まで使う）
    # valid_indices[-train_size - 1:-1] → 特徴量
    # valid_indices[-train_size:] → ターゲット参照（翌日）
    if len(valid_indices) < train_size + 1:
        return None, None

    # 訓練に使う有効インデックス（特徴量 i → ターゲット i+1）
    # 最後の valid_index はターゲットとして使う
    feature_indices = valid_indices[-(train_size + 1):-1]
    target_indices  = valid_indices[-(train_size + 1) + 1:]

    if len(feature_indices) != len(target_indices):
        # 長さ不一致の場合は短い方に合わせる
        min_len = min(len(feature_indices), len(target_indices))
        feature_indices = feature_indices[-min_len:]
        target_indices  = target_indices[-min_len:]

    if len(feature_indices) == 0:
        return None, None

    X_train = X_full[feature_indices]
    # X_full[:, 4] は closes の位置ではなくインデックスを使って終値を取得
    # build_features で使った OHLCV から終値を再取得するのではなく
    # X_full の bb_zscore や return 特徴量の符号から判断する代わりに
    # 翌日上昇フラグ: target_index の終値 vs feature_index の終値
    # X_full 自体には元の close が含まれないため、1日リターン特徴量を利用する
    # feature_list の先頭が ret_1d = (close_i - close_{i-1}) / close_{i-1}
    # → target_indices の ret_1d 特徴量の符号がそのまま翌日方向
    ret_1d_col = 0  # build_features で最初に追加される lookback=1 のリターン
    y_train = (X_full[target_indices, ret_1d_col] > 0.0).astype(np.float32)

    # NaN チェック
    valid_rows = ~(np.any(np.isnan(X_train), axis=1) | np.isnan(y_train))
    X_train = X_train[valid_rows]
    y_train = y_train[valid_rows]

    if len(X_train) < 10:
        return None, None

    use_gpu: bool = bool(params.get("use_gpu", True))

    lgb_params: Dict[str, Any] = {
        "objective": "binary",
        "metric": "binary_logloss",
        "device": "gpu" if use_gpu and _LGB_AVAILABLE else "cpu",
        "gpu_platform_id": 0,
        "gpu_device_id": 0,
        "n_estimators": int(params.get("n_estimators", 200)),
        "learning_rate": float(params.get("learning_rate", 0.05)),
        "max_depth": int(params.get("max_depth", 6)),
        "num_leaves": int(params.get("num_leaves", 31)),
        "min_child_samples": int(params.get("min_child_samples", 20)),
        "feature_fraction": float(params.get("feature_fraction", 0.8)),
        "bagging_fraction": float(params.get("bagging_fraction", 0.8)),
        "bagging_freq": int(params.get("bagging_freq", 5)),
        "verbose": -1,
    }

    try:
        clf = lgb.LGBMClassifier(**lgb_params)
        clf.fit(X_train, y_train)
        model_bytes = pickle.dumps(clf)
        return clf, model_bytes
    except Exception as exc:
        # GPU が使えない場合は CPU にフォールバック
        logger.warning("GPU トレーニング失敗、CPU にフォールバックします: %s", exc)
        lgb_params["device"] = "cpu"
        try:
            clf = lgb.LGBMClassifier(**lgb_params)
            clf.fit(X_train, y_train)
            model_bytes = pickle.dumps(clf)
            return clf, model_bytes
        except Exception as exc2:
            logger.error("LightGBM トレーニングに失敗しました: %s", exc2)
            return None, None
