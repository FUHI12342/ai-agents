"""
戦略レジストリ

利用方法:
    from trader.strategies import STRATEGY_REGISTRY
    strategy_cls = STRATEGY_REGISTRY["macd_rsi"]
    signal, reason, state = strategy_cls.calculate_signal(ohlcv, **params)
"""
from __future__ import annotations

from typing import Any, Dict, Type

from .ma_cross import calculate_ma_cross_signal  # noqa: F401  後方互換
from .macd_rsi import MACDRSIStrategy
from .bb_rsi_adx import BBRSIADXStrategy
from .dual_momentum import DualMomentumStrategy
from .atr_breakout import ATRBreakoutStrategy
from .ensemble import EnsembleStrategy
from .lightgbm_pred import LightGBMPredStrategy
from .regime_detector import RegimeDetector, RegimeState, MarketRegime
from .regime_ensemble import RegimeEnsembleStrategy
from .rl_strategy import RLStrategy
from .sentiment_filter import SentimentFilterStrategy
from .lstm_strategy import LSTMPredStrategy


class _MACrossAdapter:
    """
    ma_cross を他の戦略クラスと同一インターフェースで呼び出すアダプター。
    calculate_signal の戻り値を (int, str, dict) に統一する。
    """
    name = "ma_cross"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {"ma_short": 5, "ma_long": 20}

    @staticmethod
    def calculate_signal(
        ohlcv,
        *,
        ma_short: int = 5,
        ma_long: int = 20,
        prev_state=None,
    ):
        prev_diff = (prev_state or {}).get("prev_diff")
        target, reason, new_diff = calculate_ma_cross_signal(
            ohlcv, ma_short, ma_long, prev_diff
        )
        return target, reason, {"prev_diff": new_diff}


# ---------------------------------------------------------------------------
# ファクトリーレジストリ
# ---------------------------------------------------------------------------

STRATEGY_REGISTRY: Dict[str, Type] = {
    "ma_cross": _MACrossAdapter,
    "macd_rsi": MACDRSIStrategy,
    "bb_rsi_adx": BBRSIADXStrategy,
    "dual_momentum": DualMomentumStrategy,
    "atr_breakout": ATRBreakoutStrategy,
    "ensemble": EnsembleStrategy,
    "lightgbm_pred": LightGBMPredStrategy,
    "regime_ensemble": RegimeEnsembleStrategy,
    "rl_ppo": RLStrategy,
    "sentiment_filter": SentimentFilterStrategy,
    "lstm_pred": LSTMPredStrategy,
}


def get_strategy(name: str):
    """
    戦略名から戦略クラスを返す。

    Raises
    ------
    KeyError
        未登録の戦略名が指定された場合。
    """
    if name not in STRATEGY_REGISTRY:
        available = list(STRATEGY_REGISTRY.keys())
        raise KeyError(
            f"Unknown strategy '{name}'. Available: {available}"
        )
    return STRATEGY_REGISTRY[name]


__all__ = [
    "STRATEGY_REGISTRY",
    "get_strategy",
    "MACDRSIStrategy",
    "BBRSIADXStrategy",
    "DualMomentumStrategy",
    "ATRBreakoutStrategy",
    "EnsembleStrategy",
    "LightGBMPredStrategy",
    "RegimeDetector",
    "RegimeState",
    "MarketRegime",
    "RegimeEnsembleStrategy",
    "RLStrategy",
    "SentimentFilterStrategy",
    "LSTMPredStrategy",
]
