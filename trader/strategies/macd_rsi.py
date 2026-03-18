"""
MACD + RSI 複合戦略

BUY:  MACD が Signal を下から上抜け かつ RSI < 70（過買いでない）
SELL: MACD が Signal を上から下抜け または RSI > 80
"""
from __future__ import annotations

from typing import Any, Dict, Optional, Sequence, Tuple

from ..paper_engine import OHLCV


# ---------------------------------------------------------------------------
# 内部ユーティリティ（すべて純粋関数・イミュータブル）
# ---------------------------------------------------------------------------

def _ema(prices: Sequence[float], period: int) -> list[float]:
    """EMA 系列を返す。prices の長さが period 未満の先頭は None で埋める。"""
    if not prices:
        return []
    k = 2.0 / (period + 1)
    result: list[Optional[float]] = [None] * len(prices)
    # period - 1 番目まで warm-up: SMA で初期化
    if len(prices) < period:
        return [None] * len(prices)  # type: ignore[return-value]
    sma_init = sum(prices[:period]) / period
    result[period - 1] = sma_init
    for i in range(period, len(prices)):
        prev = result[i - 1]
        result[i] = prices[i] * k + prev * (1.0 - k)
    return result  # type: ignore[return-value]


def _rsi(prices: Sequence[float], period: int) -> list[Optional[float]]:
    """Wilder RSI 系列を返す（0-100）。warm-up 期間は None。"""
    if len(prices) < period + 1:
        return [None] * len(prices)
    result: list[Optional[float]] = [None] * len(prices)
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, period + 1):
        delta = prices[i] - prices[i - 1]
        gains.append(max(delta, 0.0))
        losses.append(max(-delta, 0.0))
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    if avg_loss == 0.0:
        result[period] = 100.0
    else:
        rs = avg_gain / avg_loss
        result[period] = 100.0 - 100.0 / (1.0 + rs)
    for i in range(period + 1, len(prices)):
        delta = prices[i] - prices[i - 1]
        gain = max(delta, 0.0)
        loss = max(-delta, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0.0:
            result[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            result[i] = 100.0 - 100.0 / (1.0 + rs)
    return result


# ---------------------------------------------------------------------------
# パブリック API
# ---------------------------------------------------------------------------

class MACDRSIStrategy:
    """MACD + RSI 複合戦略クラス。"""

    name = "macd_rsi"

    @staticmethod
    def get_default_params() -> Dict[str, Any]:
        return {
            "macd_fast": 12,
            "macd_slow": 26,
            "macd_signal": 9,
            "rsi_period": 14,
            "rsi_overbought": 70.0,
            "rsi_sell_threshold": 80.0,
        }

    @staticmethod
    def calculate_signal(
        ohlcv: Sequence[OHLCV],
        *,
        macd_fast: int = 12,
        macd_slow: int = 26,
        macd_signal: int = 9,
        rsi_period: int = 14,
        rsi_overbought: float = 70.0,
        rsi_sell_threshold: float = 80.0,
        prev_state: Optional[Dict[str, Any]] = None,
    ) -> Tuple[int, str, Dict[str, Any]]:
        """
        MACD + RSI シグナル計算。

        Returns:
            (target_position, reason, new_state)
            target_position: 1=ロング, 0=キャッシュ, -1=シグナルなし
        """
        if macd_fast <= 0 or macd_slow <= 0 or macd_fast >= macd_slow:
            raise ValueError("macd_fast must be >0 and < macd_slow")
        if macd_signal <= 0:
            raise ValueError("macd_signal must be > 0")
        if rsi_period <= 1:
            raise ValueError("rsi_period must be > 1")

        closes = [float(c) for (_, _, _, _, c, _) in ohlcv]
        if not closes:
            return -1, "no_data", prev_state or {}

        # EMA 系列
        ema_fast = _ema(closes, macd_fast)
        ema_slow = _ema(closes, macd_slow)

        # MACD line（slow が揃った時点から有効）
        macd_line: list[Optional[float]] = []
        for ef, es in zip(ema_fast, ema_slow):
            if ef is None or es is None:
                macd_line.append(None)
            else:
                macd_line.append(ef - es)

        # Signal line = EMA(macd_signal) of MACD line（有効値のみで計算）
        valid_macd = [(i, v) for i, v in enumerate(macd_line) if v is not None]
        signal_line: list[Optional[float]] = [None] * len(closes)
        if len(valid_macd) >= macd_signal:
            vm_values = [v for _, v in valid_macd]
            vm_indices = [i for i, _ in valid_macd]
            ema_sig = _ema(vm_values, macd_signal)
            for j, idx in enumerate(vm_indices):
                signal_line[idx] = ema_sig[j]

        # RSI
        rsi_line = _rsi(closes, rsi_period)

        # 最新シグナル検出（末尾から遡って最初に有効な値を使う）
        prev_macd_hist: Optional[float] = (prev_state or {}).get("macd_hist")
        latest_target = -1
        latest_reason = "no_signal"
        latest_macd_hist: Optional[float] = None

        for i in range(len(closes)):
            ml = macd_line[i]
            sl = signal_line[i]
            rsi = rsi_line[i]
            if ml is None or sl is None or rsi is None:
                continue

            hist = ml - sl

            if prev_macd_hist is None:
                prev_macd_hist = hist
                latest_macd_hist = hist
                continue

            crossed_up = prev_macd_hist <= 0.0 and hist > 0.0
            crossed_down = prev_macd_hist >= 0.0 and hist < 0.0

            if crossed_up and rsi < rsi_overbought:
                latest_target = 1
                latest_reason = f"macd_cross_up_rsi_{rsi:.1f}"
            elif crossed_down or rsi > rsi_sell_threshold:
                latest_target = 0
                latest_reason = (
                    f"macd_cross_down_rsi_{rsi:.1f}"
                    if crossed_down
                    else f"rsi_overbought_{rsi:.1f}"
                )

            prev_macd_hist = hist
            latest_macd_hist = hist

        new_state = {
            "macd_hist": latest_macd_hist,
        }
        return latest_target, latest_reason, new_state


# ---------------------------------------------------------------------------
# 後方互換用の関数インターフェース
# ---------------------------------------------------------------------------

def calculate_macd_rsi_signal(
    ohlcv: Sequence[OHLCV],
    macd_fast: int = 12,
    macd_slow: int = 26,
    macd_signal: int = 9,
    rsi_period: int = 14,
    rsi_overbought: float = 70.0,
    rsi_sell_threshold: float = 80.0,
    prev_state: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str, Dict[str, Any]]:
    """関数スタイル API（後方互換）。"""
    return MACDRSIStrategy.calculate_signal(
        ohlcv,
        macd_fast=macd_fast,
        macd_slow=macd_slow,
        macd_signal=macd_signal,
        rsi_period=rsi_period,
        rsi_overbought=rsi_overbought,
        rsi_sell_threshold=rsi_sell_threshold,
        prev_state=prev_state,
    )
