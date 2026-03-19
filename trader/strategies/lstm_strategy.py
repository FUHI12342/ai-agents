"""LSTM方向予測戦略ラッパー。

LSTMPredictorをSTRATEGY_REGISTRYと互換なインターフェースでラップする。
STRATEGY_REGISTRY に "lstm_pred" として登録。

使用例
------
from trader.strategies import STRATEGY_REGISTRY

strategy_cls = STRATEGY_REGISTRY["lstm_pred"]
signal, reason, state = strategy_cls.calculate_signal(ohlcv, params=params)
"""
from __future__ import annotations

import logging
import pickle
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

import numpy as np

from ..paper_engine import OHLCV
from ..models.lstm_predictor import (
    LSTMPredictor,
    build_features,
    LSTMPrediction,
    SEQ_LEN,
    N_FEATURES,
)

logger = logging.getLogger(__name__)


class LSTMPredStrategy:
    """LSTM方向予測戦略。

    STRATEGY_REGISTRY 互換インターフェースを提供する。

    Parameters (params)
    -------------------
    seq_len : int
        入力シーケンス長（デフォルト: 60）
    hidden_size : int
        LSTM隠れユニット数（デフォルト: 128）
    num_layers : int
        LSTM層数（デフォルト: 2）
    dropout : float
        ドロップアウト率（デフォルト: 0.3）
    epochs : int
        トレーニングエポック数（デフォルト: 50）
    batch_size : int
        バッチサイズ（デフォルト: 64）
    lr : float
        学習率（デフォルト: 0.001）
    val_split : float
        検証データ割合（デフォルト: 0.2）
    patience : int
        EarlyStopping待機エポック数（デフォルト: 10）
    train_size : int
        最小トレーニングサンプル数（デフォルト: 500）
    retrain_interval : int
        再トレーニング間隔（ローソク本数）（デフォルト: 50）
    prediction_threshold : float
        BUYシグナルの確率閾値（デフォルト: 0.55）
    model_path : str, optional
        事前学習済みモデルのパス（指定時はロードして使用）
    device : str
        "auto" | "cuda" | "cpu"（デフォルト: "auto"）
    """

    name = "lstm_pred"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "seq_len": SEQ_LEN,
            "hidden_size": 128,
            "num_layers": 2,
            "dropout": 0.3,
            "epochs": 50,
            "batch_size": 64,
            "lr": 0.001,
            "val_split": 0.2,
            "patience": 10,
            "train_size": 500,
            "retrain_interval": 50,
            "prediction_threshold": 0.55,
            "model_path": None,
            "device": "auto",
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        params: Optional[Dict[str, Any]] = None,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """LSTM予測シグナルを計算する。

        Parameters
        ----------
        ohlcv : Sequence[OHLCV]
            OHLCV時系列データ（古い順）。
        params : dict, optional
            ハイパーパラメータ。
        prev_state : dict, optional
            前回状態（モデル・カウンター等）。

        Returns
        -------
        (target_position, reason, new_state)
            target_position: 1=ロング, 0=キャッシュ, -1=シグナルなし
        """
        if params is None:
            params = LSTMPredStrategy.get_default_params()

        if not ohlcv:
            return -1, "no_data", prev_state or {}

        # 状態復元
        state = dict(prev_state) if prev_state else {}
        candle_count: int = int(state.get("candle_count", 0)) + len(ohlcv)
        last_retrain_count: int = int(state.get("last_retrain_count", 0))
        pred_history: list = list(state.get("pred_history", []))
        # モデルのpickle bytes (prev_state経由で引き継ぐ)
        model_bytes: Optional[bytes] = state.get("model_bytes")

        seq_len: int = int(params.get("seq_len", SEQ_LEN))
        train_size: int = int(params.get("train_size", 500))
        retrain_interval: int = int(params.get("retrain_interval", 50))
        threshold: float = float(params.get("prediction_threshold", 0.55))
        device: str = str(params.get("device", "auto"))
        model_path: Optional[str] = params.get("model_path")

        # OHLCVをnumpy配列に変換
        arr = np.array(ohlcv, dtype=float)
        closes = arr[:, 4]
        highs = arr[:, 2]
        lows = arr[:, 3]
        opens = arr[:, 1]
        volumes = arr[:, 5]

        # 特徴量構築
        features = build_features(closes, volumes, highs, lows, opens)
        n = len(features)

        if n < seq_len + 2:
            return -1, "insufficient_data", {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": model_bytes,
                "pred_history": pred_history,
            }

        # 有効行チェック（NaNなし）
        valid_mask = ~np.any(np.isnan(features), axis=1)
        n_valid = int(np.sum(valid_mask))

        # 再トレーニング判定
        should_retrain = (
            model_bytes is None
            and model_path is None
            and n_valid >= train_size + seq_len
        )
        should_retrain = should_retrain or (
            model_path is None
            and model_bytes is not None
            and (candle_count - last_retrain_count) >= retrain_interval
            and n_valid >= train_size + seq_len
        )

        # 予測器を復元または新規作成
        predictor: Optional[LSTMPredictor] = None

        # 事前学習済みモデルのロード（最初の呼び出し時のみ）
        if model_path and model_bytes is None:
            try:
                predictor = LSTMPredictor(
                    device=device,
                    hidden_size=int(params.get("hidden_size", 128)),
                    num_layers=int(params.get("num_layers", 2)),
                    dropout=float(params.get("dropout", 0.3)),
                    seq_len=seq_len,
                )
                predictor.load(Path(model_path))
                model_bytes = _serialize_predictor(predictor)
                logger.info("事前学習済みモデルをロードしました: %s", model_path)
            except Exception as exc:
                logger.warning("モデルロード失敗: %s", exc)

        elif model_bytes is not None and not should_retrain:
            try:
                predictor = _deserialize_predictor(model_bytes, device, params, seq_len)
            except Exception as exc:
                logger.warning("モデルデシリアライズ失敗: %s", exc)
                predictor = None

        # 再トレーニング
        if should_retrain or (predictor is None and n_valid >= train_size + seq_len):
            predictor, model_bytes = _retrain(features, params, device, seq_len)
            last_retrain_count = candle_count
            if predictor:
                logger.info(
                    "LSTMモデルを再トレーニングしました (candle_count=%d)", candle_count
                )

        # 予測
        if predictor is None or not valid_mask[-1]:
            return -1, "lstm_no_model_or_invalid_data", {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": model_bytes,
                "pred_history": pred_history,
            }

        try:
            pred: LSTMPrediction = predictor.predict(features)
        except Exception as exc:
            logger.warning("LSTM予測失敗: %s", exc)
            return -1, f"lstm_pred_error_{exc}", {
                "candle_count": candle_count,
                "last_retrain_count": last_retrain_count,
                "model_bytes": model_bytes,
                "pred_history": pred_history,
            }

        # 予測履歴を保存（最大50件）
        pred_history = (pred_history + [pred.probability])[-50:]

        # シグナル変換
        prob = pred.probability
        if prob > threshold:
            target = 1
            reason = f"lstm_buy_prob_{prob:.4f}_conf_{pred.confidence}"
        elif prob < (1.0 - threshold):
            target = 0
            reason = f"lstm_sell_prob_{prob:.4f}_conf_{pred.confidence}"
        else:
            target = -1
            reason = f"lstm_hold_prob_{prob:.4f}_conf_{pred.confidence}"

        new_state: Dict[str, Any] = {
            "candle_count": candle_count,
            "last_retrain_count": last_retrain_count,
            "model_bytes": model_bytes,
            "pred_history": pred_history,
            "last_prob_up": prob,
            "last_direction": pred.direction,
            "last_confidence": pred.confidence,
        }
        return target, reason, new_state


# ---------------------------------------------------------------------------
# 内部ユーティリティ
# ---------------------------------------------------------------------------

def _retrain(
    features: np.ndarray,
    params: Dict[str, Any],
    device: str,
    seq_len: int,
) -> Tuple[Optional[LSTMPredictor], Optional[bytes]]:
    """LSTMPredictorを再トレーニングする。"""
    try:
        predictor = LSTMPredictor(
            device=device,
            input_size=N_FEATURES,
            hidden_size=int(params.get("hidden_size", 128)),
            num_layers=int(params.get("num_layers", 2)),
            dropout=float(params.get("dropout", 0.3)),
            seq_len=seq_len,
        )
        predictor.train(
            features=features,
            epochs=int(params.get("epochs", 50)),
            batch_size=int(params.get("batch_size", 64)),
            lr=float(params.get("lr", 0.001)),
            val_split=float(params.get("val_split", 0.2)),
            patience=int(params.get("patience", 10)),
        )
        model_bytes = _serialize_predictor(predictor)
        return predictor, model_bytes
    except Exception as exc:
        logger.error("LSTMトレーニング失敗: %s", exc)
        return None, None


def _serialize_predictor(predictor: LSTMPredictor) -> bytes:
    """LSTMPredictorをシリアライズする（state_dictのみ）。"""
    torch, _ = _get_torch()
    import io
    buf = io.BytesIO()
    if predictor.model is None:
        raise RuntimeError("モデルが未トレーニングです。")
    torch.save({
        "state_dict": {k: v.cpu() for k, v in predictor.model.state_dict().items()},
        "config": {
            "input_size": predictor.input_size,
            "hidden_size": predictor.hidden_size,
            "num_layers": predictor.num_layers,
            "dropout": predictor.dropout,
            "seq_len": predictor.seq_len,
        },
    }, buf)
    return buf.getvalue()


def _deserialize_predictor(
    model_bytes: bytes,
    device: str,
    params: Dict[str, Any],
    seq_len: int,
) -> LSTMPredictor:
    """バイト列からLSTMPredictorを復元する。"""
    torch, _ = _get_torch()
    import io

    buf = io.BytesIO(model_bytes)
    checkpoint = torch.load(buf, map_location="cpu")
    config = checkpoint.get("config", {})

    predictor = LSTMPredictor(
        device=device,
        input_size=config.get("input_size", N_FEATURES),
        hidden_size=config.get("hidden_size", int(params.get("hidden_size", 128))),
        num_layers=config.get("num_layers", int(params.get("num_layers", 2))),
        dropout=config.get("dropout", float(params.get("dropout", 0.3))),
        seq_len=config.get("seq_len", seq_len),
    )
    from ..models.lstm_predictor import _build_model
    predictor.model = _build_model(
        input_size=predictor.input_size,
        hidden_size=predictor.hidden_size,
        num_layers=predictor.num_layers,
        dropout=predictor.dropout,
    ).to(predictor.device)
    predictor.model.load_state_dict(
        {k: v.to(predictor.device) for k, v in checkpoint["state_dict"].items()}
    )
    predictor.model.eval()
    return predictor


def _get_torch():
    """PyTorchを遅延ロード（lstm_predictor.pyと共用）。"""
    from ..models.lstm_predictor import _get_torch as _base_get_torch
    return _base_get_torch()
