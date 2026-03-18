"""
アンサンブル戦略

MA Cross, MACD+RSI, BB+RSI+ADX, ATR Breakout の 4 戦略の投票で判断。

- BUY:  2 戦略以上が 1 (LONG) に同意
- SELL: 2 戦略以上が 0 (SELL/CASH) に同意
- アダプティブ加重: 各戦略の直近 N トレードの成績で重みを更新

confidence スコア (0.0–1.0):
  - 全員一致 → 1.0
  - 3/4 一致 → 0.75
  - 2/4 一致 → 0.5
  - それ以外 → 0.0
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from ..paper_engine import OHLCV
from .ma_cross import calculate_ma_cross_signal
from .macd_rsi import MACDRSIStrategy
from .bb_rsi_adx import BBRSIADXStrategy
from .atr_breakout import ATRBreakoutStrategy

# 戦略名のリスト（順序固定）
_STRATEGY_NAMES = ["ma_cross", "macd_rsi", "bb_rsi_adx", "atr_breakout"]
_DEFAULT_WEIGHT = 1.0
_MIN_WEIGHT = 0.1
_MAX_WEIGHT = 3.0


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _update_weight(weight: float, win: bool) -> float:
    """勝ちなら重みを 1.1 倍、負けなら 0.9 倍（範囲クランプ）。"""
    factor = 1.1 if win else 0.9
    return _clamp(weight * factor, _MIN_WEIGHT, _MAX_WEIGHT)


class EnsembleStrategy:
    """4 戦略のアダプティブ加重投票アンサンブル。"""

    name = "ensemble"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            # MA Cross
            "ma_short": 5,
            "ma_long": 20,
            # MACD + RSI
            "macd_fast": 12,
            "macd_slow": 26,
            "macd_signal": 9,
            "rsi_period": 14,
            "rsi_overbought": 70.0,
            "rsi_sell_threshold": 80.0,
            # BB + RSI + ADX
            "bb_period": 20,
            "bb_std": 2.0,
            "adx_period": 14,
            "rsi_oversold": 30.0,
            "adx_range_max": 25.0,
            "adx_trend_min": 40.0,
            # ATR Breakout
            "sma_period": 20,
            "atr_period": 14,
            "atr_multiplier": 2.0,
            "trail_atr_multiplier": 2.0,
            # Ensemble
            "vote_threshold": 2,  # BUY/SELL に必要な最低票数
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        # MA Cross
        ma_short: int = 5,
        ma_long: int = 20,
        # MACD + RSI
        macd_fast: int = 12,
        macd_slow: int = 26,
        macd_signal: int = 9,
        rsi_period: int = 14,
        rsi_overbought: float = 70.0,
        rsi_sell_threshold: float = 80.0,
        # BB + RSI + ADX
        bb_period: int = 20,
        bb_std: float = 2.0,
        adx_period: int = 14,
        rsi_oversold: float = 30.0,
        adx_range_max: float = 25.0,
        adx_trend_min: float = 40.0,
        # ATR Breakout
        sma_period: int = 20,
        atr_period: int = 14,
        atr_multiplier: float = 2.0,
        trail_atr_multiplier: float = 2.0,
        # Ensemble
        vote_threshold: int = 2,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """
        アンサンブルシグナル計算。

        Returns
        -------
        (target_position, reason, new_state)
            target_position: 1=ロング, 0=キャッシュ, -1=シグナルなし
        """
        if not ohlcv:
            return -1, "no_data", prev_state or {}
        if vote_threshold < 1:
            raise ValueError("vote_threshold must be >= 1")

        state = prev_state or {}
        weights: Dict[str, float] = state.get(
            "weights",
            {name: _DEFAULT_WEIGHT for name in _STRATEGY_NAMES},
        )
        sub_states: Dict[str, Any] = state.get("sub_states", {})

        # --- 各戦略のシグナル収集 ---
        signals: Dict[str, int] = {}
        new_sub_states: Dict[str, Any] = {}

        # 1. MA Cross
        ma_prev_diff: Optional[float] = sub_states.get("ma_cross", {}).get("prev_diff")
        ma_target, ma_reason, ma_new_diff = calculate_ma_cross_signal(
            ohlcv, ma_short, ma_long, ma_prev_diff
        )
        signals["ma_cross"] = ma_target
        new_sub_states["ma_cross"] = {"prev_diff": ma_new_diff}

        # 2. MACD + RSI
        macd_prev = sub_states.get("macd_rsi")
        macd_target, macd_reason, macd_new_state = MACDRSIStrategy.calculate_signal(
            ohlcv,
            macd_fast=macd_fast,
            macd_slow=macd_slow,
            macd_signal=macd_signal,
            rsi_period=rsi_period,
            rsi_overbought=rsi_overbought,
            rsi_sell_threshold=rsi_sell_threshold,
            prev_state=macd_prev,
        )
        signals["macd_rsi"] = macd_target
        new_sub_states["macd_rsi"] = macd_new_state

        # 3. BB + RSI + ADX
        bb_prev = sub_states.get("bb_rsi_adx")
        bb_target, bb_reason, bb_new_state = BBRSIADXStrategy.calculate_signal(
            ohlcv,
            bb_period=bb_period,
            bb_std=bb_std,
            rsi_period=rsi_period,
            adx_period=adx_period,
            rsi_oversold=rsi_oversold,
            rsi_overbought=rsi_overbought,
            adx_range_max=adx_range_max,
            adx_trend_min=adx_trend_min,
            prev_state=bb_prev,
        )
        signals["bb_rsi_adx"] = bb_target
        new_sub_states["bb_rsi_adx"] = bb_new_state

        # 4. ATR Breakout
        atr_prev = sub_states.get("atr_breakout")
        atr_target, atr_reason, atr_new_state = ATRBreakoutStrategy.calculate_signal(
            ohlcv,
            sma_period=sma_period,
            atr_period=atr_period,
            atr_multiplier=atr_multiplier,
            trail_atr_multiplier=trail_atr_multiplier,
            prev_state=atr_prev,
        )
        signals["atr_breakout"] = atr_target
        new_sub_states["atr_breakout"] = atr_new_state

        # --- 加重投票 ---
        buy_weight = 0.0
        sell_weight = 0.0
        buy_votes = 0
        sell_votes = 0
        active_strategies: List[str] = []

        for name in _STRATEGY_NAMES:
            sig = signals[name]
            w = weights.get(name, _DEFAULT_WEIGHT)
            if sig == 1:
                buy_weight += w
                buy_votes += 1
                active_strategies.append(f"{name}=BUY")
            elif sig == 0:
                sell_weight += w
                sell_votes += 1
                active_strategies.append(f"{name}=SELL")
            # sig == -1 は棄権

        # confidence（一致度）
        decisive_votes = max(buy_votes, sell_votes)
        total_votes = sum(1 for s in signals.values() if s != -1)
        confidence = decisive_votes / len(_STRATEGY_NAMES)

        # 判定
        summary = ",".join(active_strategies) if active_strategies else "no_active"
        if buy_votes >= vote_threshold and buy_weight >= sell_weight:
            target = 1
            reason = f"ensemble_buy_votes_{buy_votes}_conf_{confidence:.2f}_{summary}"
        elif sell_votes >= vote_threshold and sell_weight >= buy_weight:
            target = 0
            reason = f"ensemble_sell_votes_{sell_votes}_conf_{confidence:.2f}_{summary}"
        else:
            target = -1
            reason = f"ensemble_no_consensus_{summary}"

        # --- アダプティブ加重更新 ---
        # 前回シグナルと現在の終値変動で勝敗を判定
        prev_target = state.get("last_target", -1)
        prev_close = state.get("last_close")
        current_close = float(ohlcv[-1][4]) if ohlcv else None

        new_weights = dict(weights)  # イミュータブルにコピー
        if (
            prev_target != -1
            and prev_close is not None
            and current_close is not None
            and prev_close > 0
        ):
            price_up = current_close > prev_close
            for name in _STRATEGY_NAMES:
                prev_sig = state.get("last_signals", {}).get(name, -1)
                if prev_sig == -1:
                    continue
                # BUY して価格上昇 or SELL して価格下落 → 勝ち
                win = (prev_sig == 1 and price_up) or (prev_sig == 0 and not price_up)
                new_weights[name] = _update_weight(new_weights[name], win)

        new_state: Dict[str, Any] = {
            "weights": new_weights,
            "sub_states": new_sub_states,
            "last_target": target,
            "last_signals": dict(signals),
            "last_close": current_close,
            "confidence": confidence,
        }
        return target, reason, new_state


# ---------------------------------------------------------------------------
# 関数スタイル後方互換 API
# ---------------------------------------------------------------------------

def calculate_ensemble_signal(
    ohlcv: Sequence[OHLCV],
    prev_state: Optional[Dict[str, Any]] = None,
    **kwargs: Any,
) -> Tuple[int, str, Dict[str, Any]]:
    """関数スタイル API（後方互換）。"""
    return EnsembleStrategy.calculate_signal(ohlcv, prev_state=prev_state, **kwargs)
