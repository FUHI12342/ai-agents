"""Regime-aware ensemble strategy.

Wraps the existing EnsembleStrategy and adjusts per-strategy weights
dynamically based on the current market regime detected by RegimeDetector.

Regime → Weight Philosophy
--------------------------
BULL  : Trend-following strategies (ATR Breakout, MACD+RSI) get higher weights.
        Mean-reversion (BB+RSI+ADX) gets a lower weight.
BEAR  : All weights are reduced; a ``cash_bias`` parameter lets you inject extra
        "SELL" pressure so the ensemble prefers staying in cash.
SIDEWAYS : Mean-reversion (BB+RSI+ADX) gets the highest weight.
           Trend-following weights are reduced.

Interface
---------
Matches every other strategy in this package:

    target, reason, new_state = RegimeEnsembleStrategy.calculate_signal(
        ohlcv, **params, prev_state=prev_state
    )

where ``target`` is 1=LONG, 0=CASH, -1=no_signal.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..paper_engine import OHLCV
from .regime_detector import MarketRegime, RegimeDetector, RegimeState
from .ensemble import EnsembleStrategy, _STRATEGY_NAMES, _DEFAULT_WEIGHT, _clamp

# ---------------------------------------------------------------------------
# Regime-specific base weights
# ---------------------------------------------------------------------------

# Format: { regime_name: { strategy_name: weight_multiplier } }
_REGIME_WEIGHTS: Dict[str, Dict[str, float]] = {
    MarketRegime.BULL.name: {
        "ma_cross":    1.2,
        "macd_rsi":    1.5,
        "bb_rsi_adx":  0.5,
        "atr_breakout": 1.5,
    },
    MarketRegime.BEAR.name: {
        "ma_cross":    0.5,
        "macd_rsi":    0.5,
        "bb_rsi_adx":  0.5,
        "atr_breakout": 0.5,
    },
    MarketRegime.SIDEWAYS.name: {
        "ma_cross":    0.6,
        "macd_rsi":    0.7,
        "bb_rsi_adx":  1.8,
        "atr_breakout": 0.5,
    },
}

# Minimum HMM confidence required to apply regime-specific weights.
# Below this threshold we fall back to equal weights.
_MIN_REGIME_CONFIDENCE = 0.50

# In BEAR regime, lower the vote threshold automatically
_BEAR_VOTE_THRESHOLD_OVERRIDE = 1  # require only 1 vote to sell


def _apply_regime_multipliers(
    base_weights: Dict[str, float],
    regime_name: str,
) -> Dict[str, float]:
    """Return new weight dict with regime-specific multipliers applied."""
    multipliers = _REGIME_WEIGHTS.get(regime_name, {})
    return {
        name: _clamp(
            base_weights.get(name, _DEFAULT_WEIGHT) * multipliers.get(name, 1.0),
            0.1,
            5.0,
        )
        for name in _STRATEGY_NAMES
    }


class RegimeEnsembleStrategy:
    """Regime-aware adaptive ensemble strategy.

    Extends EnsembleStrategy by:
    1. Running RegimeDetector on the closing prices from ``ohlcv``.
    2. Overriding the adaptive weights with regime-specific multipliers.
    3. In BEAR regime: injecting a cash-bias and lowering vote threshold.
    4. Storing regime info in ``new_state`` for downstream inspection.
    """

    name = "regime_ensemble"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        params = EnsembleStrategy.get_default_params()
        params.update(
            {
                "regime_lookback": 252,       # bars to feed RegimeDetector
                "min_regime_confidence": _MIN_REGIME_CONFIDENCE,
                "bear_cash_bias": True,       # extra SELL pressure in BEAR
            }
        )
        return params

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        # --- Regime detector ---
        regime_lookback: int = 252,
        min_regime_confidence: float = _MIN_REGIME_CONFIDENCE,
        bear_cash_bias: bool = True,
        # --- MA Cross ---
        ma_short: int = 5,
        ma_long: int = 20,
        # --- MACD + RSI ---
        macd_fast: int = 12,
        macd_slow: int = 26,
        macd_signal: int = 9,
        rsi_period: int = 14,
        rsi_overbought: float = 70.0,
        rsi_sell_threshold: float = 80.0,
        # --- BB + RSI + ADX ---
        bb_period: int = 20,
        bb_std: float = 2.0,
        adx_period: int = 14,
        rsi_oversold: float = 30.0,
        adx_range_max: float = 25.0,
        adx_trend_min: float = 40.0,
        # --- ATR Breakout ---
        sma_period: int = 20,
        atr_period: int = 14,
        atr_multiplier: float = 2.0,
        trail_atr_multiplier: float = 2.0,
        # --- Ensemble ---
        vote_threshold: int = 2,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """Calculate regime-adjusted ensemble signal.

        Returns
        -------
        (target_position, reason, new_state)
            target_position : 1=LONG, 0=CASH, -1=no_signal
        """
        if not ohlcv:
            return -1, "no_data", prev_state or {}

        state = prev_state or {}

        # ------------------------------------------------------------------
        # 1. Detect current regime
        # ------------------------------------------------------------------
        closes = np.array([float(row[4]) for row in ohlcv], dtype=float)

        regime_state: Optional[RegimeState] = None
        regime_name = "UNKNOWN"
        regime_prob = 0.0

        # Need at least 60 closes for the HMM to fit
        if len(closes) >= 60:
            try:
                detector = RegimeDetector(n_regimes=3, lookback=regime_lookback)
                detector.fit(closes)
                regime_state = detector.detect(closes)
                regime_name = regime_state.regime_name
                regime_prob = regime_state.regime_probability
            except Exception as exc:  # noqa: BLE001
                # Graceful degradation: proceed with equal weights if HMM fails
                regime_name = "UNKNOWN"
                regime_prob = 0.0

        # ------------------------------------------------------------------
        # 2. Build regime-aware weights
        # ------------------------------------------------------------------
        # Start from previously adapted weights (or defaults)
        base_weights: Dict[str, float] = state.get(
            "weights", {n: _DEFAULT_WEIGHT for n in _STRATEGY_NAMES}
        )

        if regime_state is not None and regime_prob >= min_regime_confidence:
            regime_weights = _apply_regime_multipliers(base_weights, regime_name)
        else:
            regime_weights = dict(base_weights)

        # ------------------------------------------------------------------
        # 3. Override vote_threshold in BEAR regime
        # ------------------------------------------------------------------
        effective_vote_threshold = vote_threshold
        if regime_name == MarketRegime.BEAR.name and bear_cash_bias:
            effective_vote_threshold = min(
                vote_threshold, _BEAR_VOTE_THRESHOLD_OVERRIDE
            )

        # ------------------------------------------------------------------
        # 4. Run base EnsembleStrategy with regime-adjusted weights in state
        # ------------------------------------------------------------------
        # We inject regime_weights into prev_state so EnsembleStrategy uses them
        inner_prev_state = dict(state)
        inner_prev_state["weights"] = regime_weights

        ensemble_target, ensemble_reason, ensemble_new_state = (
            EnsembleStrategy.calculate_signal(
                ohlcv,
                ma_short=ma_short,
                ma_long=ma_long,
                macd_fast=macd_fast,
                macd_slow=macd_slow,
                macd_signal=macd_signal,
                rsi_period=rsi_period,
                rsi_overbought=rsi_overbought,
                rsi_sell_threshold=rsi_sell_threshold,
                bb_period=bb_period,
                bb_std=bb_std,
                adx_period=adx_period,
                rsi_oversold=rsi_oversold,
                adx_range_max=adx_range_max,
                adx_trend_min=adx_trend_min,
                sma_period=sma_period,
                atr_period=atr_period,
                atr_multiplier=atr_multiplier,
                trail_atr_multiplier=trail_atr_multiplier,
                vote_threshold=effective_vote_threshold,
                prev_state=inner_prev_state,
            )
        )

        # ------------------------------------------------------------------
        # 5. Apply BEAR cash bias: force CASH if no consensus in BEAR regime
        # ------------------------------------------------------------------
        target = ensemble_target
        reason_parts = [f"regime_{regime_name}_conf_{regime_prob:.2f}", ensemble_reason]

        if (
            regime_name == MarketRegime.BEAR.name
            and bear_cash_bias
            and ensemble_target == -1
        ):
            # No consensus in BEAR → default to cash
            target = 0
            reason_parts.append("bear_cash_default")

        reason = "|".join(reason_parts)

        # ------------------------------------------------------------------
        # 6. Build new state (immutable copy)
        # ------------------------------------------------------------------
        new_state: Dict[str, Any] = {
            **ensemble_new_state,
            "regime_name": regime_name,
            "regime_probability": regime_prob,
            "regime_duration": regime_state.regime_duration if regime_state else 0,
            "regime_all_probabilities": (
                regime_state.all_probabilities if regime_state else {}
            ),
            "regime_weights_applied": regime_weights,
            "effective_vote_threshold": effective_vote_threshold,
        }

        return target, reason, new_state


# ---------------------------------------------------------------------------
# 関数スタイル後方互換 API
# ---------------------------------------------------------------------------


def calculate_regime_ensemble_signal(
    ohlcv: Sequence[OHLCV],
    prev_state: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Tuple[int, str, Dict[str, Any]]:
    """関数スタイル API（後方互換）。"""
    return RegimeEnsembleStrategy.calculate_signal(
        ohlcv, prev_state=prev_state, **kwargs
    )
